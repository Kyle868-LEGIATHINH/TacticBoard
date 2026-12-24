"""Game review, free analysis, trend tracking and PGN import/export."""

from __future__ import annotations

import json
from typing import Any

from chess_project.engine.analysis import analyze_game, analyze_with_engine, hint_from_engine
from chess_project.engine.base import (
    ORIGINAL_MODEL,
    STOCKFISH_ENGINE,
    create_engine,
    engine_label,
    select_engine,
)
from chess_project.engine.board import Board
from chess_project.engine.constants import START_FEN
from chess_project.engine.pgn import PGNGame, PGNParseError, export_pgn, parse_pgn
from chess_project.services.database import Database


class AnalysisError(ValueError):
    """Domain error for analysis operations."""


class AnalysisService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def review_game(
        self,
        start_fen: str,
        moves_uci: list[str],
        *,
        engine_preference: str = STOCKFISH_ENGINE,
        depth: int = 8,
        movetime_ms: int | None = 250,
        config_path: str | None = None,
    ) -> dict[str, Any]:
        analysis = analyze_game(
            start_fen,
            moves_uci,
            depth=depth,
            movetime_ms=movetime_ms,
            engine_preference=engine_preference,
            config_path=config_path,
        )
        return {
            "engine": analysis.engine,
            "engine_label": engine_label(analysis.engine),
            "engine_message": analysis.engine_message,
            "white_accuracy": analysis.white_accuracy,
            "black_accuracy": analysis.black_accuracy,
            "opening_name": analysis.opening_name,
            "summary": analysis.summary,
            "eval_graph": analysis.eval_graph,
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
                for report in analysis.moves
            ],
        }

    def review_saved_game(
        self,
        game_id: int,
        *,
        engine_preference: str = STOCKFISH_ENGINE,
        depth: int = 8,
        movetime_ms: int | None = 250,
        config_path: str | None = None,
    ) -> dict[str, Any]:
        row = self.db.fetch_one("SELECT * FROM games WHERE id = ?", (game_id,))
        if row is None:
            raise AnalysisError("Không tìm thấy ván đấu.")
        try:
            moves = json.loads(row["moves_uci"] or "[]")
        except json.JSONDecodeError as exc:
            raise AnalysisError("Dữ liệu nước đi bị hỏng.") from exc
        result = self.review_game(
            row["start_fen"],
            moves,
            engine_preference=engine_preference,
            depth=depth,
            movetime_ms=movetime_ms,
            config_path=config_path,
        )
        result["game_id"] = game_id
        return result

    def analyze_position(
        self,
        fen: str,
        *,
        engine_preference: str = STOCKFISH_ENGINE,
        depth: int = 12,
        movetime_ms: int | None = 400,
        multipv: int = 3,
        config_path: str | None = None,
    ) -> dict[str, Any]:
        try:
            board = Board(fen)
        except ValueError as exc:
            raise AnalysisError(f"FEN không hợp lệ: {exc}") from exc
        result, analysis = analyze_with_engine(
            board,
            preference=engine_preference,
            depth=depth,
            movetime_ms=movetime_ms,
            multi_pv=multipv,
            config_path=config_path,
        )
        lines = []
        for index, (move, score, pv) in enumerate(result.multipv[:multipv]):
            lines.append(
                {
                    "multipv": index + 1,
                    "uci": board.uci_for_move(move),
                    "san": board.move_to_san(move),
                    "score": score,
                    "score_text": analysis.lines[index].score_text if index < len(analysis.lines) else f"{score / 100:+.2f}",
                    "pv": [board.uci_for_move(m) for m in pv[:8] if m in board.legal_moves()],
                }
            )
        return {
            "fen": board.fen(),
            "engine": analysis.engine,
            "engine_label": engine_label(analysis.engine),
            "engine_message": analysis.error,
            "score_cp": analysis.score_cp,
            "mate_in": analysis.mate_in,
            "score_text": analysis.score_text,
            "depth": analysis.depth,
            "nodes": analysis.nodes,
            "time_ms": analysis.time_ms,
            "best_move": result.best_move is not None and board.uci_for_move(result.best_move) or None,
            "lines": lines,
        }

    def evaluate_position(
        self,
        fen: str,
        *,
        engine_preference: str = STOCKFISH_ENGINE,
        depth: int = 8,
        movetime_ms: int | None = 200,
    ) -> dict[str, Any]:
        return self.analyze_position(
            fen,
            engine_preference=engine_preference,
            depth=depth,
            movetime_ms=movetime_ms,
            multipv=1,
        )

    def hint(
        self,
        fen: str,
        *,
        engine_preference: str = STOCKFISH_ENGINE,
        depth: int = 12,
        movetime_ms: int | None = 350,
        multipv: int = 3,
    ) -> dict[str, Any]:
        try:
            board = Board(fen)
        except ValueError as exc:
            raise AnalysisError(f"FEN không hợp lệ: {exc}") from exc
        return hint_from_engine(
            board,
            preference=engine_preference,
            depth=depth,
            movetime_ms=movetime_ms,
            multi_pv=multipv,
        )

    def import_pgn(self, text: str) -> list[dict[str, Any]]:
        try:
            games = parse_pgn(text)
        except PGNParseError as exc:
            raise AnalysisError(str(exc)) from exc
        imported: list[dict[str, Any]] = []
        for game in games:
            pgn = export_pgn(game)
            game_id = self.db.execute(
                """
                INSERT INTO pgn_database (event, site, date, white, black, result, eco, opening, moves_san, moves_uci, start_fen, pgn)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    game.event,
                    game.tags.get("Site", "?"),
                    game.date,
                    game.white,
                    game.black,
                    game.result,
                    game.eco,
                    game.opening,
                    json.dumps(game.moves_san),
                    json.dumps(game.moves_uci),
                    game.start_fen,
                    pgn,
                ),
            )
            imported.append(
                {
                    "id": game_id,
                    "white": game.white,
                    "black": game.black,
                    "result": game.result,
                    "event": game.event,
                    "date": game.date,
                    "moves_san": game.moves_san,
                    "moves_uci": game.moves_uci,
                    "start_fen": game.start_fen,
                }
            )
        return imported

    def search_database(
        self,
        query: str = "",
        *,
        result: str | None = None,
        eco: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM pgn_database WHERE 1=1"
        params: list[object] = []
        if query.strip():
            pattern = f"%{query.strip()}%"
            sql += " AND (white LIKE ? OR black LIKE ? OR event LIKE ? OR opening LIKE ?)"
            params.extend([pattern, pattern, pattern, pattern])
        if result:
            sql += " AND result = ?"
            params.append(result)
        if eco:
            sql += " AND eco LIKE ?"
            params.append(f"{eco}%")
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        rows = self.db.fetch_all(sql, tuple(params))
        return [self._public_pgn_row(row) for row in rows]

    def get_database_game(self, game_id: int) -> dict[str, Any]:
        row = self.db.fetch_one("SELECT * FROM pgn_database WHERE id = ?", (game_id,))
        if row is None:
            raise AnalysisError("Không tìm thấy ván cờ trong cơ sở dữ liệu.")
        return self._public_pgn_row(row)

    def opening_explorer(self, moves_uci: list[str]) -> dict[str, Any]:
        """Aggregate continuations from imported PGNs (never invents games)."""
        from chess_project.engine.openings import find_opening, is_book_move
        continuations: dict[str, int] = {}
        total = 0
        prefix_len = len(moves_uci)
        for row in self.db.fetch_all("SELECT moves_uci FROM pgn_database"):
            try:
                moves = json.loads(row["moves_uci"])
            except json.JSONDecodeError:
                continue
            if moves[:prefix_len] != moves_uci:
                continue
            total += 1
            if len(moves) > prefix_len:
                next_move = moves[prefix_len]
                continuations[next_move] = continuations.get(next_move, 0) + 1
        board = Board(START_FEN)
        legal_san: dict[str, str] = {}
        for uci in moves_uci:
            try:
                move = board.parse_uci(uci)
            except ValueError:
                break
            board.make_move(move)
        for move in board.legal_moves():
            legal_san[board.uci_for_move(move)] = board.move_to_san(move)
        moves_result = [
            {"uci": uci, "san": legal_san.get(uci, uci), "games": count, "percent": round(count / total * 100, 1) if total else 0.0}
            for uci, count in sorted(continuations.items(), key=lambda item: item[1], reverse=True)
        ]
        opening = find_opening(moves_uci)
        return {
            "moves": moves_uci,
            "total_games": total,
            "opening": {"name": opening.name, "eco": opening.eco, "description": opening.description} if opening else None,
            "book_move": is_book_move(moves_uci) if moves_uci else True,
            "continuations": moves_result,
        }

    def create_collection(self, user_id: int, name: str, game_ids: list[int] | None = None) -> dict[str, Any]:
        name = name.strip()[:60]
        if not name:
            raise AnalysisError("Tên bộ sưu tập không được để trống.")
        collection_id = self.db.execute(
            "INSERT INTO collections (user_id, name, game_ids) VALUES (?, ?, ?)",
            (user_id, name, json.dumps(game_ids or [])),
        )
        return {"id": collection_id, "name": name, "game_ids": game_ids or []}

    def list_collections(self, user_id: int) -> list[dict[str, Any]]:
        rows = self.db.fetch_all("SELECT * FROM collections WHERE user_id = ? ORDER BY id DESC", (user_id,))
        return [
            {"id": row["id"], "name": row["name"], "game_ids": json.loads(row["game_ids"] or "[]"), "created_at": row["created_at"]}
            for row in rows
        ]

    def add_to_collection(self, user_id: int, collection_id: int, game_id: int) -> dict[str, Any]:
        row = self.db.fetch_one("SELECT * FROM collections WHERE id = ? AND user_id = ?", (collection_id, user_id))
        if row is None:
            raise AnalysisError("Không tìm thấy bộ sưu tập.")
        ids = json.loads(row["game_ids"] or "[]")
        if game_id not in ids:
            ids.append(game_id)
            self.db.execute("UPDATE collections SET game_ids = ? WHERE id = ?", (json.dumps(ids), collection_id))
        return {"id": collection_id, "name": row["name"], "game_ids": ids}

    def trends(self, user_id: int) -> dict[str, Any]:
        rows = self.db.fetch_all(
            "SELECT gh.*, g.engine_used, g.time_control FROM game_history gh LEFT JOIN games g ON g.id = gh.game_id WHERE gh.user_id = ? ORDER BY gh.played_at DESC LIMIT 50",
            (user_id,),
        )
        total = len(rows)
        wins = sum(1 for row in rows if row["result"] == "win")
        draws = sum(1 for row in rows if row["result"] == "draw")
        losses = sum(1 for row in rows if row["result"] == "loss")
        by_engine: dict[str, dict[str, int]] = {}
        by_time_control: dict[str, dict[str, int]] = {}
        for row in rows:
            engine = row["engine_used"] or ORIGINAL_MODEL
            bucket = by_engine.setdefault(engine, {"win": 0, "draw": 0, "loss": 0, "games": 0})
            bucket["games"] += 1
            bucket[row["result"]] = bucket.get(row["result"], 0) + 1
            tc = row["time_control"] or "rapid"
            tc_bucket = by_time_control.setdefault(tc, {"win": 0, "draw": 0, "loss": 0, "games": 0})
            tc_bucket["games"] += 1
            tc_bucket[row["result"]] = tc_bucket.get(row["result"], 0) + 1
        review_rows = self.db.fetch_all(
            "SELECT classification, COUNT(*) AS total FROM game_review_moves WHERE user_id = ? GROUP BY classification",
            (user_id,),
        ) if self._has_review_table() else []
        return {
            "games": total,
            "wins": wins,
            "draws": draws,
            "losses": losses,
            "win_rate": round(wins / total * 100, 1) if total else 0.0,
            "by_engine": by_engine,
            "by_time_control": by_time_control,
            "move_classifications": {row["classification"]: int(row["total"]) for row in review_rows},
            "recent": [
                {
                    "game_id": row["game_id"],
                    "result": row["result"],
                    "opponent": row["opponent"],
                    "played_at": row["played_at"],
                    "engine_used": row["engine_used"] or ORIGINAL_MODEL,
                    "time_control": row["time_control"] or "rapid",
                }
                for row in rows[:20]
            ],
        }

    def save_review_moves(self, user_id: int, game_id: int, moves: list[dict[str, Any]]) -> None:
        game = self.db.fetch_one("SELECT id FROM games WHERE id = ?", (game_id,))
        if game is None:
            game_id = self.db.execute(
                """
                INSERT INTO games (white_name, black_name, mode, variant, time_control, result, engine_used)
                VALUES ('Phân tích', 'Phân tích', 'analysis', 'standard', 'rapid', '*', ?)
                """,
                (str(moves[0].get("engine", ORIGINAL_MODEL)) if moves else ORIGINAL_MODEL,),
            )
        for move in moves:
            self.db.execute(
                """
                INSERT INTO game_review_moves (user_id, game_id, ply, classification, loss_cp, engine)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    game_id,
                    int(move.get("ply", 0)),
                    str(move.get("classification", "")),
                    int(move.get("loss_cp", 0)),
                    str(move.get("engine", ORIGINAL_MODEL)),
                ),
            )

    def _has_review_table(self) -> bool:
        if hasattr(self.db, "table_exists"):
            return bool(self.db.table_exists("game_review_moves"))
        row = self.db.fetch_one(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'game_review_moves'"
        )
        return row is not None

    @staticmethod
    def _public_pgn_row(row: Any) -> dict[str, Any]:
        return {
            "id": row["id"],
            "event": row["event"],
            "site": row["site"],
            "date": row["date"],
            "white": row["white"],
            "black": row["black"],
            "result": row["result"],
            "eco": row["eco"],
            "opening": row["opening"],
            "moves_san": json.loads(row["moves_san"] or "[]"),
            "moves_uci": json.loads(row["moves_uci"] or "[]"),
            "start_fen": row["start_fen"],
            "pgn": row["pgn"],
        }


__all__ = ["AnalysisService", "AnalysisError"]
