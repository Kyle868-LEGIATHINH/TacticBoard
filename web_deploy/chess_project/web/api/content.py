"""Puzzles, learning, watch and community routes backed by existing services."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from chess_project.engine.base import ORIGINAL_MODEL, STOCKFISH_ENGINE, normalize_engine_name
from chess_project.services.puzzles import PuzzleError
from chess_project.web.api.deps import (
    current_user,
    enforce_rate_limit,
    get_state,
    public_error,
    require_user,
)
from chess_project.web.engine_runner import EngineTaskError, EngineTimeout, run_engine_task

router = APIRouter(prefix="/api", tags=["content"])


# ----------------------------------------------------------------------
# Puzzles and vision
# ----------------------------------------------------------------------
@router.get("/puzzles")
async def puzzles(
    request: Request,
    difficulty: int | None = None,
    theme: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    state = get_state(request)
    return {
        "puzzles": state.puzzles.list_puzzles(difficulty, theme, max(1, min(100, limit))),
        "themes": state.puzzles.themes(),
    }


@router.get("/puzzles/daily")
async def daily_puzzle(request: Request) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.puzzles.daily_puzzle()
    except PuzzleError as exc:
        raise HTTPException(status_code=404, detail=public_error(exc)) from exc


@router.get("/puzzles/rush")
async def rush(
    request: Request,
    difficulty: int | None = None,
    seconds: int = 120,
    count: int = 10,
    user: dict[str, Any] | None = Depends(current_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.puzzles.rush_session(
            int(user["id"]) if user else None,
            difficulty,
            max(30, min(600, seconds)),
            max(1, min(30, count)),
        )
    except PuzzleError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc


@router.get("/puzzles/stats")
async def puzzle_stats(request: Request, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    state = get_state(request)
    return state.puzzles.user_stats(int(user["id"]))


@router.get("/puzzles/{puzzle_id}")
async def puzzle(puzzle_id: str, request: Request, reveal: bool = False) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.puzzles.get_puzzle(puzzle_id, include_solution=reveal)
    except PuzzleError as exc:
        raise HTTPException(status_code=404, detail=public_error(exc)) from exc


@router.post("/puzzles/{puzzle_id}/attempt")
async def puzzle_attempt(
    puzzle_id: str,
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] | None = Depends(current_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.puzzles.submit_attempt(
            puzzle_id,
            str(payload.get("uci") or ""),
            user_id=int(user["id"]) if user else None,
            elapsed_ms=int(payload.get("elapsed_ms") or 0),
        )
    except PuzzleError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc


@router.post("/puzzles/{puzzle_id}/reveal")
async def puzzle_reveal(puzzle_id: str, request: Request) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.puzzles.reveal(puzzle_id)
    except PuzzleError as exc:
        raise HTTPException(status_code=404, detail=public_error(exc)) from exc


@router.post("/puzzles/verify")
async def puzzle_verify(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    state = get_state(request)
    enforce_rate_limit(state, request, "verify", 30, 60)
    requested = normalize_engine_name(str(payload.get("engine") or STOCKFISH_ENGINE))
    selected, message, fallback = state.selected_engine(requested)
    try:
        result = await run_engine_task(
            {
                "mode": "verify",
                "engine": selected,
                "fen": str(payload.get("fen") or ""),
                "depth": max(1, min(10, int(payload.get("depth") or 4))),
                "movetime_ms": max(50, min(3000, int(payload.get("movetime_ms") or 300))),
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


@router.get("/vision/{kind}")
async def vision(kind: str, request: Request) -> dict[str, Any]:
    state = get_state(request)
    if kind == "coordinate":
        return state.vision.coordinate_question()
    if kind == "color":
        return state.vision.color_question()
    if kind == "knight":
        return state.vision.knight_move_question()
    raise HTTPException(status_code=404, detail="Loại bài tập quan sát không hợp lệ.")


@router.post("/vision/check")
async def vision_check(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    state = get_state(request)
    question = payload.get("question") or {}
    answer = str(payload.get("answer") or "")
    return {
        "correct": state.vision.check_answer(question, answer),
        "answer": question.get("answer"),
        "explanation": question.get("explanation", ""),
    }


# ----------------------------------------------------------------------
# Learn
# ----------------------------------------------------------------------
@router.get("/learn/lessons")
async def lessons(request: Request, category: str | None = None) -> dict[str, Any]:
    state = get_state(request)
    return {"lessons": state.learning.list_lessons(category)}


@router.get("/learn/lessons/{lesson_id}")
async def lesson(lesson_id: str, request: Request) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.learning.get_lesson(lesson_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=public_error(exc)) from exc


@router.post("/learn/lessons/{lesson_id}/complete")
async def complete_lesson(
    lesson_id: str,
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.learning.complete_lesson(int(user["id"]), lesson_id, int(payload.get("score") or 100))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=public_error(exc)) from exc


@router.get("/learn/progress")
async def learn_progress(request: Request, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    state = get_state(request)
    return state.learning.progress(int(user["id"]))


@router.get("/learn/study-plan")
async def study_plan(request: Request, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    state = get_state(request)
    return state.learning.study_plan(int(user["id"]))


@router.get("/learn/glossary")
async def glossary(request: Request, q: str = "") -> dict[str, Any]:
    state = get_state(request)
    return {"terms": state.learning.glossary(q)}


@router.get("/learn/endgames")
async def endgames(request: Request) -> dict[str, Any]:
    state = get_state(request)
    return {"drills": state.learning.endgame_drills()}


@router.get("/learn/endgames/{drill_id}")
async def endgame(drill_id: str, request: Request) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.learning.endgame_drill(drill_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=public_error(exc)) from exc


# ----------------------------------------------------------------------
# Watch
# ----------------------------------------------------------------------
@router.get("/watch/live")
async def live_games(request: Request) -> dict[str, Any]:
    state = get_state(request)
    return {"games": state.spectate.list_live_games()}


@router.post("/watch/live")
async def start_live(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    state = get_state(request)
    return state.spectate.start_live_bot_game(
        white_bot=max(1, min(8, int(payload.get("white_bot") or 2))),
        black_bot=max(1, min(8, int(payload.get("black_bot") or 4))),
        moves_per_tick=max(0, min(8, int(payload.get("moves_per_tick") or 1))),
    )


@router.get("/watch/live/{game_id}")
async def get_live(game_id: int, request: Request) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.spectate.get_live_game(game_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=public_error(exc)) from exc


@router.post("/watch/live/{game_id}/advance")
async def advance_live(game_id: int, payload: dict[str, Any], request: Request) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.spectate.advance_live_game(game_id, max(1, min(8, int(payload.get("plies") or 1))))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=public_error(exc)) from exc


@router.get("/watch/tournaments")
async def tournaments(request: Request) -> dict[str, Any]:
    state = get_state(request)
    return {"tournaments": state.spectate.list_tournaments()}


@router.post("/watch/tournaments/{tournament_id}/join")
async def join_tournament(
    tournament_id: int,
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.spectate.join_tournament(tournament_id, int(user["id"]))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=public_error(exc)) from exc


@router.get("/watch/tournaments/{tournament_id}/standings")
async def standings(tournament_id: int, request: Request) -> dict[str, Any]:
    state = get_state(request)
    return {"standings": state.spectate.tournament_standings(tournament_id)}


@router.post("/watch/tournaments/run")
async def run_tournament(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    state = get_state(request)
    return state.spectate.run_bot_tournament(
        rounds=max(1, min(3, int(payload.get("rounds") or 1))),
        seed=payload.get("seed"),
    )


@router.get("/watch/vote-chess")
async def vote_games(request: Request) -> dict[str, Any]:
    state = get_state(request)
    return {"games": state.spectate.list_vote_games()}


@router.post("/watch/vote-chess")
async def create_vote(
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] | None = Depends(current_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.spectate.create_vote_game(
            str(payload.get("title") or "Ván cờ cộng đồng"),
            int(user["id"]) if user else None,
            str(payload.get("fen") or "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc


@router.post("/watch/vote-chess/{game_id}/vote")
async def cast_vote(
    game_id: int,
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.spectate.cast_vote(game_id, int(user["id"]), str(payload.get("uci") or ""))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc


@router.post("/watch/vote-chess/{game_id}/resolve")
async def resolve_vote(game_id: int, request: Request) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.spectate.resolve_vote(game_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc


# ----------------------------------------------------------------------
# Community and profile
# ----------------------------------------------------------------------
@router.get("/community/overview")
async def community_overview(request: Request, user: dict[str, Any] | None = Depends(current_user)) -> dict[str, Any]:
    state = get_state(request)
    return state.community.community_overview(int(user["id"]) if user else None)


@router.get("/community/users")
async def community_users(request: Request, q: str = "") -> dict[str, Any]:
    state = get_state(request)
    return {"users": state.accounts.search_users(q, limit=20)}


@router.post("/community/friends/{friend_id}")
async def add_friend(
    friend_id: int,
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.community.send_friend_request(int(user["id"]), friend_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc


@router.post("/community/friends/{requester_id}/respond")
async def respond_friend(
    requester_id: int,
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.community.respond_friend_request(
            int(user["id"]),
            requester_id,
            bool(payload.get("accept")),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc


@router.delete("/community/friends/{friend_id}")
async def remove_friend(
    friend_id: int,
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    state.community.remove_friend(int(user["id"]), friend_id)
    return {"ok": True}


@router.get("/community/clubs")
async def clubs(request: Request) -> dict[str, Any]:
    state = get_state(request)
    return {"clubs": state.community.list_clubs()}


@router.post("/community/clubs")
async def create_club(
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.community.create_club(
            int(user["id"]),
            str(payload.get("name") or ""),
            str(payload.get("description") or ""),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc


@router.post("/community/clubs/{club_id}/join")
async def join_club(
    club_id: int,
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.community.join_club(club_id, int(user["id"]))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=public_error(exc)) from exc


@router.post("/community/clubs/{club_id}/leave")
async def leave_club(
    club_id: int,
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.community.leave_club(club_id, int(user["id"]))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc


@router.get("/community/classes")
async def classes(request: Request, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    state = get_state(request)
    return {"classes": state.community.list_classes(int(user["id"]))}


@router.post("/community/classes")
async def create_class(
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.community.create_class(
            int(user["id"]),
            str(payload.get("name") or ""),
            str(payload.get("description") or ""),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc


@router.post("/community/classes/join")
async def join_class(
    payload: dict[str, Any],
    request: Request,
    user: dict[str, Any] = Depends(require_user),
) -> dict[str, Any]:
    state = get_state(request)
    try:
        return state.community.join_class(int(user["id"]), str(payload.get("join_code") or ""))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=public_error(exc)) from exc


@router.get("/profile")
async def profile(request: Request, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    state = get_state(request)
    from chess_project.services.community import AchievementService

    games = state.db.fetch_all(
        "SELECT gh.*, g.pgn, g.engine_used, g.time_control, g.mode, g.moves_uci, g.start_fen "
        "FROM game_history gh LEFT JOIN games g ON g.id = gh.game_id "
        "WHERE gh.user_id = ? ORDER BY gh.played_at DESC LIMIT 20",
        (int(user["id"]),),
    )
    return {
        "user": user,
        "achievements": AchievementService(state.db).for_user(int(user["id"])),
        "games": [dict(row) for row in games],
        "trends": state.analysis.trends(int(user["id"])),
    }


@router.get("/profile/{username}")
async def public_profile(username: str, request: Request) -> dict[str, Any]:
    state = get_state(request)
    from chess_project.services.community import AchievementService

    target = state.accounts.get_by_username(username)
    if target is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy người dùng.")
    public = {key: value for key, value in target.items() if key != "email"}
    return {"user": public, "achievements": AchievementService(state.db).for_user(int(target["id"]))}


__all__ = ["router"]
