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
