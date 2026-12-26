"""Analysis, review, board utilities, PGN database and collections routes."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from chess_project.engine.analysis import CLASSIFICATION_VI
from chess_project.engine.base import ORIGINAL_MODEL, STOCKFISH_ENGINE, normalize_engine_name
from chess_project.engine.board import Board
from chess_project.engine.constants import START_FEN, square_name
from chess_project.engine.move import move_from, move_to
from chess_project.services.analysis_service import AnalysisError
from chess_project.web.api.deps import (
    current_user,
    enforce_rate_limit,
    get_state,
    public_error,
    require_user,
)
from chess_project.web.engine_runner import EngineTaskError, EngineTimeout, run_engine_task

router = APIRouter(prefix="/api", tags=["analysis"])


@router.get("/board/moves")
async def legal_moves(fen: str) -> dict[str, Any]:
    try:
        board = Board(fen)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"FEN không hợp lệ: {exc}") from exc
    moves = []
    for move in board.legal_moves():
        uci = board.uci_for_move(move)
        moves.append(
            {
                "uci": uci,
                "from": uci[:2],
                "to": uci[2:4],
                "promotion": uci[4:5] or None,
                "san": board.move_to_san(move),
            }
        )
    return {"fen": board.fen(), "turn": "white" if board.turn == 0 else "black", "legal_moves": moves}


@router.post("/board/move")
async def apply_move(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        board = Board(str(payload.get("fen") or START_FEN))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"FEN không hợp lệ: {exc}") from exc
    uci = str(payload.get("uci") or "")
    try:
        move = board.parse_uci(uci)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Nước đi không hợp lệ.") from exc
    san = board.move_to_san(move)
    canonical = board.uci_for_move(move)
    board.make_move(move)
    return {
        "fen": board.fen(),
        "uci": canonical,
        "san": san,
        "turn": "white" if board.turn == 0 else "black",
        "in_check": board.in_check(),
        "game_over": board.is_game_over(),
        "outcome": board.outcome(),
    }


def _guard_human_game_analysis(state: Any, user: dict[str, Any] | None, *, game_id: Any = None) -> None:
    if (
        user is not None
        and str(user.get("role") or "user") == "admin"
        and state.admin.is_flag_enabled("admin_cheat_mode")
    ):
        return
    if game_id is not None:
        try:
            row = state.db.fetch_one(
                "SELECT mode, is_bot, status FROM games WHERE id = ?",
                (int(game_id),),
            )
            if row is not None and str(row["mode"]) == "online" and int(row["is_bot"] or 0) == 0 and str(row["status"]) == "active":
                raise HTTPException(
                    status_code=403,
                    detail="Game review unlocks only after a live human-vs-human game finishes.",
                )
        except (TypeError, ValueError):
            pass
    if user is not None:
        active = state.online_games.active_game_for_user(int(user["id"]))
        if active is not None:
            raise HTTPException(
                status_code=403,
                detail="Hints and engine analysis are blocked while you are in an active human-vs-human game.",
            )


def _defense_arrows(board: Board) -> list[dict[str, str]]:
    """Return friendly defender -> attacked-piece arrows for the side to move."""
    own = board.turn
    enemy = own ^ 1
    arrows: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for sq in range(64):
        piece = board.squares[sq]
        if piece < 0:
            continue
        # Piece belongs to side to move? (0..5 white, 6..11 black)
        p_color = 0 if piece < 6 else 1
        p_type = piece % 6
        if p_color != own or p_type == 5:  # skip king
            continue
        attackers = board.attackers_to(sq, enemy)
        if not attackers:
            continue
        defenders = board.attackers_to(sq, own)
        if not defenders:
            continue
        target_name = square_name(sq)
        bits = defenders
        while bits:
            least = bits & -bits
            def_sq = least.bit_length() - 1
            bits ^= least
            def_name = square_name(def_sq)
            if def_name == target_name:
                continue
            key = (def_name, target_name)
            if key in seen:
                continue
            seen.add(key)
            arrows.append({"from": def_name, "to": target_name})
            if len(arrows) >= 6:
                return arrows
    return arrows


@router.post("/analysis/position")
async def analyze_position(
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] | None = Depends(current_user),
) -> dict[str, Any]:
    state = get_state(request)
    _guard_human_game_analysis(state, user)
    enforce_rate_limit(state, request, "analysis", 120, 60)
    fen = str(payload.get("fen") or START_FEN)
    try:
        board = Board(fen, chess960=bool(payload.get("chess960", False)))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"FEN không hợp lệ: {exc}") from exc
    requested = normalize_engine_name(str(payload.get("engine") or (user or {}).get("analysis_engine") or STOCKFISH_ENGINE))
    selected, message, fallback = state.selected_engine(requested)
    depth = max(1, min(18, int(payload.get("depth") or 8)))
    movetime_ms = max(100, min(3000, int(payload.get("movetime_ms") or 600)))
    multipv = max(1, min(5, int(payload.get("multipv") or 3)))
    try:
        result = await run_engine_task(
            {
                "mode": "analyse",
                "engine": selected,
                "fen": board.fen(),
                "chess960": board.chess960,
                "depth": depth,
                "movetime_ms": movetime_ms,
                "multipv": multipv,
                "config_path": state.config_path,
            }
        )
    except (EngineTimeout, EngineTaskError) as exc:
        raise HTTPException(status_code=503, detail=public_error(exc)) from exc
    result["engine"] = str(result.get("engine") or selected)
    result["engine_label"] = "Stockfish" if result["engine"] == STOCKFISH_ENGINE else "Mô hình gốc"
    result["fallback_message"] = result.get("fallback_message") or message
    result["engine_fallback"] = fallback
    result["requested_engine"] = requested
    result["fen"] = board.fen()
    result["defenses"] = _defense_arrows(board)
    raw_history = payload.get("moves_uci")
    book_moves: list[str] = []
    if isinstance(raw_history, list):
        from chess_project.engine.openings import OPENINGS

        prefix = tuple(str(m).strip().lower() for m in raw_history if m)
        seen_book: set[str] = set()
        for line in OPENINGS:
            if len(line.moves_uci) > len(prefix) and line.moves_uci[: len(prefix)] == prefix:
                nxt = line.moves_uci[len(prefix)]
                if nxt not in seen_book:
                    seen_book.add(nxt)
                    book_moves.append(nxt)
    result["book_moves"] = book_moves
    result["legal_moves"] = [
        {
            "uci": board.uci_for_move(move),
            "from": square_name(move_from(move)),
            "to": board.uci_for_move(move)[2:4],
            "san": board.move_to_san(move),
        }
        for move in board.legal_moves()
    ]
    return result


@router.post("/analysis/review")
async def review_game(
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] | None = Depends(current_user),
) -> dict[str, Any]:
    state = get_state(request)
    _guard_human_game_analysis(state, user, game_id=payload.get("game_id"))
    enforce_rate_limit(state, request, "review", 25, 60)
    requested = normalize_engine_name(str(payload.get("engine") or (user or {}).get("analysis_engine") or STOCKFISH_ENGINE))
    selected, message, fallback = state.selected_engine(requested)
    start_fen = str(payload.get("start_fen") or START_FEN)
    moves = [str(move) for move in payload.get("moves_uci") or []]
    if not moves:
        raise HTTPException(status_code=400, detail="Chưa có nước đi để phân tích.")
    if len(moves) > 400:
        raise HTTPException(status_code=400, detail="Ván đấu quá dài để phân tích trong một lần.")
    depth = max(1, min(12, int(payload.get("depth") or 5)))
    movetime_ms = max(40, min(1500, int(payload.get("movetime_ms") or 120)))
    try:
        result = await run_engine_task(
            {
                "mode": "review",
                "engine": selected,
                "start_fen": start_fen,
                "moves_uci": moves,
                "depth": depth,
                "movetime_ms": movetime_ms,
                "config_path": state.config_path,
            },
            timeout_seconds=120.0,
        )
    except (EngineTimeout, EngineTaskError) as exc:
        raise HTTPException(status_code=503, detail=public_error(exc)) from exc
    result["engine"] = str(result.get("engine") or selected)
    result["engine_label"] = "Stockfish" if result["engine"] == STOCKFISH_ENGINE else "Mô hình gốc"
    result["engine_message"] = result.get("engine_message") or result.get("fallback_message") or message
    result["engine_fallback"] = fallback
    result["requested_engine"] = requested
    result["classification_vi"] = CLASSIFICATION_VI
    game_id = payload.get("game_id")
    if user is not None and game_id:
        try:
            state.analysis.save_review_moves(int(user["id"]), int(game_id), result.get("moves", []))
        except Exception:
            pass
    return result


@router.post("/analysis/hint")
async def analysis_hint(
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] | None = Depends(current_user),
) -> dict[str, Any]:
    state = get_state(request)
    _guard_human_game_analysis(state, user)
    enforce_rate_limit(state, request, "analysis_hint", 60, 60)
    fen = str(payload.get("fen") or START_FEN)
    try:
        board = Board(fen, chess960=bool(payload.get("chess960", False)))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"FEN không hợp lệ: {exc}") from exc
    requested = normalize_engine_name(str(payload.get("engine") or (user or {}).get("analysis_engine") or STOCKFISH_ENGINE))
    selected, message, fallback = state.selected_engine(requested)
    try:
        result = await run_engine_task(
            {
                "mode": "hint",
                "engine": selected,
                "fen": board.fen(),
                "chess960": board.chess960,
                "depth": max(1, min(12, int(payload.get("depth") or 4))),
                "movetime_ms": max(100, min(2000, int(payload.get("movetime_ms") or 450))),
                "multipv": max(1, min(5, int(payload.get("multipv") or 3))),
                "config_path": state.config_path,
            }
        )
    except (EngineTimeout, EngineTaskError) as exc:
        raise HTTPException(status_code=503, detail=public_error(exc)) from exc
    result["engine"] = str(result.get("engine") or selected)
    result["engine_label"] = "Stockfish" if result["engine"] == STOCKFISH_ENGINE else "Mô hình gốc"
    result["fallback_message"] = result.get("fallback_message") or message
    result["engine_fallback"] = fallback
    result["requested_engine"] = requested
    return result


@router.post("/analysis/import-pgn")
async def import_pgn(
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        games = state.analysis.import_pgn(str(payload.get("pgn") or ""))
    except AnalysisError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc
    return {"games": games}


@router.post("/analysis/parse-pgn")
async def parse_pgn_only(payload: dict[str, Any]) -> dict[str, Any]:
    from chess_project.engine.pgn import PGNParseError, parse_pgn

    try:
        games = parse_pgn(str(payload.get("pgn") or ""))
    except PGNParseError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc
    return {
        "games": [
            {
                "white": game.white,
                "black": game.black,
                "result": game.result,
                "event": game.event,
                "date": game.date,
                "eco": game.eco,
                "opening": game.opening,
                "moves_san": game.moves_san,
                "moves_uci": game.moves_uci,
                "start_fen": game.start_fen,
            }
            for game in games
        ]
    }


@router.get("/analysis/database")
async def search_database(
    request: Request,
    q: str = "",
    result: str | None = None,
    eco: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    state = get_state(request)
    return {"games": state.analysis.search_database(q, result=result, eco=eco, limit=max(1, min(100, limit)))}


@router.get("/analysis/database/{game_id}")
async def database_game(game_id: int, request: Request) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.analysis.get_database_game(game_id)
    except AnalysisError as exc:
        raise HTTPException(status_code=404, detail=public_error(exc)) from exc


@router.get("/analysis/explorer")
async def explorer(request: Request, moves: str = "") -> dict[str, Any]:
    state = get_state(request)
    return state.analysis.opening_explorer([item for item in moves.split(",") if item])


@router.get("/analysis/history")
async def analysis_history(
    request: Request,
    limit: int = 30,
    user: dict[str, Any] | None = Depends(current_user),
) -> dict[str, Any]:
    """Return the signed-in user's completed games ready for board loading and fast review."""
    if user is None:
        return {"games": [], "authenticated": False}
    state = get_state(request)
    capped = max(1, min(100, int(limit)))
    rows = state.db.fetch_all(
        "SELECT gh.game_id, gh.color, gh.result, gh.opponent, gh.opponent_elo, gh.accuracy, gh.played_at, "
        "g.white_name, g.black_name, g.time_control, g.mode, g.variant, g.start_fen, g.moves_uci, g.pgn, "
        "g.result AS game_result, g.result_reason, g.engine_used "
        "FROM game_history gh "
        "JOIN games g ON g.id = gh.game_id "
        "WHERE gh.user_id = ? "
        "ORDER BY gh.played_at DESC, gh.game_id DESC "
        "LIMIT ?",
        (int(user["id"]), capped),
    )
    games: list[dict[str, Any]] = []
    for row in rows:
        try:
            moves_uci = json.loads(row["moves_uci"] or "[]")
            if not isinstance(moves_uci, list):
                moves_uci = []
        except (TypeError, json.JSONDecodeError):
            moves_uci = []
        games.append(
            {
                "game_id": int(row["game_id"]),
                "color": str(row["color"] or "white"),
                "result": str(row["result"] or "draw"),
                "game_result": str(row["game_result"] or "*"),
                "result_reason": str(row["result_reason"] or ""),
                "opponent": str(row["opponent"] or "Opponent"),
                "opponent_elo": int(row["opponent_elo"] or 1200),
                "white_name": str(row["white_name"] or "White"),
                "black_name": str(row["black_name"] or "Black"),
                "time_control": str(row["time_control"] or "rapid"),
                "mode": str(row["mode"] or "bot"),
                "variant": str(row["variant"] or "standard"),
                "start_fen": str(row["start_fen"] or START_FEN),
                "moves_uci": [str(m) for m in moves_uci],
                "move_count": len(moves_uci),
                "pgn": str(row["pgn"] or ""),
                "accuracy": float(row["accuracy"] or 0.0),
                "played_at": str(row["played_at"] or ""),
                "engine_used": str(row["engine_used"] or ORIGINAL_MODEL),
            }
        )
    return {"games": games, "authenticated": True}


@router.get("/analysis/trends")
async def trends(request: Request, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    state = get_state(request)
    return state.analysis.trends(int(user["id"]))


@router.get("/collections")
async def collections(request: Request, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    state = get_state(request)
    return {"collections": state.analysis.list_collections(int(user["id"]))}


@router.post("/collections")
async def create_collection(
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.analysis.create_collection(int(user["id"]), str(payload.get("name") or ""), payload.get("game_ids"))
    except AnalysisError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc


@router.post("/collections/{collection_id}/games")
async def add_to_collection(
    collection_id: int,
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.analysis.add_to_collection(int(user["id"]), collection_id, int(payload.get("game_id") or 0))
    except AnalysisError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc


__all__ = ["router"]
