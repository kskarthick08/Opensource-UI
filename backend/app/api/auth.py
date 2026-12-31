"""Auth endpoints (doc 05, 5.2): register, login, refresh, logout, logout-all, me, change-password.

Phase 5 additions (NTT_Data_Hackathon_27 parity):
  - POST /auth/verify-email     — verify email via token
  - POST /auth/forgot-password  — send password reset email
  - POST /auth/reset-password   — apply password reset with token
  - Activity logging on register/login/logout
  - User session creation on login
"""
from __future__ import annotations

from typing import Any

import psycopg
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from app.api.schemas import ChangePasswordIn, LoginIn, ProfilePatch, RegisterIn
from app.core.config import get_settings
from app.core.deps import Deps, current_user, get_deps, rate_limit
from app.core.errors import ApiError
from app.core.security import (
    ACCESS_TTL_S,
    REFRESH_TTL_S,
    create_access_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.db.repo import tokens as tokens_repo
from app.db.repo import users as users_repo

router = APIRouter(prefix="/auth")
COOKIE = "moa_refresh"


def _public(user: dict[str, Any]) -> dict[str, Any]:
    keys = ("id", "email", "display_name", "role", "avatar_url", "settings")
    return {k: user[k] for k in keys if k in user}


def _set_cookie(response: Response, token: str, secure: bool) -> None:
    response.set_cookie(
        COOKIE, token, max_age=REFRESH_TTL_S, httponly=True, samesite="strict", secure=secure, path="/api/auth"
    )


def _clear_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/api/auth")


def _secure(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"


def _client(request: Request) -> tuple[str | None, str | None]:
    ip = request.client.host if request.client else None
    return request.headers.get("user-agent"), ip


AUTH_LIMIT = rate_limit("auth", 10, 60, per="ip")  # doc 05, 5.1: auth 10/min/IP


@router.post("/register", status_code=201, dependencies=[Depends(AUTH_LIMIT)])
async def register(body: RegisterIn, request: Request, deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    if not deps.signup_enabled:
        raise ApiError(403, "forbidden", "Sign-up is disabled")
    settings = get_settings()
    async with deps.pool.connection() as conn:
        first = await users_repo.count_users(conn) == 0  # the first real user becomes admin
        try:
            user = await users_repo.create_user(
                conn, email=body.email.lower(), display_name=body.display_name.strip(),
                password_hash=hash_password(body.password), role="admin" if first else "user",
            )
        except psycopg.errors.UniqueViolation as exc:
            raise ApiError(409, "conflict", "That email is already registered") from exc

        # Activity log
        try:
            from app.api.activity import log_activity
            await log_activity(conn, str(user["id"]), "user.register", "user", str(user["id"]),
                               {"email": user["email"]}, request)
        except Exception:
            pass

        # Send verification email (gracefully disabled when SMTP not configured)
        try:
            from app.core.email import send_verification_email
            await send_verification_email(settings, conn, str(user["id"]), user["email"])
        except Exception:
            pass

    return {"user": _public(user)}


@router.post("/login", dependencies=[Depends(AUTH_LIMIT)])
async def login(
    body: LoginIn, request: Request, response: Response, deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    email = body.email.lower()
    ip = request.client.host if request.client else "?"
    keys = (f"acct:{email}", f"ip:{ip}")
    if any(deps.limiter.locked(k) for k in keys):
        raise ApiError(429, "rate_limited", "Too many failed attempts. Try again later.")
    async with deps.pool.connection() as conn:
        row = await users_repo.get_by_email(conn, email)
        # Always verify (against a dummy hash for unknown emails), so timing does not reveal the account.
        ok = verify_password(row["password_hash"] if row else None, body.password)
        if not (ok and row and row["is_active"]):
            for k in keys:
                deps.limiter.record_failure(k)
            raise ApiError(401, "invalid_credentials", "Invalid email or password")
        for k in keys:
            deps.limiter.reset(k)
        ua, client_ip = _client(request)
        token, _ = await tokens_repo.issue(conn, row["id"], user_agent=ua, ip=client_ip)
        await users_repo.touch_login(conn, row["id"])

        # Create user session record
        try:
            await conn.execute(
                "INSERT INTO user_sessions (user_id, ip_address, user_agent) VALUES (%s, %s, %s)",
                (str(row["id"]), client_ip, ua),
            )
        except Exception:
            pass

        # Activity log
        try:
            from app.api.activity import log_activity
            await log_activity(conn, str(row["id"]), "user.login", "user", str(row["id"]),
                               {"email": row["email"]}, request)
        except Exception:
            pass

    _set_cookie(response, token, _secure(request))
    access = create_access_token(deps.jwt_secret, str(row["id"]), row["role"])
    return {"access_token": access, "expires_in": ACCESS_TTL_S, "user": _public(row)}


@router.post("/refresh")
async def refresh(request: Request, response: Response, deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    cookie = request.cookies.get(COOKIE)
    if not cookie:
        raise ApiError(401, "unauthorized", "No refresh token")
    ua, ip = _client(request)
    async with deps.pool.connection() as conn:
        try:
            token, user_id, _ = await tokens_repo.rotate(conn, hash_refresh_token(cookie), user_agent=ua, ip=ip)
        except tokens_repo.InvalidRefresh as exc:
            _clear_cookie(response)
            raise ApiError(401, "unauthorized", "Refresh token is not valid") from exc
        user = await users_repo.get_by_id(conn, user_id)
    if user is None or not user["is_active"]:
        _clear_cookie(response)
        raise ApiError(401, "unauthorized", "Account not found or disabled")
    _set_cookie(response, token, _secure(request))
    return {"access_token": create_access_token(deps.jwt_secret, str(user["id"]), user["role"]),
            "expires_in": ACCESS_TTL_S}


@router.post("/logout", status_code=204)
async def logout(request: Request, deps: Deps = Depends(get_deps)) -> Response:
    cookie = request.cookies.get(COOKIE)
    if cookie:
        async with deps.pool.connection() as conn:
            await tokens_repo.revoke_by_token_hash(conn, hash_refresh_token(cookie))
            # Mark active sessions as ended
            try:
                ip = request.client.host if request.client else None
                await conn.execute(
                    "UPDATE user_sessions SET is_active = false, ended_at = now() "
                    "WHERE ip_address = %s AND is_active = true",
                    (ip,),
                )
            except Exception:
                pass
    resp = Response(status_code=204)
    _clear_cookie(resp)
    return resp


@router.post("/logout-all", status_code=204)
async def logout_all(user: dict = Depends(current_user), deps: Deps = Depends(get_deps)) -> Response:
    async with deps.pool.connection() as conn:
        await tokens_repo.revoke_all_for_user(conn, user["id"])
    resp = Response(status_code=204)
    _clear_cookie(resp)
    return resp


@router.get("/me")
async def me(user: dict = Depends(current_user)) -> dict[str, Any]:
    return {"user": _public(user)}


@router.patch("/me")
async def patch_me(
    body: ProfilePatch, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> dict[str, Any]:
    async with deps.pool.connection() as conn:
        updated = await users_repo.update_profile(
            conn, user["id"], display_name=body.display_name, avatar_url=body.avatar_url, settings=body.settings
        )
    return {"user": _public(updated or user)}


# ---------------------------------------------------------------------------
# Email verification (phase 5 — NTT_Data_Hackathon_27 parity)
# ---------------------------------------------------------------------------

class VerifyEmailIn(BaseModel):
    token: str


class ForgotPasswordIn(BaseModel):
    email: str


class ResetPasswordIn(BaseModel):
    token: str
    new_password: str


@router.post("/verify-email", dependencies=[Depends(AUTH_LIMIT)])
async def verify_email(body: VerifyEmailIn, deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    """Verify a user's email address using the token sent during registration."""
    async with deps.pool.connection() as conn:
        from app.core.email import verify_email_token
        user_id = await verify_email_token(conn, body.token)
    if not user_id:
        raise ApiError(400, "invalid_token", "Email verification token is invalid or has expired.")
    return {"verified": True, "user_id": user_id}


@router.post("/forgot-password", dependencies=[Depends(AUTH_LIMIT)])
async def forgot_password(body: ForgotPasswordIn, deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    """
    Send a password reset email. Always returns 200 to prevent user enumeration.
    If SMTP is not configured the token is stored but no email is sent.
    """
    settings = get_settings()
    async with deps.pool.connection() as conn:
        from app.core.email import send_password_reset_email
        await send_password_reset_email(settings, conn, body.email.lower())
    return {"sent": True, "note": "If the email exists, a reset link has been sent."}


@router.post("/reset-password", dependencies=[Depends(AUTH_LIMIT)])
async def reset_password(body: ResetPasswordIn, deps: Deps = Depends(get_deps)) -> dict[str, Any]:
    """Apply a password reset using the token from the reset email."""
    async with deps.pool.connection() as conn:
        from app.core.email import apply_password_reset
        ok = await apply_password_reset(conn, body.token, hash_password(body.new_password))
    if not ok:
        raise ApiError(400, "invalid_token", "Password reset token is invalid or has expired.")
    return {"reset": True}


# ---------------------------------------------------------------------------
# Change password (original endpoint, kept intact)
# ---------------------------------------------------------------------------

@router.post("/change-password", status_code=204)
async def change_password(
    body: ChangePasswordIn, request: Request, user: dict = Depends(current_user), deps: Deps = Depends(get_deps)
) -> Response:
    async with deps.pool.connection() as conn:
        stored = await users_repo.get_password_hash(conn, user["id"])
        if not verify_password(stored, body.current_password):
            raise ApiError(401, "invalid_credentials", "Current password is incorrect")
        await users_repo.set_password(conn, user["id"], hash_password(body.new_password))
        await tokens_repo.revoke_all_for_user(conn, user["id"])  # signs out every other session
        ua, ip = _client(request)
        token, _ = await tokens_repo.issue(conn, user["id"], user_agent=ua, ip=ip)
    resp = Response(status_code=204)
    _set_cookie(resp, token, _secure(request))
    return resp
