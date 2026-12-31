"""Authentication endpoints. This implementation requires security review before production."""

import logging
from uuid import UUID, uuid4

import pyotp
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pwdlib.exceptions import UnknownHashError

from app.api.dependencies import client_address, enforce_rate_limit, require_user
from app.core.config import get_settings
from app.core.security import decrypt_mfa_secret, encrypt_mfa_secret, password_hasher, random_token, token_digest
from app.db.session import pool
from app.repositories import auth as repository
from app.schemas.auth import ChallengeRequest, ChangePasswordRequest, Credentials, EmailRequest, RegisterRequest, ResetPasswordRequest, TokenRequest
from app.services import auth as service
from app.services.email import send_auth_link

router = APIRouter(prefix="/api/auth", tags=["authentication"])
settings = get_settings()
logger = logging.getLogger(__name__)
dummy_hash = password_hasher.hash(random_token())
GENERIC_EMAIL_MESSAGE = "If the account can receive this request, an email will be sent."


def error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def verify_password(password: str, encoded: str) -> bool:
    try:
        return password_hasher.verify(password, encoded)
    except (ValueError, UnknownHashError):
        return False


def limit(request: Request, action: str, email: str | None = None) -> None:
    enforce_rate_limit(f"{action}:ip:{client_address(request)}", 30)
    if email:
        enforce_rate_limit(f"{action}:account:{email}", 5)


def login_response(user: dict, tokens: tuple[str, str]) -> JSONResponse:
    access, refresh = tokens
    response = JSONResponse({"access_token": access, "token_type": "bearer", "expires_in": settings.access_minutes * 60, "user": service.public_user(user)})
    response.headers["Cache-Control"] = "no-store"
    service.set_refresh_cookie(response, refresh)
    return response


@router.post("/register")
def register(body: RegisterRequest, request: Request):
    email = str(body.email).strip().lower()
    limit(request, "register", email)
    name = body.display_name.strip()
    if not name:
        raise HTTPException(422, "Display name is required")
    password_hash = password_hasher.hash(body.password)
    token = None
    with pool.connection() as conn:
        user = conn.execute(
            """INSERT INTO users (id, email, display_name, password_hash, role, email_verified)
               VALUES (%s, %s, %s, %s, 'user', %s)
               ON CONFLICT (email) DO NOTHING RETURNING id""",
            (uuid4(), email, name, password_hash, settings.environment == "development" and settings.dev_skip_mfa),
        ).fetchone()
        if user and not (settings.environment == "development" and settings.dev_skip_mfa):
            token = service.create_challenge(conn, user["id"], "verify_email", minutes=60)
    if token:
        try:
            send_auth_link(email, "verify-email", token)
        except Exception:
            logger.exception("Email verification delivery failed")
    return JSONResponse(status_code=202, content={"message": GENERIC_EMAIL_MESSAGE})


@router.post("/resend-verification")
def resend_verification(body: EmailRequest, request: Request):
    email = str(body.email).strip().lower()
    limit(request, "resend-verification", email)
    token = None
    with pool.connection() as conn:
        user = repository.find_user_by_email(conn, email)
        if user and user["is_active"] and not user["email_verified"]:
            token = service.create_challenge(conn, user["id"], "verify_email", minutes=60)
    if token:
        try:
            send_auth_link(email, "verify-email", token)
        except Exception:
            logger.exception("Email verification delivery failed")
    return {"message": GENERIC_EMAIL_MESSAGE}


@router.post("/verify-email")
def verify_email(body: TokenRequest, request: Request):
    limit(request, "verify-email")
    success = False
    with pool.connection() as conn:
        challenge = service.lock_challenge(conn, body.token, "verify_email")
        if challenge:
            conn.execute("UPDATE users SET email_verified = TRUE WHERE id = %s AND is_active = TRUE", (challenge["user_id"],))
            service.consume_challenge(conn, challenge)
            success = True
    if not success:
        return error(400, "invalid_token", "The verification link is invalid or expired.")
    return {"message": "Email verified. Sign in to continue."}


@router.post("/login")
def login(body: Credentials, request: Request):
    email = str(body.email).strip().lower()
    limit(request, "login", email)
    with pool.connection() as conn:
        user = conn.execute("SELECT * FROM users WHERE email = %s FOR UPDATE", (email,)).fetchone()
        valid = verify_password(body.password, user["password_hash"] if user else dummy_hash)
        if not user or not valid or not user["is_active"]:
            return error(401, "invalid_credentials", "Invalid email or password.")
        if settings.environment == "development" and settings.dev_skip_mfa:
            tokens = service.issue_session(conn, user, request.headers.get("user-agent", ""))
        elif not user["email_verified"]:
            return error(403, "verification_required", "Verify your email before signing in.")
        elif not user["mfa_confirmed"]:
            secret = decrypt_mfa_secret(user["mfa_secret"]) if user["mfa_secret"] else pyotp.random_base32()
            if not user["mfa_secret"]:
                conn.execute("UPDATE users SET mfa_secret = %s WHERE id = %s", (encrypt_mfa_secret(secret), user["id"]))
            challenge = service.create_challenge(conn, user["id"], "mfa_enroll")
            response = JSONResponse({"status": "mfa_enrollment_required", "challenge": challenge, "secret": secret, "provisioning_uri": pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name="Opensource UI")})
            response.headers["Cache-Control"] = "no-store"
            return response
        else:
            challenge = service.create_challenge(conn, user["id"], "mfa_login")
            return JSONResponse({"status": "mfa_required", "challenge": challenge}, headers={"Cache-Control": "no-store"})
    return login_response(user, tokens)


def finish_mfa(body: ChallengeRequest, request: Request, purpose: str):
    limit(request, purpose)
    with pool.connection() as conn:
        candidate = conn.execute(
            """SELECT user_id FROM auth_challenges
               WHERE token_hash = %s AND purpose = %s
                 AND consumed_at IS NULL AND expires_at > now() AND attempts < 5""",
            (token_digest(body.challenge), purpose),
        ).fetchone()
    if candidate:
        enforce_rate_limit(f"mfa:account:{candidate['user_id']}", 5)
    outcome = None
    with pool.connection() as conn:
        challenge = service.lock_challenge(conn, body.challenge, purpose)
        if challenge:
            user = conn.execute("SELECT * FROM users WHERE id = %s FOR UPDATE", (challenge["user_id"],)).fetchone()
            allowed = user and user["is_active"] and user["email_verified"] and (purpose != "mfa_enroll" or not user["mfa_confirmed"])
            if allowed and service.consume_totp(conn, user, body.code):
                if purpose == "mfa_enroll":
                    conn.execute("UPDATE users SET mfa_confirmed = TRUE WHERE id = %s", (user["id"],))
                service.consume_challenge(conn, challenge)
                tokens = service.issue_session(conn, user, request.headers.get("user-agent", ""))
                outcome = (user, tokens)
            else:
                service.fail_challenge(conn, challenge)
    if outcome is None:
        return error(401, "invalid_challenge", "The verification code is invalid or expired.")
    return login_response(*outcome)


@router.post("/mfa/verify")
def verify_mfa(body: ChallengeRequest, request: Request):
    return finish_mfa(body, request, "mfa_login")


@router.post("/mfa/enroll")
def enroll_mfa(body: ChallengeRequest, request: Request):
    return finish_mfa(body, request, "mfa_enroll")


@router.post("/refresh")
def refresh(request: Request):
    limit(request, "refresh")
    with pool.connection() as conn:
        tokens = service.rotate_session(conn, request.cookies.get(service.COOKIE_NAME, ""))
    if not tokens:
        return error(401, "unauthorized", "No valid session.")
    access, refresh_token = tokens
    response = JSONResponse({"access_token": access, "token_type": "bearer", "expires_in": settings.access_minutes * 60}, headers={"Cache-Control": "no-store"})
    service.set_refresh_cookie(response, refresh_token)
    return response


@router.get("/me")
def me(user: dict = Depends(require_user)):
    return {"user": service.public_user(user)}


@router.post("/logout", status_code=204)
def logout(request: Request):
    token = request.cookies.get(service.COOKIE_NAME, "")
    if token and len(token) <= 256:
        with pool.connection() as conn:
            conn.execute("UPDATE sessions SET revoked_at = now() WHERE refresh_hash = %s AND revoked_at IS NULL", (token_digest(token),))
    response = Response(status_code=204)
    service.clear_refresh_cookie(response)
    return response


@router.get("/sessions")
def sessions(user: dict = Depends(require_user)):
    with pool.connection() as conn:
        rows = conn.execute("SELECT id, created_at, expires_at, user_agent FROM sessions WHERE user_id = %s AND revoked_at IS NULL AND expires_at > now() ORDER BY created_at DESC", (user["id"],)).fetchall()
    return {"items": [{**row, "id": str(row["id"]), "current": row["id"] == user["session_id"]} for row in rows]}


@router.delete("/sessions/{session_id}", status_code=204)
def revoke(session_id: UUID, user: dict = Depends(require_user)):
    with pool.connection() as conn:
        found = repository.revoke_session(conn, user["id"], session_id)
    if not found:
        raise HTTPException(404, "Session not found")
    return Response(status_code=204)


@router.post("/forgot-password")
def forgot_password(body: EmailRequest, request: Request):
    email = str(body.email).strip().lower()
    limit(request, "forgot-password", email)
    token = None
    with pool.connection() as conn:
        user = repository.find_user_by_email(conn, email)
        if user and user["is_active"] and user["email_verified"]:
            token = service.create_challenge(conn, user["id"], "reset_password", minutes=20)
    if token:
        try:
            send_auth_link(email, "reset-password", token)
        except Exception:
            logger.exception("Password recovery delivery failed")
    return {"message": GENERIC_EMAIL_MESSAGE}


@router.post("/reset-password")
def reset_password(body: ResetPasswordRequest, request: Request):
    limit(request, "reset-password")
    hashed = password_hasher.hash(body.new_password)
    success = False
    with pool.connection() as conn:
        challenge = service.lock_challenge(conn, body.token, "reset_password")
        if challenge:
            user = conn.execute("SELECT * FROM users WHERE id = %s FOR UPDATE", (challenge["user_id"],)).fetchone()
            dev_skip = settings.environment == "development" and settings.dev_skip_mfa
            allowed = user and user["is_active"] and (dev_skip or (user["mfa_confirmed"] and body.code and service.consume_totp(conn, user, body.code)))
            if allowed:
                conn.execute("UPDATE users SET password_hash = %s WHERE id = %s", (hashed, user["id"]))
                service.consume_challenge(conn, challenge)
                conn.execute("UPDATE auth_challenges SET consumed_at = now() WHERE user_id = %s AND consumed_at IS NULL", (user["id"],))
                repository.revoke_all_sessions(conn, user["id"])
                success = True
            else:
                service.fail_challenge(conn, challenge)
    if not success:
        return error(400, "invalid_challenge", "The reset link or verification code is invalid or expired.")
    return {"message": "Password updated. Sign in again."}


@router.post("/change-password")
def change_password(body: ChangePasswordRequest, request: Request, current: dict = Depends(require_user)):
    limit(request, "change-password", str(current["id"]))
    success = False
    with pool.connection() as conn:
        user = conn.execute("SELECT * FROM users WHERE id = %s FOR UPDATE", (current["id"],)).fetchone()
        dev_skip = settings.environment == "development" and settings.dev_skip_mfa
        if user and user["is_active"] and verify_password(body.current_password, user["password_hash"]) and (dev_skip or (user["mfa_confirmed"] and body.code and service.consume_totp(conn, user, body.code))):
            conn.execute("UPDATE users SET password_hash = %s WHERE id = %s", (password_hasher.hash(body.new_password), user["id"]))
            conn.execute("UPDATE auth_challenges SET consumed_at = now() WHERE user_id = %s AND consumed_at IS NULL", (user["id"],))
            repository.revoke_all_sessions(conn, user["id"])
            success = True
    if not success:
        return error(400, "invalid_credentials", "The password or verification code is invalid.")
    response = JSONResponse({"message": "Password updated. Sign in again."})
    service.clear_refresh_cookie(response)
    return response
