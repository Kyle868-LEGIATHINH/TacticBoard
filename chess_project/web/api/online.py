"""Stateless online multiplayer, settings, ratings, leaderboards, matchmaking, realtime and cron routes."""

from __future__ import annotations

import asyncio
import hmac
import os
import time
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect

from chess_project.online.admin_service import AdminError
from chess_project.online.config import TRANSPORT_CONFIG, config_reference
from chess_project.online.matchmaking import MatchmakingCooldownError, MatchmakingError
from chess_project.online.realtime import InProcessTransport
from chess_project.online.settings_service import SettingsValidationError
from chess_project.online.stateless_games import (
    GameConfigError,
    GameFinished,
    GameForbidden,
    GameNotFound,
    IllegalMove,
    MoveConflict,
    NotYourTurn,
    StatelessGameError,
)
from chess_project.web.api.deps import (
    SESSION_COOKIE,
    current_user,
    enforce_rate_limit,
    get_state,
    require_user,
)
from chess_project.web.state import AppState

router = APIRouter(tags=["online"])


def _map_game_error(exc: StatelessGameError) -> HTTPException:
    if isinstance(exc, GameNotFound):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, GameForbidden):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, MoveConflict):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, (GameFinished, NotYourTurn, IllegalMove, GameConfigError)):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=400, detail=str(exc))


# --- Per-user settings ---


@router.get("/api/settings")
async def get_settings(
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    return state.settings.get(int(user["id"]))


@router.put("/api/settings")
async def put_settings(
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    settings_patch = payload.get("settings") if isinstance(payload.get("settings"), dict) else payload
    timestamps = payload.get("timestamps") if isinstance(payload.get("timestamps"), dict) else None
    strict = bool(payload.get("strict", False))
    try:
        return state.settings.update(
            int(user["id"]),
            settings_patch,
            timestamps=timestamps,
            strict_unknown=strict,
        )
    except SettingsValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/settings/merge")
async def merge_settings(
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    local_settings = payload.get("settings") if isinstance(payload.get("settings"), dict) else {}
    local_ts = payload.get("timestamps") if isinstance(payload.get("timestamps"), dict) else None
    try:
        return state.settings.merge_with_local(int(user["id"]), local_settings, local_ts)
    except SettingsValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/settings/reset")
async def reset_settings(
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    return state.settings.reset(int(user["id"]))


# --- Public config & announcements ---


@router.get("/api/online/config")
async def online_config(request: Request) -> dict[str, Any]:
    state = get_state(request)
    ref = config_reference()
    ref["engine_mode"] = state.engine_mode
    ref["feature_flags"] = state.admin.get_feature_flags()
    ref["announcements"] = state.admin.list_announcements(active_only=True)
    ref["seasons"] = state.ratings.list_seasons()
    return ref


# --- Automatic matchmaking ---


@router.post("/api/online/matchmaking/join")
async def matchmaking_join(
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    if not state.admin.is_flag_enabled("matchmaking_enabled"):
        raise HTTPException(status_code=503, detail="Automatic matchmaking is currently disabled.")
    ranked = bool(payload.get("ranked", False))
    if ranked and not state.admin.is_flag_enabled("ranked_enabled"):
        raise HTTPException(status_code=503, detail="Ranked mode is currently disabled.")
    enforce_rate_limit(state, request, f"mm_join:{user['id']}", 20, 60)
    tc = str(payload.get("time_control") or "rapid")
    try:
        return state.matchmaking.join(int(user["id"]), time_control=tc, ranked=ranked)
    except MatchmakingCooldownError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except MatchmakingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/online/matchmaking/poll")
async def matchmaking_poll(
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    return state.matchmaking.poll(int(user["id"]))


@router.get("/api/online/matchmaking/status")
async def matchmaking_status(
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    return state.matchmaking.poll(int(user["id"]))


@router.post("/api/online/matchmaking/cancel")
async def matchmaking_cancel(
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    return state.matchmaking.cancel(int(user["id"]))


# --- Stateless human-vs-human games ---


@router.get("/api/online/games/active")
async def active_online_game(
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    return {"game": state.online_games.active_game_for_user(int(user["id"]))}


@router.post("/api/online/games")
async def create_online_game(
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    rated = bool(payload.get("rated", False))
    if rated and not state.admin.is_flag_enabled("ranked_enabled"):
        raise HTTPException(status_code=503, detail="Ranked games are currently disabled.")
    enforce_rate_limit(state, request, f"online_create:{user['id']}", 15, 60)

    opponent_id = payload.get("opponent_id")
    opponent_username = str(payload.get("opponent_username") or "").strip()
    if opponent_id is None and opponent_username:
        opp = state.accounts.get_by_username(opponent_username)
        if opp is None:
            raise HTTPException(status_code=404, detail="Opponent user not found.")
        opponent_id = opp["id"]
    if opponent_id is None:
        raise HTTPException(status_code=400, detail="opponent_id or opponent_username is required.")

    color = str(payload.get("color") or "white").lower()
    if color == "black":
        white_id, black_id = int(opponent_id), int(user["id"])
    else:
        white_id, black_id = int(user["id"]), int(opponent_id)
    tc = str(payload.get("time_control") or "rapid")
    try:
        game = state.online_games.create_game(
            white_id=white_id,
            black_id=black_id,
            time_control=tc,
            rated=rated,
        )
    except StatelessGameError as exc:
        raise _map_game_error(exc) from exc
    return {"game": game}


@router.get("/api/online/games/{game_id}")
async def get_online_game(
    game_id: int,
    request: Request,
    user: dict[str, Any] | None = Depends(current_user),
) -> dict[str, Any]:
    state = get_state(request)
    viewer_id = int(user["id"]) if user else None
    try:
        return {"game": state.online_games.get_game(game_id, viewer_id=viewer_id)}
    except StatelessGameError as exc:
        raise _map_game_error(exc) from exc


@router.get("/api/online/games/{game_id}/chat")
async def get_online_chat(
    game_id: int,
    request: Request,
    after_id: int = 0,
    limit: int = 100,
    user: dict[str, Any] | None = Depends(current_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        state.online_games.get_game(game_id, viewer_id=int(user["id"]) if user else None)
    except StatelessGameError as exc:
        raise _map_game_error(exc) from exc
    capped = max(1, min(200, int(limit)))
    if after_id > 0:
        rows = state.db.fetch_all(
            "SELECT id, game_id, user_id, sender_name, sender_role, body, created_at "
            "FROM game_chat_messages WHERE game_id = ? AND id > ? ORDER BY id ASC LIMIT ?",
            (int(game_id), int(after_id), capped),
        )
    else:
        rows = state.db.fetch_all(
            "SELECT id, game_id, user_id, sender_name, sender_role, body, created_at "
            "FROM game_chat_messages WHERE game_id = ? ORDER BY id DESC LIMIT ?",
            (int(game_id), capped),
        )
        rows = list(reversed(rows))
    messages = [
        {
            "id": int(r["id"]),
            "game_id": int(r["game_id"]),
            "user_id": int(r["user_id"]) if r["user_id"] is not None else None,
            "sender_name": str(r["sender_name"]),
            "sender_role": str(r["sender_role"] or "player"),
            "body": str(r["body"]),
            "created_at": float(r["created_at"]),
        }
        for r in rows
    ]
    return {"messages": messages}


@router.post("/api/online/games/{game_id}/chat")
async def post_online_chat(
    game_id: int,
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    enforce_rate_limit(state, request, f"chat:{user['id']}", 20, 30)
    muted_until = user.get("muted_until")
    if muted_until:
        from datetime import datetime, timezone

        try:
            until_dt = datetime.fromisoformat(str(muted_until))
            if until_dt.tzinfo is None:
                until_dt = until_dt.replace(tzinfo=timezone.utc)
            if until_dt > datetime.now(timezone.utc):
                raise HTTPException(status_code=403, detail="Your account is temporarily muted from chat.")
        except ValueError:
            pass
    text = str(payload.get("body") or payload.get("message") or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")
    if len(text) > 300:
        raise HTTPException(status_code=400, detail="Message must be 300 characters or fewer.")
    try:
        game = state.online_games.get_game(game_id, viewer_id=int(user["id"]))
    except StatelessGameError as exc:
        raise _map_game_error(exc) from exc
    if game.get("viewer_color") is None and str(user.get("role") or "user") not in {"admin", "moderator"}:
        raise HTTPException(status_code=403, detail="Only players in this match can send chat messages.")
    now_ts = time.time()
    sender_name = str(user.get("display_name") or user.get("username") or "Player")
    sender_role = str(user.get("role") or "user")
    msg_id = state.db.execute(
        "INSERT INTO game_chat_messages (game_id, user_id, sender_name, sender_role, body, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (int(game_id), int(user["id"]), sender_name, sender_role, text, now_ts),
    )
    msg = {
        "id": int(msg_id),
        "game_id": int(game_id),
        "user_id": int(user["id"]),
        "sender_name": sender_name,
        "sender_role": sender_role,
        "body": text,
        "created_at": now_ts,
    }
    return {"message": msg}


@router.post("/api/online/games/{game_id}/move")
async def submit_online_move(
    game_id: int,
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    expected = payload.get("expected_move_number")
    exp_num = int(expected) if expected is not None else None
    raw_client_ms = payload.get("client_elapsed_ms")
    try:
        client_elapsed_ms = int(raw_client_ms) if raw_client_ms is not None else None
    except (TypeError, ValueError):
        client_elapsed_ms = None
    uci = str(payload.get("uci") or "")
    try:
        game = state.online_games.submit_move(
            game_id,
            int(user["id"]),
            uci,
            expected_move_number=exp_num,
            client_elapsed_ms=client_elapsed_ms,
        )
    except StatelessGameError as exc:
        raise _map_game_error(exc) from exc
    return {"game": game}


@router.post("/api/online/games/{game_id}/heartbeat")
async def online_game_heartbeat(
    game_id: int,
    payload: dict[str, Any] | None,
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    connected = bool((payload or {}).get("connected", True))
    try:
        game = state.online_games.heartbeat(game_id, int(user["id"]), connected=connected)
    except StatelessGameError as exc:
        raise _map_game_error(exc) from exc
    return {"game": game}


@router.post("/api/online/games/{game_id}/claim-timeout")
async def claim_online_timeout(
    game_id: int,
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        game = state.online_games.claim_timeout(game_id, int(user["id"]))
    except StatelessGameError as exc:
        raise _map_game_error(exc) from exc
    return {"game": game}


@router.post("/api/online/games/{game_id}/draw")
async def online_draw_action(
    game_id: int,
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    action = str(payload.get("action") or "offer")
    try:
        game = state.online_games.offer_or_respond_draw(game_id, int(user["id"]), action=action)
    except StatelessGameError as exc:
        raise _map_game_error(exc) from exc
    return {"game": game}


@router.post("/api/online/games/{game_id}/resign")
async def online_resign(
    game_id: int,
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        game = state.online_games.resign(game_id, int(user["id"]))
    except StatelessGameError as exc:
        raise _map_game_error(exc) from exc
    return {"game": game}


@router.post("/api/online/games/{game_id}/abort")
async def online_abort(
    game_id: int,
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        game = state.online_games.abort_game(game_id, int(user["id"]))
    except StatelessGameError as exc:
        raise _map_game_error(exc) from exc
    return {"game": game}


# --- Ratings, expectations, leaderboards, seasons & reports ---


@router.get("/api/online/ratings/expect")
async def expected_rating_delta(
    request: Request,
    white_id: int = Query(...),
    black_id: int = Query(...),
    time_control: str = Query("rapid"),
) -> dict[str, Any]:
    state = get_state(request)
    return state.ratings.pre_game_expectation(white_id, black_id, time_control)


@router.get("/api/online/ratings/me")
async def my_ratings(
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    uid = int(user["id"])
    state.online_games.cleanup_user_games(uid)
    return {
        "ratings": state.ratings.all_ratings(uid),
        "history": state.ratings.rating_history(uid, limit=60),
        "cooldown": state.afk.cooldown_status(uid),
    }


@router.get("/api/online/ratings/user/{user_id}")
async def user_ratings(
    user_id: int,
    request: Request,
    time_control: str | None = Query(default=None),
) -> dict[str, Any]:
    state = get_state(request)
    state.online_games.cleanup_user_games(user_id)
    return {
        "ratings": state.ratings.all_ratings(user_id),
        "history": state.ratings.rating_history(user_id, time_control=time_control, limit=60),
    }


@router.get("/api/online/leaderboards")
async def leaderboards(
    request: Request,
    time_control: str = Query("rapid"),
    scope: str = Query("global"),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    user: dict[str, Any] | None = Depends(current_user),
) -> dict[str, Any]:
    state = get_state(request)
    state.online_games.cleanup_expired_games(limit=25)
    viewer_id = int(user["id"]) if user else None
    return state.ratings.leaderboard(
        time_control,
        scope="friends" if scope == "friends" else "global",
        viewer_id=viewer_id,
        page=page,
        page_size=page_size,
    )


@router.get("/api/online/seasons")
async def seasons(request: Request) -> dict[str, Any]:
    state = get_state(request)
    return {"seasons": state.ratings.list_seasons()}


@router.post("/api/online/reports")
async def submit_report(
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    enforce_rate_limit(state, request, f"report:{user['id']}", 8, 600)
    target_id = payload.get("target_user_id")
    if target_id is None:
        raise HTTPException(status_code=400, detail="target_user_id is required.")
    try:
        return state.admin.create_report(
            int(user["id"]),
            int(target_id),
            game_id=int(payload["game_id"]) if payload.get("game_id") is not None else None,
            category=str(payload.get("category") or "fair_play"),
            details=str(payload.get("details") or ""),
        )
    except AdminError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --- Realtime token & WebSocket subscription ---


@router.post("/api/online/realtime/token")
async def authorize_realtime_channel(
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] | None = Depends(current_user),
) -> dict[str, Any]:
    state = get_state(request)
    channel = str(payload.get("channel") or "").strip()
    if not channel:
        raise HTTPException(status_code=400, detail="channel is required.")
    if channel.startswith("matchmaking:"):
        if user is None or channel != f"matchmaking:{user['id']}":
            raise HTTPException(status_code=403, detail="Cannot subscribe to another user's matchmaking channel.")
    elif not channel.startswith("game:"):
        raise HTTPException(status_code=400, detail="Unsupported channel prefix.")
    client_id = f"user:{user['id']}" if user else "spectator"
    return state.transport.authorize_channel(channel, client_id)


@router.websocket("/ws/online/games/{game_id}")
async def online_game_ws(socket: WebSocket, game_id: int) -> None:
    await socket.accept()
    state: AppState = socket.app.state.chess
    token = socket.query_params.get("token") or socket.cookies.get(SESSION_COOKIE)
    user = state.accounts.user_from_token(token) if token else None
    viewer_id = int(user["id"]) if user else None

    try:
        initial = state.online_games.get_game(game_id, viewer_id=viewer_id)
    except StatelessGameError as exc:
        await socket.send_json({"v": 1, "event": "error", "data": {"detail": str(exc)}})
        await socket.close(code=4404)
        return

    if viewer_id is not None:
        try:
            initial = state.online_games.heartbeat(game_id, viewer_id, connected=True)
        except StatelessGameError:
            pass

    await socket.send_json({"v": 1, "event": "game_state", "data": initial})

    if not isinstance(state.transport, InProcessTransport):
        await socket.close(code=1000)
        return

    max_duration = float(TRANSPORT_CONFIG["ws_max_duration_seconds"])
    started = time.time()
    channel = f"game:{game_id}"

    async def _pump_outbound() -> None:
        async for envelope in state.transport.subscribe(channel):
            if (time.time() - started) >= max_duration:
                break
            refreshed = state.online_games.get_game(game_id, viewer_id=viewer_id)
            await socket.send_json({"v": 1, "event": envelope["event"], "data": refreshed})

    async def _pump_inbound() -> None:
        while (time.time() - started) < max_duration:
            msg = await socket.receive_json()
            action = str(msg.get("action") or "")
            if action == "ping" or action == "heartbeat":
                if viewer_id is not None:
                    snap = state.online_games.heartbeat(game_id, viewer_id, connected=True)
                else:
                    snap = state.online_games.get_game(game_id)
                await socket.send_json({"v": 1, "event": "game_state", "data": snap})
            elif action == "sync":
                snap = state.online_games.get_game(game_id, viewer_id=viewer_id)
                await socket.send_json({"v": 1, "event": "game_state", "data": snap})

    out_task = asyncio.create_task(_pump_outbound())
    in_task = asyncio.create_task(_pump_inbound())
    try:
        await asyncio.wait([out_task, in_task], return_when=asyncio.FIRST_COMPLETED)
    except WebSocketDisconnect:
        pass
    finally:
        out_task.cancel()
        in_task.cancel()
        if viewer_id is not None:
            try:
                state.online_games.heartbeat(game_id, viewer_id, connected=False)
            except StatelessGameError:
                pass


# --- Optional Vercel Cron cleanup endpoint ---


@router.api_route("/api/cron/cleanup", methods=["GET", "POST"])
async def cron_cleanup(
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    expected_secret = os.environ.get("CRON_SECRET", "").strip()
    if expected_secret:
        provided = (authorization or "").strip()
        expected_header = f"Bearer {expected_secret}"
        if not hmac.compare_digest(provided, expected_header):
            raise HTTPException(status_code=401, detail="Invalid cron authorization.")
    state = get_state(request)
    games_finalized = state.online_games.cleanup_expired_games(limit=200)
    queue_cleaned = state.matchmaking.cleanup_stale()
    return {
        "ok": True,
        "games_finalized": games_finalized,
        "stale_queue_removed": queue_cleaned,
    }


__all__ = ["router"]
