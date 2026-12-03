"""Priority-driven escalation: who is addressed, who is copied, and when to move up a level."""
import json
import os
from datetime import datetime, timezone

from . import db, directory, grok, mailer

# Days to wait for an action-taken reply before escalating, by severity (5 = health emergency).
SLA_DAYS = {5: 2, 4: 5, 3: 10, 2: 15, 1: 21}

# Levels that are filed with a tribunal rather than emailed: a human always handles these.
MANUAL_LEVELS = {"legal"}

# From severity 4 up, regulator and executive offices are copied from the first petition.
EARLY_CC_SEVERITY = 4
EARLY_CC_LEVELS = {"regulator", "executive"}


def sla_days(severity: int | None) -> int:
    return SLA_DAYS.get(severity or 3, SLA_DAYS[3])


def _emails(parties: list[dict]) -> list[str]:
    seen: dict[str, None] = {}
    for p in parties:
        if p["email"] and p["verified"]:  # never email unverified contacts
            seen[p["email"]] = None
    return list(seen)


def recipients(issue, stage: int) -> tuple[list[dict], list[dict]]:
    """(to_parties, cc_parties) for a stage. CC = every earlier stage plus early-cc offices."""
    chain = db.chain_of(issue)
    stages = directory.group_by_stage(chain)
    to = stages[stage]
    cc = [p for earlier in stages[:stage] for p in earlier]
    if (issue["severity"] or 0) >= EARLY_CC_SEVERITY:
        cc += [p for p in chain if p["level"] in EARLY_CC_LEVELS and p not in to and p not in cc]
    return to, cc


def make_draft(conn, issue, stage: int) -> int:
    to, cc = recipients(issue, stage)
    prior = [dict(r) for r in conn.execute(
        "SELECT sent_at, to_json FROM petitions WHERE issue_id=? AND state='sent' ORDER BY id", (issue["id"],))]
    for p in prior:
        p["to"] = ", ".join(json.loads(p.pop("to_json")))
    text = grok.draft_petition(dict(issue), to, prior, cc, sla_days(issue["severity"]))
    cur = conn.execute(
        "INSERT INTO petitions (issue_id, stage, to_json, cc_json, subject, body) VALUES (?,?,?,?,?,?)",
        (issue["id"], stage, json.dumps(_emails(to)), json.dumps(_emails(cc)), text["subject"], text["body"]))
    db.log_event(conn, issue["id"], "drafted", f"Petition drafted for {to[0]['title']} level, "
                 f"{len(cc)} earlier/related offices copied")
    return cur.lastrowid


def has_pending_draft(conn, issue_id: int) -> bool:
    """True if a sendable draft is waiting. Drafts with no verified recipient are marked skipped."""
    conn.execute("UPDATE petitions SET state='skipped' WHERE issue_id=? AND state='draft' AND to_json='[]'",
                 (issue_id,))
    return conn.execute("SELECT 1 FROM petitions WHERE issue_id=? AND state='draft'", (issue_id,)).fetchone() is not None


def deliver(conn, petition_id: int, subject: str, body: str) -> str:
    """Send a draft petition (To + CC) and record it. Returns the delivery note."""
    p = conn.execute("SELECT * FROM petitions WHERE id=?", (petition_id,)).fetchone()
    to, cc = json.loads(p["to_json"]), json.loads(p["cc_json"])
    if not to:
        raise ValueError("No verified email for this stage. Fill data/authorities.csv first.")
    issue = conn.execute("SELECT * FROM issues WHERE id=?", (p["issue_id"],)).fetchone()
    note = mailer.send(to, cc, subject, body, issue["reporter_email"])
    conn.execute("UPDATE petitions SET state='sent', sent_at=?, subject=?, body=?, delivery=? WHERE id=?",
                 (db.now(), subject, body, note, petition_id))
    conn.execute("UPDATE issues SET status='petition_sent', stage=? WHERE id=?", (p["stage"], issue["id"]))
    cc_note = f", cc {', '.join(cc)}" if cc else ""
    db.log_event(conn, issue["id"], "sent", f"Petition sent to {', '.join(to)}{cc_note} ({note})")
    return note


def _parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts)


def run(now: datetime | None = None, auto_send: bool | None = None) -> list[str]:
    """Escalate every overdue, unresolved issue one level. Safe to run from cron repeatedly.

    Issues whose citizen opted in to auto-escalation are sent immediately when AUTO_SEND=1;
    otherwise the draft waits in the admin queue.
    """
    now = now or datetime.now(timezone.utc)
    if auto_send is None:
        auto_send = os.environ.get("AUTO_SEND") == "1"
    actions: list[str] = []
    with db.connect() as conn:
        issues = conn.execute("SELECT * FROM issues WHERE status NOT IN ('resolved','new')").fetchall()
        for issue in issues:
            if has_pending_draft(conn, issue["id"]):
                continue  # a draft is already waiting
            last = conn.execute("SELECT MAX(sent_at) t FROM petitions WHERE issue_id=? AND state='sent'",
                                (issue["id"],)).fetchone()["t"]
            if not last or (now - _parse(last)).days < sla_days(issue["severity"]):
                continue
            stages = directory.group_by_stage(db.chain_of(issue))
            nxt = issue["stage"] + 1
            if nxt >= len(stages) or stages[nxt][0]["level"] in MANUAL_LEVELS:
                already = conn.execute("SELECT 1 FROM events WHERE issue_id=? AND kind='ready_for_legal'",
                                       (issue["id"],)).fetchone()
                if not already:
                    db.log_event(conn, issue["id"], "ready_for_legal",
                                 "All departments exhausted; needs a human to prepare a tribunal/legal step")
                    actions.append(f"#{issue['id']}: ready for legal review")
                continue
            pid = make_draft(conn, issue, nxt)
            db.log_event(conn, issue["id"], "escalated",
                         f"No resolution after {sla_days(issue['severity'])} days; escalated to {stages[nxt][0]['level']}")
            if auto_send and issue["auto_escalate"]:
                p = conn.execute("SELECT subject, body FROM petitions WHERE id=?", (pid,)).fetchone()
                try:
                    deliver(conn, pid, p["subject"], p["body"])
                    actions.append(f"#{issue['id']}: escalated to {stages[nxt][0]['level']} and sent")
                    continue
                except ValueError:
                    pass  # no verified email at this level; leave as a draft for a human
            actions.append(f"#{issue['id']}: escalation drafted for {stages[nxt][0]['level']}")
    return actions


if __name__ == "__main__":
    db.init_db()
    for line in run():
        print(line)
