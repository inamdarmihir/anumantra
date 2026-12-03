import os
import smtplib
from email.message import EmailMessage


def send(to: list[str], cc: list[str], subject: str, body: str, reply_to: str) -> str:
    """Send via SMTP; returns a delivery note. Dry-run when SMTP_HOST is unset."""
    host = os.environ.get("SMTP_HOST")
    if not host:
        return "dry-run (SMTP not configured)"
    msg = EmailMessage()
    msg["From"] = os.environ.get("SMTP_FROM", "petitions@example.org")
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Reply-To"] = reply_to
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", "587"))) as smtp:
        smtp.starttls()
        if os.environ.get("SMTP_USER"):
            smtp.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
        smtp.send_message(msg)
    return "sent"
