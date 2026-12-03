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
