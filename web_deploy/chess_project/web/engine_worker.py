"""Isolated engine worker for the web interface.

The FastAPI server spawns one child process per engine task (bot move, hint,
analysis, game review, puzzle verification). Keeping each task in its own
process means a slow or crashed engine can never block the event loop, and two
users never share one Stockfish process.

The worker speaks newline-delimited JSON on stdout so the parent can stream
analysis progress (depth, score, PV) to the browser over WebSocket.
"""

from __future__ import annotations

import json
import sys
from typing import Any

from chess_project.engine.analysis import analyze_game, hint_from_engine
from chess_project.engine.base import (
    ORIGINAL_MODEL,
    STOCKFISH_ENGINE,
    create_engine,
    engine_label,
    select_engine,
)
from chess_project.engine.board import Board
from chess_project.engine.constants import START_FEN
from chess_project.engine.move import move_from, move_to
from chess_project.engine.constants import square_name


def emit(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _features_for_uci(board: Board, uci: str) -> dict[str, bool]:
    """Describe tactical features of a legal move without changing the board."""
    try:
        move = board.parse_uci(uci)
    except ValueError:
        return {"capture": False, "check": False, "defense": False, "threat": False, "promotion": False}
    from chess_project.engine.analysis import _move_features

    return {key: bool(value) for key, value in _move_features(board, move).items()}


def _board(task: dict[str, Any]) -> Board:
    fen = str(task.get("fen") or START_FEN)
    try:
        return Board(fen, chess960=bool(task.get("chess960", False)))
    except ValueError:
        return Board(START_FEN)


def _resolve(task: dict[str, Any]) -> tuple[str, str | None, str | None]:
    config_path = task.get("config_path")
    requested = str(task.get("engine") or STOCKFISH_ENGINE)
    return select_engine(requested, config_path=config_path)


def _engine_payload(engine_name: str, fallback_message: str | None) -> dict[str, Any]:
    return {
        "engine": engine_name,
        "engine_label": engine_label(engine_name),
        "fallback_message": fallback_message,
    }


def run_task(task: dict[str, Any]) -> dict[str, Any]:
    mode = str(task.get("mode") or "analyse")
    config_path = task.get("config_path")
    selected, fallback_message, _binary = _resolve(task)

    if mode == "review":
        start_fen = str(task.get("start_fen") or START_FEN)
        moves = [str(move) for move in task.get("moves_uci") or []]
        depth = max(1, min(16, int(task.get("depth") or 6)))
        movetime_raw = task.get("movetime_ms")
        movetime_ms = int(movetime_raw) if movetime_raw is not None else None
        emit({"type": "progress", "stage": "review", "message": "Đang phân tích từng nước đi…"})
        game = analyze_game(
            start_fen,
            moves,
            depth=depth,
            movetime_ms=movetime_ms,
            engine_preference=selected,
            config_path=config_path,
        )
        return {
            "ok": True,
            **_engine_payload(game.engine, fallback_message or game.engine_message),
            "white_accuracy": game.white_accuracy,
            "black_accuracy": game.black_accuracy,
            "opening_name": game.opening_name,
            "summary": game.summary,
            "eval_graph": game.eval_graph,
            "moves": [
                {
                    "ply": report.ply,
                    "move_number": report.move_number,
                    "color": report.color,
                    "uci": report.uci,
                    "san": report.san,
                    "classification": report.classification,
                    "classification_vi": report.classification_vi,
                    "loss_cp": report.loss_cp,
                    "eval_before": report.eval_before,
                    "eval_after": report.eval_after,
                    "best_uci": report.best_uci,
                    "best_san": report.best_san,
                    "best_eval": report.best_eval,
                    "accuracy": report.accuracy,
                    "explanation": report.explanation,
                    "pv": report.pv,
                    "top_moves": report.top_moves,
                    "engine": report.engine,
                }
                for report in game.moves
            ],
        }

    if mode == "hint":
        board = _board(task)
        multipv = max(1, min(5, int(task.get("multipv") or 3)))
        depth = max(1, min(18, int(task.get("depth") or 3)))
        movetime_raw = task.get("movetime_ms")
        movetime_ms = int(movetime_raw) if movetime_raw is not None else 350
        hint = hint_from_engine(
            board,
            preference=selected,
            depth=depth,
            movetime_ms=movetime_ms,
            multi_pv=multipv,
            config_path=config_path,
        )
        hint["engine"] = str(hint.get("engine") or selected)
        hint["engine_label"] = engine_label(hint["engine"])
        hint["fallback_message"] = fallback_message
        for item in hint.get("top_moves", []):
            features = _features_for_uci(board, str(item.get("uci") or ""))
            item["capture"] = features.get("capture", False)
            item["check"] = features.get("check", False)
            item["defense"] = features.get("defense", False)
            item["threat"] = features.get("threat", False)
            item["promotion"] = features.get("promotion", False)
        return {"ok": True, **hint}

    if mode == "verify":
        from chess_project.services.puzzles import PuzzleService

        board = _board(task)
        service = PuzzleService.__new__(PuzzleService)
        result = service.verify_puzzle(
            board.fen(),
            engine_preference=selected,
            depth=max(1, min(10, int(task.get("depth") or 4))),
            movetime_ms=max(50, min(3000, int(task.get("movetime_ms") or 300))),
            config_path=config_path,
        )
        result["fallback_message"] = fallback_message
        return {"ok": True, **result}

    engine = create_engine(selected, config_path=config_path)
    try:
        engine.start()
        if task.get("level") is not None:
            engine.set_strength(int(task["level"]), elo=task.get("elo"))

        if mode == "best_move":
            board = _board(task)
            depth_raw = task.get("depth")
            depth = int(depth_raw) if depth_raw is not None else None
            movetime_raw = task.get("movetime_ms")
            movetime_ms = int(movetime_raw) if movetime_raw is not None else None
            move_uci = engine.best_move(board, depth=depth, movetime_ms=movetime_ms)
            return {
                "ok": True,
                **_engine_payload(engine.name, fallback_message),
                "best_move": move_uci,
                "fen": board.fen(),
            }

        board = _board(task)
        multipv = max(1, min(5, int(task.get("multipv") or 3)))
        depth_raw = task.get("depth")
        depth = max(1, min(20, int(depth_raw))) if depth_raw is not None else 10
        movetime_raw = task.get("movetime_ms")
        movetime_ms = int(movetime_raw) if movetime_raw is not None else 500
        emit(
            {
                "type": "progress",
                "stage": "start",
                **_engine_payload(selected, fallback_message),
                "depth": 0,
                "multipv": multipv,
            }
        )
        # NativeEngine performs a single iterative-deepening search, so emit
        # per-depth updates around one final analysis for consistent UI data.
        analysis = engine.analyse(
            board,
            depth=depth,
            movetime_ms=movetime_ms,
            multipv=multipv,
            nodes=task.get("nodes"),
        )
        payload = analysis.to_dict()
        payload["fallback_message"] = fallback_message
        payload["fen"] = board.fen()
        lines = []
        for index, line in enumerate(payload.get("lines", [])):
            pv = list(line.get("pv") or [])
            first = pv[0] if pv else ""
            san = ""
            if first:
                try:
                    san = board.move_to_san(board.parse_uci(first))
                except ValueError:
                    san = first
            lines.append(
                {
                    **line,
                    "uci": first,
                    "san": san,
                    "multipv": line.get("multipv") or index + 1,
                }
            )
        payload["lines"] = lines
        payload["legal_moves"] = [
            {
                "uci": board.uci_for_move(move),
                "from": square_name(move_from(move)),
                "to": square_name(move_to(move)),
                "san": board.move_to_san(move),
            }
            for move in board.legal_moves()
        ]
        emit(
            {
                "type": "progress",
                "stage": "final",
                **_engine_payload(analysis.engine, fallback_message),
                "depth": analysis.depth,
                "score_cp": analysis.score_cp,
                "mate_in": analysis.mate_in,
                "score_text": analysis.score_text,
                "lines": lines,
                "nodes": analysis.nodes,
                "time_ms": analysis.time_ms,
            }
        )
        return {"ok": True, **payload}
    finally:
        engine.close()


def main() -> None:
    raw = sys.stdin.read()
    try:
        task = json.loads(raw) if raw.strip() else {}
        if not isinstance(task, dict):
            raise ValueError("Tác vụ engine không hợp lệ.")
        result = run_task(task)
    except Exception as exc:  # Always return structured JSON, never a traceback.
        result = {"ok": False, "error": str(exc) or "Engine gặp lỗi."}
    emit(result)


if __name__ == "__main__":
    main()
