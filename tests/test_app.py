import os

import pytest
from fastapi.testclient import TestClient

os.environ.pop("XAI_API_KEY", None)
os.environ["ADMIN_TOKEN"] = "secret"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("app.db.DB_PATH", str(tmp_path / "t.db"))
    from app.main import app
    with TestClient(app) as c:
        yield c


FORM = {"title": "Garbage burning near lake", "description": "Daily burning of waste, thick smoke.",
        "area": "Baner", "reporter_name": "Asha", "reporter_email": "asha@example.com"}


def test_full_flow(client):
    r = client.post("/report", data=FORM)
    assert r.status_code == 200 and "Garbage burning" in r.text
    assert "asha@example.com" not in r.text          # reporter email never public
    assert "Asha" not in r.text                      # name hidden unless opted in
    assert "Aundh Baner" in r.text                   # ward matched
    assert client.get("/admin").status_code == 401
    admin = client.get("/admin?token=secret")
    assert "Review queue" in admin.text and "NO EMAIL ON FILE" in admin.text
    # no verified emails yet -> sending must be refused, not silently dropped
    assert client.post("/admin/petition/1/send", data={"subject": "s", "body": "b"}).status_code == 400


def test_escalation_and_send(client, monkeypatch):
    import app.directory as d
    monkeypatch.setattr(d, "authorities", lambda: [
        {"id": "x", "level": "department", "name": "SWM", "title": "HoD", "department": "PMC",
         "email": "swm@example.gov", "source_url": "", "verified": "true", "topics": "burning"},
        {"id": "y", "level": "regulator", "name": "MPCB", "title": "RO", "department": "MPCB",
         "email": "ro@example.gov", "source_url": "", "verified": "true", "topics": "burning"}])
    client.post("/report", data=FORM)
    client.get("/admin?token=secret")
    assert client.post("/admin/petition/1/send", data={"subject": "s", "body": "b"}, follow_redirects=False).status_code == 400  # ward office has no email
    client.post("/admin/issue/1/escalate")  # -> department
    r = client.post("/admin/petition/2/send", data={"subject": "s", "body": "b"}, follow_redirects=False)
    assert r.status_code == 303
    assert "dry-run" in client.get("/issue/1").text


def test_directory_chain():
    from app import directory
    ward, chain = directory.build_chain("Kharadi", "air")
    assert ward == "Nagar Road-Wadgaon Sheri"
    assert chain[0]["level"] == "ward" and chain[-1]["level"] == "legal"


def test_unverified_emails_are_never_used(client, monkeypatch):
    import app.directory as d
    monkeypatch.setattr(d, "authorities", lambda: [
        {"id": "x", "level": "department", "name": "SWM", "title": "HoD", "department": "PMC",
         "email": "guess@example.gov", "source_url": "", "verified": "false", "topics": "burning"}])
    client.post("/report", data=FORM)
    client.post("/admin/issue/1/escalate", headers={"cookie": "admin_token=secret"})
    assert "NO EMAIL ON FILE" in client.get("/admin?token=secret").text
    assert client.post("/admin/petition/2/send", data={"subject": "s", "body": "b"}).status_code == 400


def test_channels_attached_to_chain():
    from app import directory
    _, chain = directory.build_chain("Baner", "waste")
    care = next(p for p in chain if p.get("id") == "pmc-care")
    assert {c["type"] for c in care["channels"]} >= {"portal", "phone", "whatsapp"}


def _jpeg_with_gps() -> bytes:
    import io
    from PIL import Image
    img = Image.new("RGB", (64, 64), "gray")
    exif = Image.Exif()
    exif[0x8825] = {1: "N", 2: (18.0, 31.0, 0.0)}  # GPS IFD
    buf = io.BytesIO(); img.save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def test_photo_upload_strips_gps_and_routes(client, tmp_path, monkeypatch):
    import io
    from PIL import Image
    monkeypatch.setattr("app.photos.UPLOAD_DIR", tmp_path)
    raw = _jpeg_with_gps()
    assert Image.open(io.BytesIO(raw)).getexif().get_ifd(0x8825)  # sanity: input has GPS
    data = {**FORM, "title": "Broken footpath", "description": "Footpath slabs broken", "area": "Kothrud"}
    r = client.post("/report", data=data, files={"photo": ("a.jpg", raw, "image/jpeg")})
    assert r.status_code == 200 and "<img" in r.text
    saved = next(tmp_path.glob("*.jpg"))
    assert not Image.open(saved).getexif().get_ifd(0x8825)
    assert "Road / Projects Department" in r.text    # footpath -> roads dept
    assert "Electrical" not in r.text


def test_rejects_non_image(client):
    r = client.post("/report", data=FORM, files={"photo": ("a.jpg", b"not an image", "image/jpeg")})
    assert r.status_code == 400


def test_llm_falls_back_across_providers(monkeypatch):
    import httpx
    from app import llm
    monkeypatch.setenv("LLM_PROVIDERS", "groq,gemini")
    monkeypatch.setenv("GROQ_API_KEY", "k1"); monkeypatch.setenv("GROQ_MODEL", "m")
    monkeypatch.setenv("GEMINI_API_KEY", "k2")
    calls = []

    def fake_post(url, **kw):
        calls.append(url)
        req = httpx.Request("POST", url)
        if "groq" in url:
            return httpx.Response(429, request=req)
        return httpx.Response(200, request=req, json={"choices": [{"message": {"content": 'ok ```{"a": 1}```'}}]})

    monkeypatch.setattr(httpx, "post", fake_post)
    assert llm.chat_json([{"role": "user", "content": "x"}]) == {"a": 1}
    assert len(calls) == 2


def test_photos_not_sent_without_opt_in(monkeypatch):
    from app import llm
    monkeypatch.setenv("LLM_PROVIDERS", "gemini"); monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.delenv("LLM_SEND_PHOTOS", raising=False)
    assert not llm.photos_allowed()
    monkeypatch.setenv("LLM_SEND_PHOTOS", "1")
    assert llm.photos_allowed()
    monkeypatch.setenv("LLM_PROVIDERS", "groq"); monkeypatch.setenv("GROQ_API_KEY", "k"); monkeypatch.setenv("GROQ_MODEL", "m")
    assert not llm.photos_allowed()  # groq preset has no vision


# ---- escalation ----
def _dir(monkeypatch):
    import app.directory as d
    rows = [
        {"id": "dept", "level": "department", "name": "SWM", "title": "HoD", "department": "PMC",
         "email": "swm@example.gov", "source_url": "", "verified": "true", "topics": "burning"},
        {"id": "reg", "level": "regulator", "name": "MPCB", "title": "RO", "department": "MPCB",
         "email": "ro@example.gov", "source_url": "", "verified": "true", "topics": "burning"},
        {"id": "exe", "level": "executive", "name": "Commissioner", "title": "Commissioner", "department": "PMC",
         "email": "comm@example.gov", "source_url": "", "verified": "true", "topics": "all"},
        {"id": "ngt", "level": "legal", "name": "NGT", "title": "Registrar", "department": "NGT",
         "email": "ngt@example.gov", "source_url": "", "verified": "true", "topics": "all"}]
    monkeypatch.setattr(d, "authorities", lambda: rows)


def _file_and_send_first(client, severity=3, auto="true"):
    from app import db
    client.post("/report", data={**FORM, "auto_escalate": auto})
    with db.connect() as conn:
        conn.execute("UPDATE issues SET severity=? WHERE id=1", (severity,))
    client.get("/admin?token=secret")
    # stage 0 is the ward office (no email on file), so start from the department
    client.post("/admin/issue/1/escalate")
    assert client.post("/admin/petition/2/send", data={"subject": "s", "body": "b"}, follow_redirects=False).status_code == 303


def _age_petitions(days):
    from datetime import datetime, timedelta, timezone
    from app import db
    old = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    with db.connect() as conn:
        conn.execute("UPDATE petitions SET sent_at=? WHERE state='sent'", (old,))


def test_not_escalated_before_deadline_but_after(client, monkeypatch):
    from app import escalation
    _dir(monkeypatch)
    _file_and_send_first(client, severity=3)
    _age_petitions(9)
    assert escalation.run(auto_send=False) == []            # severity 3 waits 10 days
    _age_petitions(10)
    assert "escalation drafted for regulator" in escalation.run(auto_send=False)[0]
    assert escalation.run(auto_send=False) == []            # idempotent: draft already waiting


def test_urgent_issue_escalates_sooner_and_copies_everyone(client, monkeypatch):
    import json
    from app import db, escalation
    _dir(monkeypatch)
    _file_and_send_first(client, severity=5)
    _age_petitions(2)                                       # severity 5 waits only 2 days
    assert escalation.run(auto_send=False)
    with db.connect() as conn:
        p = conn.execute("SELECT * FROM petitions WHERE state='draft'").fetchone()
    assert json.loads(p["to_json"]) == ["ro@example.gov"]
    assert "swm@example.gov" in json.loads(p["cc_json"])     # earlier stage stays in the loop
    assert "comm@example.gov" in json.loads(p["cc_json"])    # severe issues copy the commissioner
    assert "Copied to" in p["body"]


def test_auto_send_only_with_citizen_consent(client, monkeypatch):
    from app import db, escalation
    _dir(monkeypatch)
    _file_and_send_first(client, severity=5, auto="true")
    _age_petitions(3)
    assert "and sent" in escalation.run(auto_send=True)[0]
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) c FROM petitions WHERE state='sent'").fetchone()["c"] == 2


def test_no_consent_means_draft_only(client, monkeypatch):
    from app import escalation
    _dir(monkeypatch)
    _file_and_send_first(client, severity=5, auto="")
    _age_petitions(3)
    assert "drafted" in escalation.run(auto_send=True)[0]


def test_stops_before_legal_stage(client, monkeypatch):
    from app import db, escalation
    _dir(monkeypatch)
    _file_and_send_first(client, severity=5)
    for _ in range(4):
        _age_petitions(3)
        escalation.run(auto_send=True)
    with db.connect() as conn:
        kinds = [r["kind"] for r in conn.execute("SELECT kind FROM events")]
        levels = conn.execute("SELECT COUNT(*) c FROM petitions WHERE state='sent'").fetchone()["c"]
    assert "ready_for_legal" in kinds and levels == 3        # department, regulator, executive; never auto-NGT


def test_local_provider_needs_no_key_and_allows_photos(monkeypatch):
    import httpx
    from app import llm
    monkeypatch.setenv("LLM_PROVIDERS", "local")
    monkeypatch.delenv("LLM_SEND_PHOTOS", raising=False)
    assert not llm.available() and llm.misconfigured() == ["local"]   # no model yet: visible, not silent
    monkeypatch.setenv("LOCAL_MODEL", "gemma"); monkeypatch.setenv("LOCAL_VISION", "1")
    assert llm.available() and llm.photos_allowed()                   # local vision: no opt-in needed
    seen = {}

    def fake_post(url, **kw):
        seen.update(url=url, headers=kw["headers"])
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"choices": [{"message": {"content": '{"ok": true}'}}]})

    monkeypatch.setattr(httpx, "post", fake_post)
    assert llm.chat_json([{"role": "user", "content": "x"}]) == {"ok": True}
    assert seen["url"].startswith("http://localhost:11434/v1") and "Authorization" not in seen["headers"]


def test_photo_opt_in_still_required_when_a_hosted_vision_provider_is_listed(monkeypatch):
    from app import llm
    monkeypatch.setenv("LLM_PROVIDERS", "local,gemini")
    monkeypatch.setenv("LOCAL_MODEL", "gemma"); monkeypatch.setenv("LOCAL_VISION", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "k"); monkeypatch.delenv("LLM_SEND_PHOTOS", raising=False)
    assert not llm.photos_allowed()   # gemini is a fallback that would receive the photo
