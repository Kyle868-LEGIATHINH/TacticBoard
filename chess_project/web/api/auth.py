"""Authentication, hashed sessions, remember-me, guest upgrade, password reset and profile routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from chess_project.engine.base import normalize_engine_name, select_engine
from chess_project.services.accounts import (
    AccountError,
    AccountLockedError,
    TotpRequiredError,
)
from chess_project.web.api.deps import (
    apply_session_cookies,
    clear_session_cookies,
    current_user,
    enforce_rate_limit,
    get_state,
    public_error,
    request_ip,
    require_user,
    resolve_token,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _merge_client_settings(state: Any, user_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    local_settings = payload.get("local_settings")
    local_timestamps = payload.get("local_timestamps")
    if isinstance(local_settings, dict) and local_settings:
        ts_map = local_timestamps if isinstance(local_timestamps, dict) else None
        return state.settings.merge_with_local(user_id, local_settings, ts_map)
    return state.settings.get(user_id)


@router.post("/register")
async def register(payload: dict[str, Any], request: Request) -> JSONResponse:
    state = get_state(request)
    if not state.admin.is_flag_enabled("registrations_enabled"):
        raise HTTPException(status_code=403, detail="New account registrations are currently disabled.")
    enforce_rate_limit(state, request, "register", 10, 600)
    remember = bool(payload.get("remember", True))
    ua = request.headers.get("user-agent", "")
    try:
        user = state.accounts.register(
            str(payload.get("username") or ""),
            str(payload.get("email") or ""),
            str(payload.get("password") or ""),
            str(payload.get("display_name") or "") or None,
        )
    except AccountError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc
    tokens = state.accounts.create_session_full(int(user["id"]), remember=remember, user_agent=ua)
    settings_bundle = _merge_client_settings(state, int(user["id"]), payload)
    response = JSONResponse(
        {
            "user": user,
            "token": tokens.token,
            "csrf_token": tokens.csrf_token,
            "expires_at": tokens.expires_at,
            "remember": tokens.remember,
            "settings": settings_bundle["settings"],
            "settings_timestamps": settings_bundle["timestamps"],
        }
    )
    apply_session_cookies(response, request, tokens)
    return response


@router.post("/login")
async def login(payload: dict[str, Any], request: Request) -> JSONResponse:
    state = get_state(request)
    enforce_rate_limit(state, request, "login", 15, 600)
    remember = bool(payload.get("remember", False))
    ua = request.headers.get("user-agent", "")
    identifier = str(payload.get("identifier") or payload.get("username") or "")
    password = str(payload.get("password") or "")
    totp_code = str(payload.get("totp_code") or "")
    try:
        user, tokens = state.accounts.login(
            identifier,
            password,
            client_key=request_ip(request),
            remember=remember,
            user_agent=ua,
            totp_code=totp_code,
        )
    except TotpRequiredError as exc:
        return JSONResponse(status_code=401, content={"detail": str(exc), "totp_required": True})
    except AccountLockedError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except AccountError as exc:
        raise HTTPException(status_code=401, detail=public_error(exc)) from exc

    settings_bundle = _merge_client_settings(state, int(user["id"]), payload)
    response = JSONResponse(
        {
            "user": user,
            "token": tokens.token,
            "csrf_token": tokens.csrf_token,
            "expires_at": tokens.expires_at,
            "remember": tokens.remember,
            "settings": settings_bundle["settings"],
            "settings_timestamps": settings_bundle["timestamps"],
        }
    )
    apply_session_cookies(response, request, tokens)
    return response


@router.post("/guest")
async def guest_login(payload: dict[str, Any], request: Request) -> JSONResponse:
    raise HTTPException(
        status_code=403,
        detail="Guest accounts are disabled. Please create an account or sign in to continue.",
    )


@router.post("/upgrade-guest")
async def upgrade_guest(
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    if not state.admin.is_flag_enabled("registrations_enabled"):
        raise HTTPException(status_code=403, detail="Account upgrades are currently disabled.")
    enforce_rate_limit(state, request, "register", 10, 600)
    try:
        updated = state.accounts.upgrade_guest(
            int(user["id"]),
            str(payload.get("username") or ""),
            str(payload.get("email") or ""),
            str(payload.get("password") or ""),
            str(payload.get("display_name") or "") or None,
        )
    except AccountError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc
    return {"user": updated}


@router.post("/logout")
async def logout(request: Request, authorization: str | None = Header(default=None)) -> JSONResponse:
    state = get_state(request)
    token = resolve_token(request, authorization)
    if token:
        state.accounts.logout(token)
    response = JSONResponse({"ok": True})
    clear_session_cookies(response)
    return response


@router.post("/logout-all")
async def logout_all(
    request: Request,
    payload: dict[str, Any] | None = None,
    user: dict[str, Any] = Depends(require_user),
    authorization: str | None = Header(default=None),
) -> JSONResponse:
    state = get_state(request)
    keep_current = bool((payload or {}).get("keep_current", False))
    token = resolve_token(request, authorization)
    revoked = state.accounts.sessions.revoke_all(
        int(user["id"]), except_token=token if keep_current else None
    )
    response = JSONResponse({"ok": True, "revoked": revoked})
    if not keep_current:
        clear_session_cookies(response)
    return response


@router.get("/sessions")
async def list_sessions(
    request: Request,
    user: dict[str, Any] = Depends(require_user),
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    state = get_state(request)
    token = resolve_token(request, authorization)
    return {"sessions": state.accounts.sessions.list_sessions(int(user["id"]), current_token=token)}


@router.delete("/sessions/{session_id}")
async def revoke_session(
    session_id: str,
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    removed = state.accounts.sessions.revoke_session(int(user["id"]), session_id)
    if not removed:
        raise HTTPException(status_code=404, detail="Session not found.")
    return {"ok": True}


@router.get("/me")
async def me(request: Request, authorization: str | None = Header(default=None)) -> JSONResponse:
    state = get_state(request)
    token = resolve_token(request, authorization)
    ua = request.headers.get("user-agent", "")
    resolved = state.accounts.resolve_session(token, rotate=True, user_agent=ua) if token else None
    announcements = state.admin.list_announcements(active_only=True)
    flags = state.admin.get_feature_flags()
    if resolved is None:
        return JSONResponse(
            {
                "user": None,
                "csrf_token": None,
                "announcements": announcements,
                "feature_flags": flags,
            }
        )
    user, tokens = resolved
    settings_bundle = state.settings.get(int(user["id"]))
    cooldown = state.afk.cooldown_status(int(user["id"]))
    ratings_map = state.ratings.all_ratings(int(user["id"]))
    response = JSONResponse(
        {
            "user": user,
            "csrf_token": tokens.csrf_token,
            "expires_at": tokens.expires_at,
            "remember": tokens.remember,
            "settings": settings_bundle["settings"],
            "settings_timestamps": settings_bundle["timestamps"],
            "cooldown": cooldown,
            "online_ratings": ratings_map,
            "announcements": announcements,
            "feature_flags": flags,
        }
    )
    if tokens.rotated or request.cookies.get("neon_csrf") != tokens.csrf_token:
        apply_session_cookies(response, request, tokens)
    return response


@router.post("/change-password")
async def change_password(
    request: Request,
    payload: dict[str, Any],
    user: dict[str, Any] = Depends(require_user),
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    state = get_state(request)
    enforce_rate_limit(state, request, "password", 6, 600)
    keep_current = bool(payload.get("keep_current", True))
    token = resolve_token(request, authorization) if keep_current else None
    try:
        state.accounts.change_password(
            int(user["id"]),
            str(payload.get("current_password") or ""),
            str(payload.get("new_password") or ""),
            keep_token=token,
        )
    except AccountError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc
    return {"ok": True, "message": "Password changed. Other sessions have been signed out."}


@router.post("/password-reset/request")
async def password_reset_request(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    state = get_state(request)
    enforce_rate_limit(state, request, "pwd_reset_req", 5, 900)
    identifier = str(payload.get("identifier") or payload.get("email") or payload.get("username") or "")
    issued = state.accounts.request_password_reset(identifier)
    # Never leak whether an account exists; in local/dev mode optionally return token when DEV_RETURN_RESET_TOKEN=1.
    import os

    result: dict[str, Any] = {
        "ok": True,
        "message": "If a matching account exists, a single-use password reset token has been generated.",
    }
    if issued is not None and os.environ.get("DEV_RETURN_RESET_TOKEN") == "1":
        result["reset_token"] = issued[1]
    return result


@router.post("/password-reset/confirm")
async def password_reset_confirm(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    state = get_state(request)
    enforce_rate_limit(state, request, "pwd_reset_confirm", 8, 900)
    try:
        user = state.accounts.reset_password(
            str(payload.get("token") or ""),
            str(payload.get("new_password") or ""),
        )
    except AccountError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc
    return {"ok": True, "user": {"id": user["id"], "username": user["username"]}}


@router.patch("/profile")
async def update_profile(
    request: Request,
    payload: dict[str, Any],
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    fields = {
        key: payload[key]
        for key in (
            "display_name",
            "theme",
            "analysis_engine",
            "kids_mode",
            "sound",
            "show_coordinates",
            "auto_promote",
        )
        if key in payload
    }
    if "analysis_engine" in fields:
        raw_eng = str(fields["analysis_engine"]).strip().lower()
        if raw_eng == "auto":
            fields["analysis_engine"] = "auto"
        else:
            requested = normalize_engine_name(raw_eng)
            selected, _message, _binary = select_engine(requested, config_path=state.config_path)
            fields["analysis_engine"] = selected
    try:
        updated = state.accounts.update_profile(int(user["id"]), **fields)
    except AccountError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc
    return {"user": updated}


__all__ = ["router"]
