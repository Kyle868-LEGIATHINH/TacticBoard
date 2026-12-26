"""Server-enforced admin and moderator API routes (/api/admin/*)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from chess_project.online.admin_service import AdminError, AdminForbiddenError, AdminReauthError
from chess_project.web.api.deps import get_state, require_admin, require_staff

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _translate_admin_error(exc: Exception) -> HTTPException:
    if isinstance(exc, AdminForbiddenError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, AdminReauthError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, AdminError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=400, detail=str(exc))


@router.get("/stats")
async def admin_stats(
    request: Request,
    actor: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.admin.system_stats(actor)
    except Exception as exc:
        raise _translate_admin_error(exc) from exc


@router.get("/users")
async def admin_list_users(
    request: Request,
    q: str = Query(""),
    role: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    actor: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.admin.list_users(actor, query=q, role=role, page=page, page_size=page_size)
    except Exception as exc:
        raise _translate_admin_error(exc) from exc


@router.post("/users/{user_id}/moderate")
async def admin_moderate_user(
    user_id: int,
    payload: dict[str, Any],
    request: Request,
    actor: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    state = get_state(request)
    dur = payload.get("duration_hours")
    try:
        updated = state.admin.moderate_user(
            actor,
            user_id,
            kind=str(payload.get("kind") or ""),
            reason=str(payload.get("reason") or ""),
            duration_hours=float(dur) if dur is not None else None,
        )
        return {"user": updated}
    except Exception as exc:
        raise _translate_admin_error(exc) from exc


@router.post("/users/{user_id}/role")
async def admin_change_role(
    user_id: int,
    payload: dict[str, Any],
    request: Request,
    actor: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        updated = state.admin.change_role(
            actor,
            user_id,
            new_role=str(payload.get("role") or ""),
            reason=str(payload.get("reason") or ""),
            admin_password=str(payload.get("admin_password") or ""),
        )
        return {"user": updated}
    except Exception as exc:
        raise _translate_admin_error(exc) from exc


@router.post("/users/{user_id}/rating/adjust")
async def admin_adjust_rating(
    user_id: int,
    payload: dict[str, Any],
    request: Request,
    actor: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    state = get_state(request)
    raw_rating = payload.get("new_rating")
    raw_prov = payload.get("provisional")
    raw_status = str(payload.get("rating_status") or "").strip().lower() or None
    if raw_rating is None and raw_prov is None and raw_status is None:
        raise HTTPException(status_code=400, detail="new_rating, provisional, or rating_status is required.")
    provisional: bool | None = None
    if isinstance(raw_prov, bool):
        provisional = raw_prov
    elif isinstance(raw_prov, str):
        lowered = raw_prov.strip().lower()
        if lowered in {"true", "1", "yes", "on"}:
            provisional = True
        elif lowered in {"false", "0", "no", "off"}:
            provisional = False
    try:
        rating = state.admin.adjust_rating(
            actor,
            user_id,
            time_control=str(payload.get("time_control") or "rapid"),
            new_rating=int(raw_rating) if raw_rating is not None else None,
            reason=str(payload.get("reason") or ""),
            provisional=provisional,
            rating_status=raw_status,
        )
        return {"rating": rating}
    except Exception as exc:
        raise _translate_admin_error(exc) from exc


@router.post("/users/{user_id}/rating/reset")
async def admin_reset_rating(
    user_id: int,
    payload: dict[str, Any],
    request: Request,
    actor: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        rating = state.admin.reset_rating(
            actor,
            user_id,
            time_control=str(payload.get("time_control") or "rapid"),
            reason=str(payload.get("reason") or ""),
            admin_password=str(payload.get("admin_password") or ""),
        )
        return {"rating": rating}
    except Exception as exc:
        raise _translate_admin_error(exc) from exc


@router.post("/users/{user_id}/delete")
async def admin_delete_user(
    user_id: int,
    payload: dict[str, Any],
    request: Request,
    actor: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.admin.delete_account(
            actor,
            user_id,
            reason=str(payload.get("reason") or ""),
            admin_password=str(payload.get("admin_password") or ""),
        )
    except Exception as exc:
        raise _translate_admin_error(exc) from exc


@router.get("/games/live")
async def admin_live_games(
    request: Request,
    actor: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return {"games": state.admin.list_live_games(actor)}
    except Exception as exc:
        raise _translate_admin_error(exc) from exc


@router.get("/games/recent")
async def admin_recent_games(
    request: Request,
    flagged_only: bool = Query(False),
    actor: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return {"games": state.admin.list_recent_online_games(actor, flagged_only=flagged_only)}
    except Exception as exc:
        raise _translate_admin_error(exc) from exc


@router.post("/games/{game_id}/cancel")
async def admin_cancel_game(
    game_id: int,
    payload: dict[str, Any],
    request: Request,
    actor: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return {"game": state.admin.cancel_live_game(actor, game_id, reason=str(payload.get("reason") or ""))}
    except Exception as exc:
        raise _translate_admin_error(exc) from exc


@router.post("/games/{game_id}/reverse")
async def admin_reverse_game(
    game_id: int,
    payload: dict[str, Any],
    request: Request,
    actor: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.admin.reverse_game_result(
            actor,
            game_id,
            reason=str(payload.get("reason") or ""),
            admin_password=str(payload.get("admin_password") or ""),
        )
    except Exception as exc:
        raise _translate_admin_error(exc) from exc


@router.post("/games/{game_id}/clear-flag")
async def admin_clear_fair_play_flag(
    game_id: int,
    payload: dict[str, Any],
    request: Request,
    actor: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.admin.clear_fair_play_flag(actor, game_id, reason=str(payload.get("reason") or "Reviewed"))
    except Exception as exc:
        raise _translate_admin_error(exc) from exc


@router.get("/afk")
async def admin_list_afk(
    request: Request,
    user_id: int | None = Query(default=None),
    actor: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return {"records": state.admin.list_afk(actor, user_id=user_id)}
    except Exception as exc:
        raise _translate_admin_error(exc) from exc


@router.post("/afk/{user_id}/clear")
async def admin_clear_afk(
    user_id: int,
    payload: dict[str, Any],
    request: Request,
    actor: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.admin.clear_afk(actor, user_id, reason=str(payload.get("reason") or ""))
    except Exception as exc:
        raise _translate_admin_error(exc) from exc


@router.get("/reports")
async def admin_list_reports(
    request: Request,
    status: str = Query("open"),
    actor: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return {"reports": state.admin.list_reports(actor, status=status)}
    except Exception as exc:
        raise _translate_admin_error(exc) from exc


@router.post("/reports/{report_id}/resolve")
async def admin_resolve_report(
    report_id: int,
    payload: dict[str, Any],
    request: Request,
    actor: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.admin.resolve_report(
            actor,
            report_id,
            status=str(payload.get("status") or "resolved"),
            resolution_note=str(payload.get("resolution_note") or payload.get("reason") or ""),
        )
    except Exception as exc:
        raise _translate_admin_error(exc) from exc


@router.get("/queue")
async def admin_queue_snapshot(
    request: Request,
    actor: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return {"queue": state.admin.queue_snapshot(actor)}
    except Exception as exc:
        raise _translate_admin_error(exc) from exc


@router.get("/announcements")
async def admin_list_announcements(
    request: Request,
    active_only: bool = Query(False),
    actor: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    state = get_state(request)
    return {"announcements": state.admin.list_announcements(active_only=active_only)}


@router.post("/announcements")
async def admin_create_announcement(
    payload: dict[str, Any],
    request: Request,
    actor: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        ann = state.admin.create_announcement(
            actor,
            title=str(payload.get("title") or ""),
            body=str(payload.get("body") or ""),
            level=str(payload.get("level") or "info"),
            expires_at=str(payload.get("expires_at") or "") or None,
        )
        return {"announcement": ann}
    except Exception as exc:
        raise _translate_admin_error(exc) from exc


@router.delete("/announcements/{announcement_id}")
async def admin_deactivate_announcement(
    announcement_id: int,
    request: Request,
    actor: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.admin.deactivate_announcement(actor, announcement_id)
    except Exception as exc:
        raise _translate_admin_error(exc) from exc


@router.get("/feature-flags")
async def admin_get_flags(
    request: Request,
    actor: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    state = get_state(request)
    return {"feature_flags": state.admin.get_feature_flags()}


@router.put("/feature-flags/{flag_name}")
async def admin_set_flag(
    flag_name: str,
    payload: dict[str, Any],
    request: Request,
    actor: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        flags = state.admin.set_feature_flag(
            actor,
            name=flag_name,
            enabled=bool(payload.get("enabled", True)),
            reason=str(payload.get("reason") or ""),
        )
        return {"feature_flags": flags}
    except Exception as exc:
        raise _translate_admin_error(exc) from exc


@router.post("/seasons")
async def admin_create_season(
    payload: dict[str, Any],
    request: Request,
    actor: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    state = get_state(request)
    name = str(payload.get("name") or "").strip()
    ends_at = str(payload.get("ends_at") or "2099-12-31T23:59:59+00:00").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Season name is required.")
    factor = payload.get("soft_reset_factor")
    season = state.ratings.create_season(
        name,
        ends_at,
        soft_reset_factor=float(factor) if factor is not None else None,
    )
    with state.db.transaction() as tx:
        staff = state.admin._require_staff(actor, admin_only=True)
        state.admin._audit_tx(
            tx,
            staff,
            action="season.create",
            target_type="season",
            target_id=season["id"],
            reason=name,
            details={"ends_at": ends_at},
        )
    return {"season": season}


@router.get("/audit-log")
async def admin_audit_log(
    request: Request,
    action: str = Query(""),
    limit: int = Query(100, ge=1, le=500),
    actor: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return {"entries": state.admin.list_audit_log(actor, action=action, limit=limit)}
    except Exception as exc:
        raise _translate_admin_error(exc) from exc


__all__ = ["router"]
