"""WebSocket endpoints for live games, analysis streaming and LAN rooms."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from chess_project.engine.base import normalize_engine_name
from chess_project.services.game_service import GameError
from chess_project.web.api.games import (
    _bot_should_move,
    _play_bot_move,
    broadcast_game,
)
from chess_project.web.engine_runner import EngineTaskError, EngineTimeout, stream_engine_task
from chess_project.web.state import AppState, game_state, move_features_for_fen

router = APIRouter(tags=["websocket"])


def _state_from_socket(socket: WebSocket) -> AppState:
    return socket.app.state.chess


def _ws_user(socket: WebSocket, state: AppState) -> dict[str, Any] | None:
    token = socket.query_params.get("token")
    if not token:
        token = socket.cookies.get("neon_session")
    return state.accounts.user_from_token(token) if token else None


@router.websocket("/ws/games/{public_id}")
async def game_socket(socket: WebSocket, public_id: str) -> None:
    await socket.accept()
    state = _state_from_socket(socket)
    user = _ws_user(socket, state)
    try:
        state.session_for(public_id)
    except GameError:
        await socket.send_json({"type": "error", "message": "Không tìm thấy ván đấu."})
        await socket.close(code=4404)
        return
    state.connections.setdefault(public_id, set()).add(socket)
    try:
        await socket.send_json({"type": "state", "game": game_state(state, public_id)})
        while True:
            raw = await socket.receive_json()
            action = str(raw.get("action") or "")
            try:
                if action == "move":
                    session = state.session_for(public_id)
                    if session.finished:
                        raise GameError("Ván đấu đã kết thúc.")
                    if session.mode in {"online", "friend"} and user is not None:
                        mover_id = session.white_id if session.board.turn == 0 else session.black_id
                        if mover_id is not None and mover_id != int(user["id"]):
                            raise GameError("Chưa đến lượt của bạn.")
                    if session.mode in {"bot", "practice"}:
                        mover_color = "white" if session.board.turn == 0 else "black"
                        if mover_color != session.human_color:
                            raise GameError("Đang là lượt của máy.")
                    state.games.make_move(int(session.id or 0), str(raw.get("uci") or ""))
                    state.meta_for(public_id).move_engines.append("human")
                    await broadcast_game(state, public_id)
                    if _bot_should_move(state.session_for(public_id)):
                        asyncio.create_task(_auto_bot_move(state, public_id))
                elif action == "hint":
                    session = state.session_for(public_id)
                    if not session.hint_enabled:
                        raise GameError("Gợi ý bị khóa trong ván đấu với người.")
                    result = await _compute_hint(state, session)
                    await socket.send_json({"type": "hint", "hint": result})
                elif action == "takeback":
                    session = state.session_for(public_id)
                    state.games.takeback(int(session.id or 0), 2)
                    meta = state.meta_for(public_id)
                    removed = max(0, len(meta.move_engines) - len(session.history_uci))
                    if removed:
                        del meta.move_engines[-removed:]
                    await broadcast_game(state, public_id)
                elif action == "draw":
                    sub = str(raw.get("subaction") or "offer")
                    session = state.session_for(public_id)
                    session_id = int(session.id or 0)
                    if sub == "offer":
                        state.games.offer_draw(session_id)
                    elif sub == "accept":
                        state.games.respond_draw(session_id, True)
                    elif sub == "decline":
                        state.games.respond_draw(session_id, False)
                    elif sub == "claim":
                        state.games.claim_draw(session_id)
                    await broadcast_game(state, public_id)
                elif action == "resign":
                    session = state.session_for(public_id)
                    color = session.human_color if session.mode in {"bot", "practice"} else None
                    if session.mode in {"online", "friend"} and user is not None:
                        if session.white_id == int(user["id"]):
                            color = "white"
                        elif session.black_id == int(user["id"]):
                            color = "black"
                    state.games.resign(int(session.id or 0), color)
                    await broadcast_game(state, public_id)
                elif action == "switch_engine":
                    session = state.session_for(public_id)
                    requested = normalize_engine_name(str(raw.get("engine") or ""))
                    selected, message, fallback = state.selected_engine(requested)
                    if fallback:
                        raise GameError(message or "Stockfish không khả dụng.")
                    state.games.set_engine(int(session.id or 0), selected, config_path=state.config_path)
                    await broadcast_game(state, public_id)
                elif action == "premove":
                    session = state.session_for(public_id)
                    state.games.set_premove(int(session.id or 0), raw.get("uci"))
                    await socket.send_json({"type": "premove", "premove": raw.get("uci")})
                elif action == "sync":
                    await socket.send_json({"type": "state", "game": game_state(state, public_id)})
                else:
                    raise GameError("Hành động không hợp lệ.")
            except GameError as exc:
                await socket.send_json({"type": "error", "message": str(exc)})
            except HTTPException as exc:
                await socket.send_json({"type": "error", "message": str(exc.detail)})
            except (EngineTimeout, EngineTaskError) as exc:
                await socket.send_json({"type": "error", "message": str(exc)})
    except WebSocketDisconnect:
        pass
    finally:
        state.connections.get(public_id, set()).discard(socket)


async def _compute_hint(state: AppState, session: Any) -> dict[str, Any]:
    result = await stream_engine_task(
        {
            "mode": "hint",
            "engine": session.engine_used,
            "fen": session.fen,
            "chess960": session.board.chess960,
            "depth": 3,
            "movetime_ms": 450,
            "multipv": 3,
            "config_path": state.config_path,
        }
    )
    for item in result.get("top_moves", []):
        item.update(move_features_for_fen(session.fen, str(item.get("uci") or "")))
    session.hints_used += 1
    return result


async def _auto_bot_move(state: AppState, public_id: str) -> None:
    try:
        await _play_bot_move(state, public_id)
        await broadcast_game(state, public_id)
    except Exception:
        pass


@router.websocket("/ws/analysis")
async def analysis_socket(socket: WebSocket) -> None:
    """Stream engine progress for an analysis or review request.

    Protocol (JSON):
      client -> {"action": "analyse", "fen": "...", "engine": "...", ...}
      client -> {"action": "stop"}
      server -> {"type": "progress", "depth": n, "score_text": "...", "lines": [...]}
      server -> {"type": "result", "analysis": {...}}
      server -> {"type": "error", "message": "..."}
    """
    await socket.accept()
    state = _state_from_socket(socket)
    active: asyncio.Task[Any] | None = None
    cancel_event = asyncio.Event()

    async def run_analysis(raw: dict[str, Any]) -> None:
        nonlocal active
        cancel_event.clear()
        mode = str(raw.get("mode") or "analyse")
        requested = normalize_engine_name(str(raw.get("engine") or "stockfish"))
        selected, message, fallback = state.selected_engine(requested)
        fen = str(raw.get("fen") or "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1")
        task: dict[str, Any] = {
            "mode": "review" if mode == "review" else "analyse",
            "engine": selected,
            "fen": fen,
            "start_fen": str(raw.get("start_fen") or fen),
            "moves_uci": [str(move) for move in raw.get("moves_uci") or []],
            "depth": max(1, min(18, int(raw.get("depth") or 8))),
            "movetime_ms": max(100, min(4000, int(raw.get("movetime_ms") or 600))),
            "multipv": max(1, min(5, int(raw.get("multipv") or 3))),
            "config_path": state.config_path,
        }

        async def progress(update: dict[str, Any]) -> None:
            if cancel_event.is_set():
                return
            try:
                await socket.send_json({"type": "progress", **update})
            except Exception:
                cancel_event.set()

        try:
            if mode == "review":
                result = await stream_engine_task(task, timeout_seconds=150.0, on_progress=progress)
            else:
                result = await stream_engine_task(task, timeout_seconds=30.0, on_progress=progress)
            result["engine_fallback"] = fallback
            result["fallback_message"] = result.get("fallback_message") or message
            result["requested_engine"] = requested
            if not cancel_event.is_set():
                await socket.send_json({"type": "result", "analysis": result})
        except asyncio.CancelledError:
            raise
        except (EngineTimeout, EngineTaskError) as exc:
            if not cancel_event.is_set():
                await socket.send_json({"type": "error", "message": str(exc)})
        except Exception as exc:
            if not cancel_event.is_set():
                await socket.send_json({"type": "error", "message": str(exc) or "Không thể phân tích."})

    try:
        while True:
            raw = await socket.receive_json()
            action = str(raw.get("action") or "analyse")
            if action == "stop":
                cancel_event.set()
                if active is not None and not active.done():
                    active.cancel()
                active = None
                await socket.send_json({"type": "stopped"})
                continue
            if active is not None and not active.done():
                cancel_event.set()
                active.cancel()
                try:
                    await active
                except (asyncio.CancelledError, Exception):
                    pass
            active = asyncio.create_task(run_analysis(raw))
    except WebSocketDisconnect:
        cancel_event.set()
        if active is not None and not active.done():
            active.cancel()


@router.websocket("/ws/rooms/{code}")
async def room_socket(socket: WebSocket, code: str) -> None:
    await socket.accept()
    state = _state_from_socket(socket)
    room = state.rooms.rooms.get(code.strip().upper())
    if room is None:
        await socket.send_json({"type": "error", "message": "Không tìm thấy phòng."})
        await socket.close(code=4404)
        return
    token = socket.query_params.get("token")
    role = "spectator"
    if token == room.host_token:
        role = "host"
    elif room.guest_token and token == room.guest_token:
        role = "guest"
    public_id = f"g{room.game_id}"
    state.public_games.setdefault(public_id, room.game_id)
    state.connections.setdefault(public_id, set()).add(socket)
    try:
        await socket.send_json(
            {"type": "room", "room": room.to_dict(), "role": role, "game": game_state(state, public_id)}
        )
        while True:
            raw = await socket.receive_json()
            action = str(raw.get("action") or "")
            try:
                session = state.games.get_session(room.game_id)
                if action == "move":
                    turn_white = session.board.turn == 0
                    host_is_white = room.color == "white"
                    mover_role = "host" if (turn_white == host_is_white) else "guest"
                    if role != "spectator" and role != mover_role:
                        raise GameError("Chưa đến lượt của bạn.")
                    state.games.make_move(room.game_id, str(raw.get("uci") or ""))
                    await broadcast_game(state, public_id)
                elif action == "resign":
                    host_color = room.color
                    guest_color = "black" if room.color == "white" else "white"
                    if role == "host":
                        color = host_color
                    elif role == "guest":
                        color = guest_color
                    else:
                        raise GameError("Chỉ người chơi mới có thể xin thua.")
                    state.games.resign(room.game_id, color)
                    await broadcast_game(state, public_id)
                else:
                    raise GameError("Hành động không hợp lệ.")
            except GameError as exc:
                await socket.send_json({"type": "error", "message": str(exc)})
    except WebSocketDisconnect:
        pass
    finally:
        state.connections.get(public_id, set()).discard(socket)


__all__ = ["router"]
