"""Email service — SMTP-based email sending for verification and password reset.

Mirrors NTT_Data_Hackathon_27/backend/app/core/email.py.
Leave SMTP_HOST empty in config to disable all email sending (dev mode).
"""
from __future__ import annotations

import logging
import secrets
import smtplib
from datetime import datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Optional

log = logging.getLogger("moa.email")


def _send_smtp(settings, to: str, subject: str, html_body: str) -> bool:
    """Send an email via SMTP. Returns True on success, False if disabled or failed."""
    if not settings.smtp_host:
        log.info("email_disabled_no_smtp_host", extra={"to": to, "subject": subject})
        return False
    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = settings.smtp_from
        msg["To"] = to
        msg.attach(MIMEText(html_body, "html"))

        with smtplib.SMTP(settings.smtp_host, settings.smtp_port) as smtp:
            smtp.ehlo()
            if settings.smtp_port != 25:
                smtp.starttls()
            if settings.smtp_user and settings.smtp_password:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.sendmail(settings.smtp_from, [to], msg.as_string())
        log.info("email_sent", extra={"to": to, "subject": subject})
        return True
    except Exception as exc:
        log.warning("email_send_failed", extra={"to": to, "error": str(exc)[:200]})
        return False


def generate_token(length: int = 32) -> str:
    """Generate a URL-safe random token."""
    return secrets.token_urlsafe(length)


# ---------------------------------------------------------------------------
# Email verification
# ---------------------------------------------------------------------------

async def send_verification_email(settings, conn, user_id: str, email: str) -> bool:
    """
    Generate a verification token, store it in the DB, and send the email.
    Returns True if the email was dispatched (or if SMTP is disabled — token is stored either way).
    """
    token = generate_token()
    expires = datetime.now(timezone.utc) + timedelta(hours=24)

    await conn.execute(
        "UPDATE users SET email_verify_token = %s, email_verify_expires = %s WHERE id = %s",
        (token, expires, user_id),
    )

    verify_url = f"{settings.app_base_url}/verify-email?token={token}"
    html = f"""
    <h2>Verify your MOA Chat account</h2>
    <p>Click the link below to verify your email address. The link expires in 24 hours.</p>
    <p><a href="{verify_url}">{verify_url}</a></p>
    <p>If you did not create an account, you can safely ignore this email.</p>
    """
    return _send_smtp(settings, email, "Verify your MOA Chat email", html)


async def verify_email_token(conn, token: str) -> Optional[str]:
    """
    Validate a verification token and mark the user as verified.
    Returns the user_id on success, None on failure/expiry.
    """
    row = await (await conn.execute(
        "SELECT id FROM users WHERE email_verify_token = %s AND email_verify_expires > now() AND email_verified = false",
        (token,),
    )).fetchone()
    if not row:
        return None
    user_id = str(row["id"])
    await conn.execute(
        "UPDATE users SET email_verified = true, email_verify_token = NULL, email_verify_expires = NULL WHERE id = %s",
        (user_id,),
    )
    return user_id


# ---------------------------------------------------------------------------
# Password reset
# ---------------------------------------------------------------------------

async def send_password_reset_email(settings, conn, email: str) -> bool:
    """
    Generate a password reset token for the given email (if the user exists) and send the email.
    Always returns True to avoid user enumeration — callers should not reveal whether an email exists.
    """
    row = await (await conn.execute(
        "SELECT id FROM users WHERE email = %s AND is_active = true",
        (email,),
    )).fetchone()
    if not row:
        return True  # silently succeed — don't reveal if email exists

    token = generate_token()
    expires = datetime.now(timezone.utc) + timedelta(hours=1)
    await conn.execute(
        "UPDATE users SET password_reset_token = %s, password_reset_expires = %s WHERE id = %s",
        (token, expires, str(row["id"])),
    )

    reset_url = f"{settings.app_base_url}/reset-password?token={token}"
    html = f"""
    <h2>Reset your MOA Chat password</h2>
    <p>Click the link below to reset your password. The link expires in 1 hour.</p>
    <p><a href="{reset_url}">{reset_url}</a></p>
    <p>If you did not request a password reset, you can safely ignore this email.</p>
    """
    return _send_smtp(settings, email, "Reset your MOA Chat password", html)


async def verify_reset_token(conn, token: str) -> Optional[str]:
    """
    Validate a password reset token.
    Returns the user_id on success, None on failure/expiry.
    """
    row = await (await conn.execute(
        "SELECT id FROM users WHERE password_reset_token = %s AND password_reset_expires > now()",
        (token,),
    )).fetchone()
    return str(row["id"]) if row else None


async def apply_password_reset(conn, token: str, new_password_hash: str) -> bool:
    """
    Set a new password and clear the reset token.
    Returns True on success.
    """
    user_id = await verify_reset_token(conn, token)
    if not user_id:
        return False
    await conn.execute(
        "UPDATE users SET password_hash = %s, password_reset_token = NULL, password_reset_expires = NULL WHERE id = %s",
        (new_password_hash, user_id),
    )
    return True
