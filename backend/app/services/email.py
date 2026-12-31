"""SMTP delivery for authentication links."""

import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import urlencode

from app.core.config import get_settings

settings = get_settings()


def send_auth_link(recipient: str, purpose: str, token: str) -> None:
    """Send a single-use link. Never write tokens or links to application logs."""
    if purpose not in {"verify-email", "reset-password"}:
        raise ValueError("Unsupported email purpose")
    if not settings.smtp_host or not settings.smtp_from:
        raise RuntimeError("SMTP is not configured")
    link = f"{settings.public_origin}/?{urlencode({'auth_action': purpose, 'token': token})}"
    message = EmailMessage()
    message["From"] = settings.smtp_from
    message["To"] = recipient
    message["Subject"] = "Verify your email" if purpose == "verify-email" else "Reset your password"
    message.set_content(
        f"Use this one-time link to {'verify your email' if purpose == 'verify-email' else 'reset your password'}:\n\n"
        f"{link}\n\nIf you did not request this, ignore this message."
    )
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
        smtp.ehlo()
        if settings.smtp_starttls:
            smtp.starttls(context=ssl.create_default_context())
            smtp.ehlo()
        if settings.smtp_username:
            smtp.login(settings.smtp_username, settings.smtp_password.get_secret_value())
        smtp.send_message(message)
