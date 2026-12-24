"""Puzzle, daily puzzle, timed rush and coordinate/vision exercise services."""

from __future__ import annotations

import random
import time
from datetime import date
from typing import Any

from chess_project.data.puzzles import PUZZLES
from chess_project.engine.base import (
    STOCKFISH_ENGINE,
    create_engine,
    engine_label,
    select_engine,
)
from chess_project.engine.board import Board
from chess_project.engine.constants import file_of, rank_of, square_name
from chess_project.engine.move import move_from, move_to
from chess_project.services.database import Database
from chess_project.i18n import t


class PuzzleError(ValueError):
    """Domain error for puzzle operations."""


class PuzzleService:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.seed_puzzles()

    def verify_puzzle(
        self,
        fen: str,
        *,
        engine_preference: str = STOCKFISH_ENGINE,
        depth: int = 4,
        movetime_ms: int = 300,
        config_path: str | None = None,
    ) -> dict[str, Any]:
        """Verify that a position has a legal best move with a clear advantage."""
        board = Board(fen)
        selected, message, _binary = select_engine(engine_preference, config_path=config_path)
        engine = create_engine(selected, config_path=config_path)
        try:
            analysis = engine.analyse(board, depth=depth, movetime_ms=movetime_ms, multipv=2)
        finally:
            engine.close()
        legal = board.legal_moves()
        by_uci = {board.uci_for_move(move): move for move in legal}
        best_uci = (
            analysis.best_move
            if analysis.best_move in by_uci
            else (board.uci_for_move(legal[0]) if legal else None)
        )
        best_move = by_uci.get(best_uci or "")
        score = analysis.score_cp
        mate = analysis.mate_in
        if best_move is None:
            return {
                "verified": False,
                "engine": analysis.engine,
                "message": t("puzzle.no_legal_move"),
                "solution_uci": None,
            }
        clear = (mate is not None and mate > 0) or (score is not None and score >= 120)
        # Also accept a tactical move with a large gap to the second line.
        if not clear and len(analysis.lines) > 1:
            second = analysis.lines[1]
            if score is not None and second.score_cp is not None and score - second.score_cp >= 200:
                clear = True
        san = board.move_to_san(best_move)
        return {
            "verified": clear,
            "engine": analysis.engine,
            "engine_message": message,
            "solution_uci": best_uci,
            "solution_san": san,
            "score_cp": score,
            "mate_in": mate,
            "score_text": analysis.score_text,
            "message": (
                t("puzzle.verified_message", engine=engine_label(analysis.engine), san=san)
                if clear
                else t("puzzle.no_clear_solution")
            ),
        }

    def seed_puzzles(
        self,
        engine_preference: str = STOCKFISH_ENGINE,
        config_path: str | None = None,
    ) -> str | None:
        """Insert original puzzles and verify each with the selected engine."""
        fallback_message: str | None = None
        for puzzle in PUZZLES:
            existing = self.db.fetch_one("SELECT id FROM puzzles WHERE id = ?", (puzzle["id"],))
            if existing is not None:
                continue
            result = self.verify_puzzle(
                puzzle["fen"],
                engine_preference=engine_preference,
                depth=3,
                movetime_ms=200,
                config_path=config_path,
            )
            if result.get("engine_message") and fallback_message is None:
                fallback_message = str(result["engine_message"])
            if not result["verified"] or not result["solution_uci"]:
                continue
            board = Board(puzzle["fen"])
            side = "white" if board.turn == 0 else "black"
            self.db.execute(
                """
                INSERT INTO puzzles (id, fen, solution_uci, side_to_move, difficulty, theme, title, description, rating, verified)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    puzzle["id"],
                    puzzle["fen"],
                    result["solution_uci"],
                    side,
                    puzzle["difficulty"],
                    puzzle["theme"],
                    puzzle["title"],
                    puzzle["description"],
                    puzzle["rating"],
                ),
            )
        return fallback_message

    def list_puzzles(
        self,
        difficulty: int | None = None,
        theme: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM puzzles WHERE verified = 1"
        params: list[object] = []
        if difficulty is not None:
            query += " AND difficulty = ?"
            params.append(difficulty)
        if theme:
            query += " AND theme = ?"
            params.append(theme)
        query += " ORDER BY difficulty, rating LIMIT ?"
        params.append(limit)
        rows = self.db.fetch_all(query, tuple(params))
        return [self._public_puzzle(row, include_solution=False) for row in rows]

    def themes(self) -> list[str]:
        rows = self.db.fetch_all("SELECT DISTINCT theme FROM puzzles WHERE verified = 1 ORDER BY theme")
        return [row["theme"] for row in rows]

    def get_puzzle(self, puzzle_id: str, include_solution: bool = False) -> dict[str, Any]:
        row = self.db.fetch_one("SELECT * FROM puzzles WHERE id = ?", (puzzle_id,))
        if row is None:
            raise PuzzleError("Không tìm thấy câu đố.")
        return self._public_puzzle(row, include_solution=include_solution)

    def daily_puzzle(self) -> dict[str, Any]:
        rows = self.db.fetch_all("SELECT * FROM puzzles WHERE verified = 1 ORDER BY id")
        if not rows:
            raise PuzzleError("Chưa có câu đố nào.")
        index = date.today().toordinal() % len(rows)
        return self._public_puzzle(rows[index], include_solution=False)

    def submit_attempt(
        self,
        puzzle_id: str,
        move_uci: str,
        user_id: int | None = None,
        elapsed_ms: int = 0,
    ) -> dict[str, Any]:
        row = self.db.fetch_one("SELECT * FROM puzzles WHERE id = ?", (puzzle_id,))
        if row is None:
            raise PuzzleError("Không tìm thấy câu đố.")
        board = Board(row["fen"])
        try:
            move = board.parse_uci(move_uci)
        except ValueError as exc:
            raise PuzzleError("Nước đi không hợp lệ.") from exc
        correct_uci = row["solution_uci"]
        correct_move = board.parse_uci(correct_uci)
        solved = move == correct_move
        if user_id is not None:
            self.db.execute(
                "INSERT INTO puzzle_attempts (user_id, puzzle_id, solved, time_ms) VALUES (?, ?, ?, ?)",
                (user_id, puzzle_id, 1 if solved else 0, elapsed_ms),
            )
        board.make_move(correct_move)
        temp = Board(row["fen"])
        correct_san = temp.move_to_san(correct_move)
        return {
            "solved": solved,
            "correct_uci": correct_uci,
            "correct_san": correct_san,
            "fen_after": board.fen(),
            "message": "Chính xác!" if solved else "Chưa đúng, hãy thử lại hoặc xem lời giải.",
        }

    def reveal(self, puzzle_id: str) -> dict[str, Any]:
        row = self.db.fetch_one("SELECT * FROM puzzles WHERE id = ?", (puzzle_id,))
        if row is None:
            raise PuzzleError("Không tìm thấy câu đố.")
        board = Board(row["fen"])
        move = board.parse_uci(row["solution_uci"])
        san = board.move_to_san(move)
        board.make_move(move)
        return {
            "solution_uci": row["solution_uci"],
            "solution_san": san,
            "fen_after": board.fen(),
        }

    def rush_session(
        self,
        user_id: int | None,
        difficulty: int | None,
        seconds: int = 120,
        count: int = 10,
    ) -> dict[str, Any]:
        puzzles = self.list_puzzles(difficulty=difficulty, limit=count)
        if not puzzles:
            raise PuzzleError("Không có câu đố phù hợp.")
        random.shuffle(puzzles)
        return {
            "mode": "rush",
            "seconds": seconds,
            "started_at": time.time(),
            "puzzles": [self.get_puzzle(item["id"], include_solution=False) for item in puzzles],
            "user_id": user_id,
        }

    def user_stats(self, user_id: int) -> dict[str, Any]:
        rows = self.db.fetch_all(
            "SELECT solved, COUNT(*) AS total, AVG(time_ms) AS avg_time FROM puzzle_attempts WHERE user_id = ? GROUP BY solved",
            (user_id,),
        )
        solved = 0
        failed = 0
        avg_time = 0.0
        for row in rows:
            if row["solved"]:
                solved = int(row["total"])
                avg_time = float(row["avg_time"] or 0)
            else:
                failed = int(row["total"])
        total = solved + failed
        return {
            "solved": solved,
            "failed": failed,
            "total": total,
            "success_rate": round((solved / total * 100) if total else 0.0, 1),
            "avg_time_ms": round(avg_time),
        }

    @staticmethod
    def _public_puzzle(row: Any, include_solution: bool) -> dict[str, Any]:
        data = {
            "id": row["id"],
            "fen": row["fen"],
            "side_to_move": row["side_to_move"],
            "difficulty": row["difficulty"],
            "theme": row["theme"],
            "title": row["title"],
            "description": row["description"],
            "rating": row["rating"],
            "verified": bool(row["verified"]),
        }
        if include_solution:
            data["solution_uci"] = row["solution_uci"]
        return data


class VisionService:
    """Coordinate and board-vision exercises generated deterministically per request."""

    def __init__(self, seed: int | None = None) -> None:
        self.random = random.Random(seed)

    def coordinate_question(self) -> dict[str, Any]:
        square = self.random.randrange(64)
        correct = square_name(square)
        options = {correct}
        while len(options) < 4:
            options.add(square_name(self.random.randrange(64)))
        option_list = list(options)
        self.random.shuffle(option_list)
        return {
            "kind": "coordinate",
            "prompt": f"Ô {correct} nằm ở cột nào, hàng nào?",
            "square": correct,
            "options": option_list,
            "answer": correct,
            "explanation": f"Cột {correct[0]} (chỉ số {file_of(square)}), hàng {correct[1]} (chỉ số {rank_of(square)}).",
        }

    def color_question(self) -> dict[str, Any]:
        square = self.random.randrange(64)
        name = square_name(square)
        is_light = (file_of(square) + rank_of(square)) % 2 == 1
        answer = "sáng" if is_light else "tối"
        return {
            "kind": "color",
            "prompt": f"Ô {name} có màu gì?",
            "square": name,
            "options": ["sáng", "tối"],
            "answer": answer,
            "explanation": "Tổng chỉ số cột và hàng chẵn là ô tối, lẻ là ô sáng (với a1 là ô tối).",
        }

    def knight_move_question(self) -> dict[str, Any]:
        from chess_project.engine.attacks import KNIGHT_ATTACKS
        square = self.random.randrange(64)
        targets = [sq for sq in range(64) if KNIGHT_ATTACKS[square] & (1 << sq)]
        if not targets:
            square = 27
            targets = [sq for sq in range(64) if KNIGHT_ATTACKS[square] & (1 << sq)]
        correct_square = self.random.choice(targets)
        correct = square_name(correct_square)
        options = {correct}
        while len(options) < min(4, len(targets)):
            options.add(square_name(self.random.choice(targets)))
        option_list = list(options)
        self.random.shuffle(option_list)
        return {
            "kind": "knight",
            "prompt": f"Mã đang ở {square_name(square)}. Ô nào sau đây Mã có thể nhảy tới?",
            "square": square_name(square),
            "options": option_list,
            "answer": correct,
            "explanation": f"Mã đi theo hình chữ L tới {correct}.",
        }

    def check_answer(self, question: dict[str, Any], answer: str) -> bool:
        return str(answer).strip().lower() == str(question.get("answer", "")).strip().lower()


__all__ = ["PuzzleService", "PuzzleError", "VisionService"]
