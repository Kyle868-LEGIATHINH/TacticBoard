"""Live spectating, tournaments, bot-vs-bot events and vote chess."""

from __future__ import annotations

import json
import random
import time
from typing import Any

from chess_project.engine.board import Board
from chess_project.engine.constants import START_FEN
from chess_project.services.bots import BOTS, BotPlayer
from chess_project.services.database import Database


class SpectateService:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.live_games: dict[int, dict[str, Any]] = {}
        self._next_live_id = 1
        self.seed_demo_events()

    def seed_demo_events(self) -> None:
        existing = self.db.fetch_one("SELECT COUNT(*) AS total FROM tournaments")
        if existing and int(existing["total"]) == 0:
            self.db.execute(
                "INSERT INTO tournaments (name, kind, status) VALUES (?, ?, ?)",
                ("Giải Mô hình gốc mở rộng", "bot", "live"),
            )
            self.db.execute(
                "INSERT INTO tournaments (name, kind, status) VALUES (?, ?, ?)",
                ("Cúp Stockfish tốc độ", "bot", "upcoming"),
            )
            self.db.execute(
                "INSERT INTO tournaments (name, kind, status) VALUES (?, ?, ?)",
                ("Giải cộng đồng cuối tuần", "community", "upcoming"),
            )

    # ---- Live bot-vs-bot spectating ----
    def start_live_bot_game(self, white_bot: int = 2, black_bot: int = 4, moves_per_tick: int = 1) -> dict[str, Any]:
        white_profile = BOTS[max(1, min(8, white_bot)) - 1]
        black_profile = BOTS[max(1, min(8, black_bot)) - 1]
        board = Board(START_FEN)
        game_id = self._next_live_id
        self._next_live_id += 1
        game = {
            "id": game_id,
            "board": board,
            "white": white_profile,
            "black": black_profile,
            "moves_uci": [],
            "moves_san": [],
            "white_player": BotPlayer(white_profile, seed=game_id * 101 + 1),
            "black_player": BotPlayer(black_profile, seed=game_id * 101 + 2),
            "finished": False,
            "result": "*",
            "created_at": time.time(),
            "spectators": 0,
        }
        self.live_games[game_id] = game
        if moves_per_tick:
            self.advance_live_game(game_id, moves_per_tick)
        return self._live_dict(game)

    def advance_live_game(self, game_id: int, plies: int = 1) -> dict[str, Any]:
        game = self.live_games.get(game_id)
        if game is None:
            raise ValueError("Không tìm thấy ván đang xem.")
        if game["finished"]:
            return self._live_dict(game)
        board: Board = game["board"]
        for _ in range(max(1, min(8, plies))):
            if board.is_game_over():
                break
            player = game["white_player"] if board.turn == 0 else game["black_player"]
            move = player.choose_move(board)
            if move is None:
                break
            san = board.move_to_san(move)
            uci = board.uci_for_move(move)
            board.make_move(move)
            game["moves_san"].append(san)
            game["moves_uci"].append(uci)
        outcome = board.outcome(claim_draw=False)
        if outcome is not None or not board.has_legal_move():
            game["finished"] = True
            if outcome is None:
                game["result"] = "*"
            elif outcome[0] == "draw":
                game["result"] = "1/2-1/2"
            else:
                game["result"] = "1-0" if outcome[0] == "white" else "0-1"
        return self._live_dict(game)

    def list_live_games(self) -> list[dict[str, Any]]:
        return [self._live_dict(game) for game in self.live_games.values()]

    def get_live_game(self, game_id: int) -> dict[str, Any]:
        game = self.live_games.get(game_id)
        if game is None:
            raise ValueError("Không tìm thấy ván đang xem.")
        game["spectators"] = int(game["spectators"]) + 1
        return self._live_dict(game)

    def _live_dict(self, game: dict[str, Any]) -> dict[str, Any]:
        board: Board = game["board"]
        white = game["white"]
        black = game["black"]
        return {
            "id": game["id"],
            "fen": board.fen(),
            "turn": "white" if board.turn == 0 else "black",
            "white": {"name": white.name, "elo": white.elo, "style": white.style},
            "black": {"name": black.name, "elo": black.elo, "style": black.style},
            "moves_uci": list(game["moves_uci"]),
            "moves_san": list(game["moves_san"]),
            "finished": game["finished"],
            "result": game["result"],
            "spectators": game["spectators"],
            "engine_used": "original",
        }

    # ---- Tournaments ----
    def list_tournaments(self) -> list[dict[str, Any]]:
        rows = self.db.fetch_all("SELECT * FROM tournaments ORDER BY id")
        return [dict(row) for row in rows]

    def join_tournament(self, tournament_id: int, user_id: int) -> dict[str, Any]:
        row = self.db.fetch_one("SELECT * FROM tournaments WHERE id = ?", (tournament_id,))
        if row is None:
            raise ValueError("Không tìm thấy giải đấu.")
        self.db.execute(
            "INSERT OR IGNORE INTO tournament_entries (tournament_id, user_id, score) VALUES (?, ?, 0)",
            (tournament_id, user_id),
        )
        return {"tournament_id": tournament_id, "joined": True}

    def tournament_standings(self, tournament_id: int) -> list[dict[str, Any]]:
        rows = self.db.fetch_all(
            """
            SELECT te.user_id, u.username, u.display_name, te.score
            FROM tournament_entries te LEFT JOIN users u ON u.id = te.user_id
            WHERE te.tournament_id = ? ORDER BY te.score DESC
            """,
            (tournament_id,),
        )
        return [dict(row) for row in rows]

    def run_bot_tournament(self, rounds: int = 1, seed: int | None = None) -> dict[str, Any]:
        """Play a deterministic round-robin among bots using the Original model."""
        randomizer = random.Random(seed)
        standings = {bot.name: {"name": bot.name, "elo": bot.elo, "points": 0.0, "games": 0} for bot in BOTS[:6]}
        pairings: list[tuple[str, str]] = []
        names = list(standings)
        for _ in range(max(1, min(3, rounds))):
            shuffled = names[:]
            randomizer.shuffle(shuffled)
            for index in range(0, len(shuffled) - 1, 2):
                pairings.append((shuffled[index], shuffled[index + 1]))
        games_result: list[dict[str, Any]] = []
        for white_name, black_name in pairings:
            white_bot = next(bot for bot in BOTS if bot.name == white_name)
            black_bot = next(bot for bot in BOTS if bot.name == black_name)
            board = Board(START_FEN)
            white_player = BotPlayer(white_bot, seed=randomizer.randrange(1_000_000))
            black_player = BotPlayer(black_bot, seed=randomizer.randrange(1_000_000))
            moves_san: list[str] = []
            for _ply in range(80):
                if board.is_game_over():
                    break
                player = white_player if board.turn == 0 else black_player
                move = player.choose_move(board)
                if move is None:
                    break
                moves_san.append(board.move_to_san(move))
                board.make_move(move)
            outcome = board.outcome(claim_draw=True)
            if outcome is None:
                result = "1/2-1/2"
            elif outcome[0] == "draw":
                result = "1/2-1/2"
            else:
                result = "1-0" if outcome[0] == "white" else "0-1"
            standings[white_name]["games"] += 1
            standings[black_name]["games"] += 1
            if result == "1-0":
                standings[white_name]["points"] += 1.0
            elif result == "0-1":
                standings[black_name]["points"] += 1.0
            else:
                standings[white_name]["points"] += 0.5
                standings[black_name]["points"] += 0.5
            games_result.append(
                {"white": white_name, "black": black_name, "result": result, "moves_san": moves_san, "engine_used": "original"}
            )
        table = sorted(standings.values(), key=lambda item: (item["points"], item["elo"]), reverse=True)
        return {"standings": table, "games": games_result, "engine_used": "original"}

    # ---- Vote chess ----
    def create_vote_game(self, title: str, created_by: int | None = None, fen: str = START_FEN) -> dict[str, Any]:
        board = Board(fen)
        game_id = self.db.execute(
            "INSERT INTO vote_chess_games (title, fen, moves_uci, side_to_move, status, created_by) VALUES (?, ?, '[]', ?, 'open', ?)",
            (title.strip()[:100] or "Ván cờ cộng đồng", fen, "w" if board.turn == 0 else "b", created_by),
        )
        return self.get_vote_game(game_id)

    def list_vote_games(self) -> list[dict[str, Any]]:
        rows = self.db.fetch_all("SELECT * FROM vote_chess_games ORDER BY id DESC")
        return [self._vote_dict(row) for row in rows]

    def get_vote_game(self, game_id: int) -> dict[str, Any]:
        row = self.db.fetch_one("SELECT * FROM vote_chess_games WHERE id = ?", (game_id,))
        if row is None:
            raise ValueError("Không tìm thấy ván vote chess.")
        return self._vote_dict(row)

    def cast_vote(self, game_id: int, user_id: int, move_uci: str) -> dict[str, Any]:
        row = self.db.fetch_one("SELECT * FROM vote_chess_games WHERE id = ?", (game_id,))
        if row is None:
            raise ValueError("Không tìm thấy ván vote chess.")
        board = Board(row["fen"])
        for uci in json.loads(row["moves_uci"] or "[]"):
            board.make_move(board.parse_uci(uci))
        try:
            move = board.parse_uci(move_uci)
        except ValueError as exc:
            raise ValueError("Nước đi không hợp lệ.") from exc
        canonical = board.uci_for_move(move)
        self.db.execute(
            """
            INSERT INTO vote_chess_votes (game_id, user_id, move_uci) VALUES (?, ?, ?)
            ON CONFLICT(game_id, user_id) DO UPDATE SET move_uci = excluded.move_uci, created_at = CURRENT_TIMESTAMP
            """,
            (game_id, user_id, canonical),
        )
        return self.get_vote_game(game_id)

    def resolve_vote(self, game_id: int) -> dict[str, Any]:
        row = self.db.fetch_one("SELECT * FROM vote_chess_games WHERE id = ?", (game_id,))
        if row is None:
            raise ValueError("Không tìm thấy ván vote chess.")
        votes = self.db.fetch_all(
            "SELECT move_uci, COUNT(*) AS total FROM vote_chess_votes WHERE game_id = ? GROUP BY move_uci ORDER BY total DESC, move_uci",
            (game_id,),
        )
        if not votes:
            raise ValueError("Chưa có phiếu bầu nào.")
        board = Board(row["fen"])
        moves = json.loads(row["moves_uci"] or "[]")
        for uci in moves:
            board.make_move(board.parse_uci(uci))
        chosen = votes[0]["move_uci"]
        move = board.parse_uci(chosen)
        moves.append(board.uci_for_move(move))
        board.make_move(move)
        status = "finished" if board.is_game_over() else "open"
        self.db.execute(
            "UPDATE vote_chess_games SET moves_uci = ?, fen = ?, side_to_move = ?, status = ? WHERE id = ?",
            (json.dumps(moves), row["fen"], "w" if board.turn == 0 else "b", status, game_id),
        )
        self.db.execute("DELETE FROM vote_chess_votes WHERE game_id = ?", (game_id,))
        return self.get_vote_game(game_id)

    def _vote_dict(self, row: Any) -> dict[str, Any]:
        board = Board(row["fen"])
        moves = json.loads(row["moves_uci"] or "[]")
        for uci in moves:
            board.make_move(board.parse_uci(uci))
        vote_rows = self.db.fetch_all(
            "SELECT move_uci, COUNT(*) AS total FROM vote_chess_votes WHERE game_id = ? GROUP BY move_uci ORDER BY total DESC",
            (row["id"],),
        )
        legal = []
        for move in board.legal_moves():
            uci = board.uci_for_move(move)
            legal.append({"uci": uci, "san": board.move_to_san(move)})
        return {
            "id": row["id"],
            "title": row["title"],
            "fen": board.fen(),
            "moves_uci": moves,
            "side_to_move": "white" if board.turn == 0 else "black",
            "status": row["status"],
            "created_by": row["created_by"],
            "votes": [{"uci": item["move_uci"], "count": int(item["total"])} for item in vote_rows],
            "legal_moves": legal,
        }


__all__ = ["SpectateService"]
