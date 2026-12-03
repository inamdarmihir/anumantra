import hmac
from contextlib import asynccontextmanager
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.staticfiles import StaticFiles
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from . import db, directory, grok, mailer, photos

@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init_db()
    yield


app = FastAPI(title="Anumantra - Pune Environmental Accountability", lifespan=lifespan)
photos.UPLOAD_DIR.mkdir(exist_ok=True)
app.mount("/uploads", StaticFiles(directory=str(photos.UPLOAD_DIR)), name="uploads")
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


def require_admin(request: Request) -> None:
    expected = os.environ.get("ADMIN_TOKEN", "")
    given = request.query_params.get("token") or request.cookies.get("admin_token", "")
    if not expected or not hmac.compare_digest(given, expected):
        raise HTTPException(status_code=401, detail="Admin token required (?token=...)")


def days_since(iso: str | None) -> int | None:
    if not iso:
        return None
    return (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).days


def make_draft(conn, issue, stage: int) -> int:
    stages = directory.group_by_stage(db.chain_of(issue))
    parties = stages[stage]
    prior = [dict(r) for r in conn.execute(
        "SELECT sent_at, to_json FROM petitions WHERE issue_id=? AND state='sent' ORDER BY id", (issue["id"],))]
    for p in prior:
        p["to"] = ", ".join(json.loads(p.pop("to_json")))
    text = grok.draft_petition(dict(issue), parties, prior)
    to = [p["email"] for p in parties if p["email"] and p["verified"]]  # never email unverified contacts
    cur = conn.execute(
        "INSERT INTO petitions (issue_id, stage, to_json, cc_json, subject, body) VALUES (?,?,?,?,?,?)",
        (issue["id"], stage, json.dumps(to), "[]", text["subject"], text["body"]))
    db.log_event(conn, issue["id"], "drafted", f"Petition drafted for {parties[0]['title']} level")
    return cur.lastrowid


@app.get("/")
def home(request: Request, category: str | None = None, area: str | None = None):
    with db.connect() as conn:
        q, args = "SELECT * FROM issues WHERE 1=1", []
        if category:
            q += " AND category=?"; args.append(category)
        if area:
            q += " AND area LIKE ?"; args.append(f"%{area}%")
        rows = conn.execute(q + " ORDER BY id DESC LIMIT 200", args).fetchall()
        first_sent = {r["issue_id"]: r["first"] for r in conn.execute(
            "SELECT issue_id, MIN(sent_at) first FROM petitions WHERE state='sent' GROUP BY issue_id")}
    issues = [{**dict(r), "waiting_days": days_since(first_sent.get(r["id"]))} for r in rows]
    return templates.TemplateResponse(request, "home.html", {
        "issues": issues, "categories": grok.CATEGORIES, "category": category, "area": area or ""})


@app.get("/report")
def report_form(request: Request):
    return templates.TemplateResponse(request, "report.html", {"categories": grok.CATEGORIES})


@app.post("/report")
async def report(title: str = Form(...), description: str = Form(...), area: str = Form(...),
           photo: UploadFile | None = File(None), reporter_name: str = Form(...), reporter_email: str = Form(...),
           show_name: bool = Form(False)):
    photo_name, image = None, None
    if photo and photo.filename:
        try:
            photo_name, image = photos.process(await photo.read())
        except photos.BadPhoto as e:
            raise HTTPException(400, str(e))
    triage = grok.triage(title, description, area, image)
    ward_office, chain = directory.build_chain(area, triage["category"])
    with db.connect() as conn:
        cur = conn.execute(
            """INSERT INTO issues (created_at, title, description, area, photo_path, reporter_name,
               reporter_email, show_name, category, severity, confidence, summary, ward_office, chain_json, status)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending_review')""",
            (db.now(), title, description, area, photo_name, reporter_name, reporter_email,
             int(show_name), triage["category"], triage["severity"], triage["confidence"], triage["summary"], ward_office,
             json.dumps(chain)))
        issue_id = cur.lastrowid
        db.log_event(conn, issue_id, "filed", "Issue filed and triaged by AI" + (" (from photo)" if photo_name else ""))
        if triage["confidence"] < grok.MIN_CONFIDENCE:
            db.log_event(conn, issue_id, "needs_review", "AI unsure of category; reviewer must confirm before sending")
        issue = conn.execute("SELECT * FROM issues WHERE id=?", (issue_id,)).fetchone()
        if chain:
            make_draft(conn, issue, 0)
    return RedirectResponse(f"/issue/{issue_id}", status_code=303)


@app.get("/issue/{issue_id}")
def issue_page(request: Request, issue_id: int):
    with db.connect() as conn:
        issue = conn.execute("SELECT * FROM issues WHERE id=?", (issue_id,)).fetchone()
        if not issue:
            raise HTTPException(404)
        events = conn.execute("SELECT * FROM events WHERE issue_id=? ORDER BY id", (issue_id,)).fetchall()
        sent = conn.execute("SELECT * FROM petitions WHERE issue_id=? AND state='sent' ORDER BY id",
                            (issue_id,)).fetchall()
    return templates.TemplateResponse(request, "issue.html", {
        "issue": issue, "chain": db.chain_of(issue), "events": events, "sent": sent,
        "reporter": issue["reporter_name"] if issue["show_name"] else "A Pune resident",
        "json": json})


@app.get("/admin")
def admin(request: Request, _=Depends(require_admin)):
    with db.connect() as conn:
        drafts = conn.execute(
            "SELECT p.*, i.title, i.area, i.reporter_email, i.confidence FROM petitions p JOIN issues i ON i.id=p.issue_id "
            "WHERE p.state='draft' ORDER BY p.id").fetchall()
        overdue = conn.execute(
            "SELECT i.id, i.title, i.stage, MAX(p.sent_at) last FROM issues i JOIN petitions p ON p.issue_id=i.id "
            "WHERE p.state='sent' AND i.status!='resolved' GROUP BY i.id").fetchall()
    overdue = [o for o in overdue if (days_since(o["last"]) or 0) >= 15]
    resp = templates.TemplateResponse(request, "admin.html", {"drafts": drafts, "overdue": overdue, "json": json})
    resp.set_cookie("admin_token", os.environ["ADMIN_TOKEN"], httponly=True, samesite="strict")
    return resp


@app.post("/admin/petition/{pid}/send")
def send_petition(pid: int, subject: str = Form(...), body: str = Form(...), _=Depends(require_admin)):
    """Human approves (and may edit) the AI draft; only then does anything leave the system."""
    with db.connect() as conn:
        p = conn.execute("SELECT * FROM petitions WHERE id=?", (pid,)).fetchone()
        if not p or p["state"] != "draft":
            raise HTTPException(404)
        to = json.loads(p["to_json"])
        if not to:
            raise HTTPException(400, "No verified email for this stage. Fill data/authorities.csv first.")
        issue = conn.execute("SELECT * FROM issues WHERE id=?", (p["issue_id"],)).fetchone()
        note = mailer.send(to, [], subject, body, issue["reporter_email"])
        conn.execute("UPDATE petitions SET state='sent', sent_at=?, subject=?, body=?, delivery=? WHERE id=?",
                     (db.now(), subject, body, note, pid))
        conn.execute("UPDATE issues SET status='petition_sent', stage=? WHERE id=?", (p["stage"], issue["id"]))
        db.log_event(conn, issue["id"], "sent", f"Petition sent to {', '.join(to)} ({note})")
    return RedirectResponse("/admin", status_code=303)


@app.post("/admin/issue/{issue_id}/escalate")
def escalate(issue_id: int, _=Depends(require_admin)):
    with db.connect() as conn:
        issue = conn.execute("SELECT * FROM issues WHERE id=?", (issue_id,)).fetchone()
        if not issue:
            raise HTTPException(404)
        stages = directory.group_by_stage(db.chain_of(issue))
        nxt = issue["stage"] + 1
        if nxt >= len(stages):
            raise HTTPException(400, "Already at the top of the escalation chain.")
        conn.execute("UPDATE issues SET stage=? WHERE id=?", (nxt, issue_id))
        make_draft(conn, issue, nxt)
        db.log_event(conn, issue_id, "escalated", f"Escalated to {stages[nxt][0]['level']} level")
    return RedirectResponse("/admin", status_code=303)


@app.post("/admin/issue/{issue_id}/resolve")
def resolve(issue_id: int, note: str = Form("Marked resolved"), _=Depends(require_admin)):
    with db.connect() as conn:
        conn.execute("UPDATE issues SET status='resolved' WHERE id=?", (issue_id,))
        db.log_event(conn, issue_id, "resolved", note)
    return RedirectResponse("/admin", status_code=303)
