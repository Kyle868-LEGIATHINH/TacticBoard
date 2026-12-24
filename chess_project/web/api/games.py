"""Game routes, move validation, clocks, hints and LAN lobby bridge."""

from __future__ import annotations

import asyncio
import os
import random
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from chess_project.engine.base import (
    ORIGINAL_MODEL,
    STOCKFISH_ENGINE,
    normalize_engine_name,
    select_engine,
)
from chess_project.engine.board import Board
from chess_project.engine.constants import START_FEN
from chess_project.services.bot_timing import TimingContext, compute_delay_ms
from chess_project.services.bots import BOTS_BY_LEVEL, BotPlayer, list_bots
from chess_project.services.game_service import BLACK, GameError, TIME_CONTROLS, WHITE
from chess_project.web.api.deps import (
    current_user,
    enforce_rate_limit,
    get_state,
    public_error,
    require_user,
)
from chess_project.web.engine_runner import EngineTaskError, EngineTimeout, run_engine_task
from chess_project.web.state import GameMeta, game_state, move_features_for_fen

router = APIRouter(prefix="/api", tags=["games"])

BOT_MOVETIME_MS = {1: 70, 2: 110, 3: 160, 4: 230, 5: 320, 6: 460, 7: 650, 8: 900}
BOT_DEPTH = {1: 1, 2: 1, 3: 2, 4: 2, 5: 3, 6: 3, 7: 4, 8: 5}


@router.get("/health")
async def health() -> dict[str, Any]:
    return {"ok": True, "app": "Neon Chess Web", "version": "1.0.0"}


@router.get("/engines")
async def engines(request: Request) -> dict[str, Any]:
    state = get_state(request)
    catalog = state.engine_catalog(refresh=True)
    by_id = {item["id"]: item for item in catalog}
    default_engine = STOCKFISH_ENGINE if by_id.get(STOCKFISH_ENGINE, {}).get("available") else ORIGINAL_MODEL
    return {
        "engines": catalog,
        "default": default_engine,
        "stockfish_available": bool(by_id.get(STOCKFISH_ENGINE, {}).get("available")),
    }


@router.get("/bots")
async def bots() -> dict[str, Any]:
    return {
        "bots": list_bots(),
        "time_controls": {
            "bullet": {"label": "Bullet · 1+0", "initial": 60, "increment": 0},
            "blitz": {"label": "Blitz · 3+2", "initial": 180, "increment": 2},
            "rapid": {"label": "Rapid · 10+5", "initial": 600, "increment": 5},
            "daily": {"label": "Daily · 24h", "initial": 86400, "increment": 0},
        },
        "variants": [
            {"id": "standard", "label": "Cờ vua tiêu chuẩn"},
            {"id": "chess960", "label": "Chess960"},
            {"id": "solo", "label": "Solo-style"},
            {"id": "king-of-the-hill", "label": "King of the Hill"},
        ],
    }


def _create_game_payload(state: Any, payload: dict[str, Any], user: dict[str, Any] | None) -> dict[str, Any]:
    mode = str(payload.get("mode") or "bot")
    if mode not in {"bot", "practice", "local", "friend", "online", "analysis"}:
        raise HTTPException(status_code=400, detail="Chế độ chơi không hợp lệ.")
    requested_engine = normalize_engine_name(str(payload.get("engine") or STOCKFISH_ENGINE))
    color = str(payload.get("color") or "white")
    if color == "random":
        color = "white"
    if mode == "friend":
        color = "white"
    selected_engine, engine_message, fallback = state.selected_engine(requested_engine)
    variant = str(payload.get("variant") or "standard")
    time_control = str(payload.get("time_control") or "rapid")
    bot_level = max(1, min(8, int(payload.get("bot_level") or 3)))
    start_fen = str(payload.get("fen") or START_FEN)
    try:
        session = state.games.create_game(
            mode=mode,
            variant=variant,
            time_control=time_control,
            bot_level=bot_level,
            user_id=int(user["id"]) if user else None,
            user_name=str(user["display_name"]) if user else str(payload.get("user_name") or "Khách"),
            opponent_name=str(payload.get("opponent_name") or "Đối thủ"),
            color=color,
            start_fen=start_fen,
            rated=bool(payload.get("rated")) and bool(user),
            initial_seconds=payload.get("initial_seconds"),
            increment_seconds=payload.get("increment_seconds"),
            engine=selected_engine,
            config_path=state.config_path,
        )
    except (GameError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc

    # Normalize human-friendly modes and color/player ownership in the web layer
    # without changing the interface-independent domain service.
    if mode == "online" and user is not None:
        session.white_id = int(user["id"]) if color == "white" else None
        session.black_id = int(user["id"]) if color == "black" else None
    session.engine_used = selected_engine
    if mode in {"bot", "practice"}:
        session.bot_engine = selected_engine
    session.hint_enabled = mode in {"bot", "practice", "analysis"}
    session.rated = bool(session.rated and mode in {"bot", "online"} and variant == "standard")
    session.last_move_at = time.time()

    public_id = f"g{int(session.id or 0)}-{int(time.time() * 1000) % 1_000_000}"
    meta = GameMeta(
        public_id=public_id,
        start_fen=start_fen,
        engine_requested=requested_engine,
        engine_message=engine_message,
        engine_fallback=fallback,
        chess960=variant == "chess960",
    )
    _apply_bot_timing_prefs(meta, payload)
    state.register_game(session, meta)
    data = game_state(state, public_id)
    data["engine_message"] = engine_message
    data["engine_fallback"] = fallback
    data["requested_engine"] = requested_engine
    data["engine_label"] = "Stockfish" if selected_engine == STOCKFISH_ENGINE else "Mô hình gốc"
    return data


@router.post("/games")
async def create_game(
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] | None = Depends(current_user),
) -> dict[str, Any]:
    state = get_state(request)
    enforce_rate_limit(state, request, "create_game", 90, 60)
    data = _create_game_payload(state, payload, user)
    public_id = data["public_id"]
    # If the human chose black, the bot moves first.
    session = state.session_for(public_id)
    if session.mode in {"bot", "practice"} and not session.finished:
        bot_turn = (session.board.turn == 0 and session.human_color == "black") or (
            session.board.turn == 1 and session.human_color == "white"
        )
        if bot_turn:
            asyncio.create_task(_auto_bot_move(state, public_id))
    return data


@router.get("/games/{public_id}")
async def get_game(public_id: str, request: Request) -> dict[str, Any]:
    state = get_state(request)
    try:
        return game_state(state, public_id)
    except GameError as exc:
        raise HTTPException(status_code=404, detail=public_error(exc)) from exc


@router.post("/games/{public_id}/move")
async def move(
    public_id: str,
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] | None = Depends(current_user),
) -> dict[str, Any]:
    state = get_state(request)
    enforce_rate_limit(state, request, "move", 300, 60)
    try:
        session = state.session_for(public_id)
        state.games._update_clock(session)
        if session.finished:
            raise GameError("Ván đấu đã kết thúc.")
        if session.mode in {"online", "friend"} and user is not None:
            mover_id = session.white_id if session.board.turn == 0 else session.black_id
            if mover_id is not None and mover_id != int(user["id"]):
                raise HTTPException(status_code=403, detail="Chưa đến lượt của bạn.")
        if session.mode in {"bot", "practice"}:
            expected = session.human_color
            mover_color = "white" if session.board.turn == 0 else "black"
            if mover_color != expected:
                raise GameError("Đang là lượt của máy.")
        uci = str(payload.get("uci") or "").strip().lower()
        data = state.games.make_move(int(session.id or 0), uci)
        meta = state.meta_for(public_id)
        _apply_bot_timing_prefs(meta, payload)
        meta.move_engines.append("human")
    except GameError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc
    await broadcast_game(state, public_id)
    result = game_state(state, public_id)
    session = state.session_for(public_id)
    if _bot_should_move(session):
        asyncio.create_task(_auto_bot_move(state, public_id))
    return result


@router.post("/games/{public_id}/bot-move")
async def bot_move(public_id: str, request: Request) -> dict[str, Any]:
    state = get_state(request)
    try:
        state.session_for(public_id)
    except GameError as exc:
        raise HTTPException(status_code=404, detail=public_error(exc)) from exc
    try:
        data = await _play_bot_move(state, public_id)
    except GameError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc
    await broadcast_game(state, public_id)
    return data


@router.post("/games/{public_id}/hint")
async def hint(public_id: str, request: Request) -> dict[str, Any]:
    state = get_state(request)
    enforce_rate_limit(state, request, "hint", 45, 60)
    try:
        session = state.session_for(public_id)
    except GameError as exc:
        raise HTTPException(status_code=404, detail=public_error(exc)) from exc
    if session.finished:
        raise HTTPException(status_code=400, detail="Ván đấu đã kết thúc.")
    if not session.hint_enabled:
        raise HTTPException(status_code=403, detail="Gợi ý bị khóa trong ván đấu với người.")
    meta = state.meta_for(public_id)
    try:
        result = await run_engine_task(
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
    except (EngineTimeout, EngineTaskError) as exc:
        raise HTTPException(status_code=503, detail=public_error(exc)) from exc
    # Keep feature flags accurate even if a native fallback was used.
    for item in result.get("top_moves", []):
        features = move_features_for_fen(session.fen, str(item.get("uci") or ""))
        item.update(features)
    if result.get("best_uci"):
        features = move_features_for_fen(session.fen, str(result["best_uci"]))
        result["features"] = features
        reasons: list[str] = []
        if features.get("capture"):
            reasons.append("ăn quân")
        if features.get("check"):
            reasons.append("chiếu vua")
        if features.get("promotion"):
            reasons.append("phong cấp")
        if features.get("castle"):
            reasons.append("nhập thành")
        if features.get("threat"):
            reasons.append("tạo đe dọa")
        if features.get("defense"):
            reasons.append("bảo vệ quân")
        reason = ", ".join(reasons) if reasons else "cải thiện vị trí quân"
        result["explanation"] = (
            f"Gợi ý ({result.get('engine_label', 'Mô hình gốc')}): {result.get('san')} "
            f"({reason}), đánh giá {result.get('score_text', '0.00')}."
        )
    session.hints_used += 1
    result["hints_used"] = session.hints_used
    return result


@router.post("/games/{public_id}/engine")
async def switch_engine(
    public_id: str,
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] | None = Depends(current_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        session = state.session_for(public_id)
        requested = normalize_engine_name(str(payload.get("engine") or ""))
        selected, message, fallback = state.selected_engine(requested)
        if fallback:
            raise GameError(message or "Stockfish không khả dụng.")
        data = state.games.set_engine(int(session.id or 0), selected, config_path=state.config_path)
        meta = state.meta_for(public_id)
        meta.engine_requested = requested
        meta.engine_message = None
        meta.engine_fallback = False
    except GameError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc
    await broadcast_game(state, public_id)
    return game_state(state, public_id)


@router.post("/games/{public_id}/takeback")
async def takeback(public_id: str, request: Request, plies: int = 2) -> dict[str, Any]:
    state = get_state(request)
    try:
        session = state.session_for(public_id)
        state.games.takeback(int(session.id or 0), max(1, min(4, plies)))
        meta = state.meta_for(public_id)
        removed = max(0, len(meta.move_engines) - max(0, len(session.history_uci)))
        if removed:
            del meta.move_engines[-removed:]
    except GameError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc
    await broadcast_game(state, public_id)
    return game_state(state, public_id)


@router.post("/games/{public_id}/draw")
async def draw(public_id: str, payload: dict[str, Any], request: Request) -> dict[str, Any]:
    state = get_state(request)
    action = str(payload.get("action") or "offer")
    try:
        session = state.session_for(public_id)
        session_id = int(session.id or 0)
        if action == "offer":
            state.games.offer_draw(session_id)
        elif action == "accept":
            state.games.respond_draw(session_id, True)
        elif action == "decline":
            state.games.respond_draw(session_id, False)
        elif action == "claim":
            state.games.claim_draw(session_id)
        else:
            raise HTTPException(status_code=400, detail="Hành động đề nghị hòa không hợp lệ.")
    except GameError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc
    await broadcast_game(state, public_id)
    return game_state(state, public_id)


@router.post("/games/{public_id}/resign")
async def resign(
    public_id: str,
    request: Request,
    user: dict[str, Any] | None = Depends(current_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        session = state.session_for(public_id)
        color: str | None = None
        if session.mode in {"online", "friend"} and user is not None:
            if session.white_id == int(user["id"]):
                color = "white"
            elif session.black_id == int(user["id"]):
                color = "black"
            else:
                raise HTTPException(status_code=403, detail="Bạn không thuộc ván đấu này.")
        if color is None and session.mode in {"bot", "practice"}:
            color = session.human_color
        state.games.resign(int(session.id or 0), color)
    except GameError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc
    await broadcast_game(state, public_id)
    return game_state(state, public_id)


@router.post("/games/{public_id}/premove")
async def premove(public_id: str, payload: dict[str, Any], request: Request) -> dict[str, Any]:
    state = get_state(request)
    try:
        session = state.session_for(public_id)
        uci = payload.get("uci")
        data = state.games.set_premove(int(session.id or 0), str(uci) if uci else None)
    except GameError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc
    return data


@router.get("/games/{public_id}/pgn")
async def pgn(public_id: str, request: Request) -> dict[str, Any]:
    state = get_state(request)
    try:
        session = state.session_for(public_id)
        text = state.games.save_as_pgn(int(session.id or 0))
    except GameError as exc:
        raise HTTPException(status_code=404, detail=public_error(exc)) from exc
    return {"pgn": text, "fen": session.fen, "moves_uci": list(session.history_uci)}


@router.post("/games/{public_id}/sync")
async def sync(public_id: str, request: Request) -> dict[str, Any]:
    state = get_state(request)
    try:
        data = game_state(state, public_id)
    except GameError as exc:
        raise HTTPException(status_code=404, detail=public_error(exc)) from exc
    if data["finished"]:
        await broadcast_game(state, public_id)
    return data


@router.post("/rooms")
async def create_room(
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] | None = Depends(current_user),
) -> dict[str, Any]:
    state = get_state(request)
    enforce_rate_limit(state, request, "room_create", 30, 60)
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required (sign in or start a guest session).")
    from chess_project.online.stateless_games import StatelessGameError

    try:
        game = state.online_games.create_room(
            int(user["id"]),
            color=str(payload.get("color") or "white"),
            time_control=str(payload.get("time_control") or "rapid"),
            rated=bool(payload.get("rated")),
        )
    except StatelessGameError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "room": {"code": game.get("room_code"), "game_id": game.get("id"), "status": game.get("status")},
        "game": game,
    }


@router.post("/rooms/{code}/join")
async def join_room(
    code: str,
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] | None = Depends(current_user),
) -> dict[str, Any]:
    state = get_state(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required (sign in or start a guest session).")
    from chess_project.online.stateless_games import GameNotFound, StatelessGameError

    try:
        game = state.online_games.join_room(code, int(user["id"]))
    except GameNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except StatelessGameError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "room": {"code": game.get("room_code"), "game_id": game.get("id"), "status": game.get("status")},
        "game": game,
    }


@router.get("/rooms/{code}")
async def room_info(
    code: str,
    request: Request,
    user: dict[str, Any] | None = Depends(current_user),
) -> dict[str, Any]:
    state = get_state(request)
    from chess_project.online.stateless_games import GameNotFound

    try:
        game = state.online_games.get_room(code, viewer_id=int(user["id"]) if user else None)
    except GameNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        "room": {"code": game.get("room_code"), "game_id": game.get("id"), "status": game.get("status")},
        "game": game,
    }


def _bot_should_move(session: Any) -> bool:
    if session.finished or session.mode not in {"bot", "practice"}:
        return False
    if not session.board.has_legal_move():
        return False
    turn_color = "white" if session.board.turn == 0 else "black"
    return turn_color != session.human_color


async def _auto_bot_move(state: Any, public_id: str) -> None:
    try:
        await _play_bot_move(state, public_id)
        await broadcast_game(state, public_id)
    except Exception:
        pass


def _apply_bot_timing_prefs(meta: GameMeta, payload: dict[str, Any] | None) -> None:
    if not isinstance(payload, dict):
        return
    speed = payload.get("bot_speed")
    if isinstance(speed, str):
        normalized = speed.strip().lower()
        if normalized in {"instant", "fast", "human", "slow", "custom"}:
            meta.bot_speed = normalized
    think_ms = payload.get("bot_think_ms")
    if think_ms is not None:
        try:
            meta.bot_think_ms = max(0, min(15_000, int(think_ms)))
        except (TypeError, ValueError):
            pass


def _compute_web_bot_delay_ms(
    session: Any,
    meta: GameMeta,
    profile: BotPlayer,
    move_uci: str,
) -> int:
    if os.environ.get("NEON_CHESS_BOT_DELAY_ZERO") == "1":
        return 0
    bot_color = BLACK if session.board.turn == BLACK else WHITE
    remaining_ms = session.remaining_ms(bot_color)
    if meta.bot_speed == "instant" or remaining_ms <= 0:
        return 0
    if meta.bot_speed == "custom" and meta.bot_think_ms is not None:
        context = TimingContext.from_board(
            session.board,
            move_uci,
            time_control=session.time_control,
            remaining_ms=remaining_ms,
            initial_ms=max(1, session.initial_seconds) * 1000,
            increment_ms=session.increment_seconds * 1000,
            history_uci=list(session.history_uci),
        )
        factor = max(0.50, min(1.75, random.lognormvariate(0.0, 0.38)))
        if context.forced_move:
            factor *= 0.35
        elif context.obvious_recapture:
            factor *= 0.55
        elif random.random() < 0.08:
            factor *= 1.45
        jittered = int(meta.bot_think_ms * factor)
        cap = max(0, min(int(remaining_ms * 0.5), remaining_ms - 500))
        return max(350 if cap >= 350 else 0, min(jittered, cap))
    context = TimingContext.from_board(
        session.board,
        move_uci,
        time_control=session.time_control,
        remaining_ms=remaining_ms,
        initial_ms=max(1, session.initial_seconds) * 1000,
        increment_ms=session.increment_seconds * 1000,
        history_uci=list(session.history_uci),
    )
    return compute_delay_ms(
        context,
        personality=getattr(profile, "personality", "balanced"),
        speed=meta.bot_speed,
    )


async def _play_bot_move(state: Any, public_id: str) -> dict[str, Any]:
    session = state.session_for(public_id)
    if session.finished:
        raise GameError("Ván đấu đã kết thúc.")
    if session.mode not in {"bot", "practice"}:
        raise GameError("Chỉ ván đấu với máy mới có nước đi của máy.")
    meta = state.meta_for(public_id)
    profile = BOTS_BY_LEVEL.get(session.bot_level or 3, BOTS_BY_LEVEL[3])
    engine_name = session.bot_engine or session.engine_used
    started_at = time.monotonic()
    task = {
        "mode": "best_move",
        "engine": engine_name,
        "fen": session.fen,
        "chess960": session.board.chess960,
        "level": profile.level,
        "elo": profile.elo,
        "depth": BOT_DEPTH.get(profile.level, 2),
        "movetime_ms": BOT_MOVETIME_MS.get(profile.level, 200),
        "config_path": state.config_path,
    }
    try:
        result = await run_engine_task(task, timeout_seconds=20.0)
        move_uci = result.get("best_move")
        used_engine = normalize_engine_name(str(result.get("engine") or engine_name))
    except (EngineTimeout, EngineTaskError):
        move_uci = None
        used_engine = engine_name
    if not move_uci:
        # Fallback inside the domain service (also handles single-legal-move cases).
        data = state.games.bot_move(int(session.id or 0))
        meta.move_engines.append(session.bot_engine or session.engine_used)
        return game_state(state, public_id)
    delay_ms = _compute_web_bot_delay_ms(session, meta, profile, str(move_uci))
    elapsed_ms = int((time.monotonic() - started_at) * 1000)
    wait_ms = max(0, delay_ms - elapsed_ms)
    if wait_ms > 0:
        await asyncio.sleep(wait_ms / 1000.0)
        if session.finished:
            raise GameError("Ván đấu đã kết thúc.")
    data = state.games.make_move(int(session.id or 0), str(move_uci), by_bot=True)
    meta.move_engines.append(used_engine)
    if used_engine != session.bot_engine:
        session.bot_engine = used_engine
    return game_state(state, public_id)


async def broadcast_game(state: Any, public_id: str) -> None:
    sockets = list(state.connections.get(public_id, set()))
    if not sockets:
        return
    try:
        data = game_state(state, public_id)
    except GameError:
        return
    import json

    payload = json.dumps({"type": "state", "game": data}, ensure_ascii=False)
    for socket in sockets:
        try:
            await socket.send_text(payload)
        except Exception:
            state.connections.get(public_id, set()).discard(socket)


__all__ = ["router", "broadcast_game", "_play_bot_move", "_bot_should_move"]
