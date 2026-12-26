"""Shared FastAPI helpers: auth, cookies, CSRF, rate limiting and error shaping."""

from __future__ import annotations

import os
from typing import Any

from fastapi import Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from chess_project.online.sessions import REMEMBER_DAYS, SessionTokens
from chess_project.web.state import AppState

SESSION_COOKIE = "neon_session"
CSRF_COOKIE = "neon_csrf"


def get_state(request: Request) -> AppState:
    return request.app.state.chess


def json_error(status: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": message})


def request_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    if forwarded:
        return forwarded
    return request.client.host if request.client else "unknown"


def is_secure_request(request: Request) -> bool:
    if os.environ.get("VERCEL") or os.environ.get("FORCE_SECURE_COOKIES") == "1":
        return True
    proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    if proto == "https":
        return True
    return request.url.scheme == "https"


def apply_session_cookies(response: JSONResponse, request: Request, tokens: SessionTokens) -> None:
    secure = is_secure_request(request)
    max_age = REMEMBER_DAYS * 86400 if tokens.remember else None
    response.set_cookie(
        SESSION_COOKIE,
        tokens.token,
        httponly=True,
        secure=secure,
        samesite="lax",
        max_age=max_age,
        path="/",
    )
    response.set_cookie(
        CSRF_COOKIE,
        tokens.csrf_token,
        httponly=False,
        secure=secure,
        samesite="lax",
        max_age=max_age,
        path="/",
    )


def clear_session_cookies(response: JSONResponse) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


def enforce_rate_limit(state: AppState, request: Request, bucket: str, limit: int, window: int) -> None:
    key = f"{bucket}:{request_ip(request)}"
    allowed, retry_after = state.rate_limiter.check(key, limit, window)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Too many requests. Please try again in {retry_after} seconds.",
        )


def bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return None


def resolve_token(request: Request, authorization: str | None) -> str | None:
    token = bearer_token(authorization)
    if not token:
        token = request.cookies.get(SESSION_COOKIE)
    return token


def current_user(request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any] | None:
    state: AppState = request.app.state.chess
    token = resolve_token(request, authorization)
    return state.accounts.user_from_token(token) if token else None


def require_user(user: dict[str, Any] | None = Depends(current_user)) -> dict[str, Any]:
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    return user


def require_staff(user: dict[str, Any] | None = Depends(current_user)) -> dict[str, Any]:
    if user is None:
        raise HTTPException(status_code=403, detail="Administrator, sub-admin, or moderator access required.")
    if str(user.get("role") or "user") not in {"moderator", "subadmin", "admin"}:
        raise HTTPException(status_code=403, detail="Administrator, sub-admin, or moderator access required.")
    return user


def require_admin(user: dict[str, Any] | None = Depends(current_user)) -> dict[str, Any]:
    if user is None or str(user.get("role") or "user") != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required.")
    return user


def public_error(exc: Exception) -> str:
    return str(exc) or "Invalid request."


__all__ = [
    "CSRF_COOKIE",
    "SESSION_COOKIE",
    "apply_session_cookies",
    "bearer_token",
    "clear_session_cookies",
    "current_user",
    "enforce_rate_limit",
    "get_state",
    "is_secure_request",
    "json_error",
    "public_error",
    "request_ip",
    "require_admin",
    "require_staff",
    "require_user",
    "resolve_token",
]
