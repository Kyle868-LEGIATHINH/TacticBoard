"""Named chess bots with distinct styles and estimated Elo levels."""

from __future__ import annotations

import random
from dataclasses import dataclass

from chess_project.engine.board import Board
from chess_project.engine.base import ORIGINAL_MODEL, STOCKFISH_ENGINE, create_engine, select_engine
from chess_project.engine.stockfish.adapter import StockfishStrength
from chess_project.engine.evaluation import MATE_SCORE, PIECE_VALUES, evaluate
from chess_project.engine.move import (
    MOVE_CAPTURE,
    move_flags,
    move_from,
    move_to,
)
from chess_project.engine.search import Searcher


@dataclass(frozen=True, slots=True)
class BotProfile:
    id: str
    name: str
    elo: int
    level: int
    style: str
    description: str
    depth: int
    movetime_ms: int
    randomness_cp: int
    blunder_chance: float

    @property
    def personality(self) -> str:
        return BOT_PERSONALITIES.get(self.id, "balanced")


BOTS: tuple[BotProfile, ...] = (
    BotProfile("tiny-tuan", "Tí Tuấn", 450, 1, "Ngẫu nhiên vui vẻ",
               "Hay đi nước bất ngờ, thích ăn quân nhưng dễ mắc bẫy.", 1, 40, 120, 0.25),
    BotProfile("rook-robin", "Rô-bin", 750, 2, "Thích đổi quân",
               "Ưu tiên đổi quân đơn giản và giữ thế trận cân bằng.", 1, 80, 70, 0.15),
    BotProfile("bishop-binh", "Tượng Bình", 1000, 3, "Tấn công cánh",
               "Thích mở cột, đẩy tốt cánh và tạo áp lực lên vua đối phương.", 2, 120, 40, 0.08),
    BotProfile("knight-khoa", "Mã Khoa", 1300, 4, "Chiến thuật",
               "Tìm đòn chiến thuật, bẫy mã và tính toán 3-4 nước.", 2, 180, 20, 0.04),
    BotProfile("queen-quynh", "Hậu Quỳnh", 1600, 5, "Tấn công mạnh",
               "Đưa hậu vào trận sớm, tạo đe dọa trực diện lên vua.", 3, 260, 10, 0.02),
    BotProfile("king-kien", "Vua Kiên", 1900, 6, "Chắc chắn",
               "Phòng thủ vững, chờ đối thủ sai lầm rồi phản công.", 3, 400, 5, 0.01),
    BotProfile("master-minh", "Kiện Tướng Minh", 2200, 7, "Cân bằng",
               "Tính toán sâu, ưu tiên cấu trúc tốt và an toàn vua.", 4, 650, 0, 0.0),
    BotProfile("grandmaster-giang", "Đại Kiện Tướng Giang", 2500, 8, "Chuyên nghiệp",
               "Tìm kiếm sâu, tối ưu từng nước đi và chuyển đổi lợi thế chính xác.", 5, 900, 0, 0.0),
)

BOTS_BY_LEVEL = {bot.level: bot for bot in BOTS}
BOTS_BY_ID = {bot.id: bot for bot in BOTS}

BOT_PERSONALITIES = {
    "tiny-tuan": "impulsive",
    "rook-robin": "impulsive",
    "bishop-binh": "balanced",
    "knight-khoa": "balanced",
    "queen-quynh": "balanced",
    "king-kien": "careful",
    "master-minh": "careful",
    "grandmaster-giang": "careful",
}


def bot_strength(
    profile: BotProfile,
    override: StockfishStrength | dict[str, object] | None = None,
) -> StockfishStrength:
    """Map a bot profile to Stockfish while honoring an explicit user override."""
    profile_depth = max(1, profile.depth + 1)
    profile_movetime = max(1, profile.movetime_ms)
    if override is None:
        return StockfishStrength(
            mode="elo",
            elo=profile.elo,
            skill=max(0, min(20, (profile.level - 1) * 3)),
            depth=profile_depth,
            movetime_ms=profile_movetime,
        )
    requested = (
        override
        if isinstance(override, StockfishStrength)
        else StockfishStrength.from_dict(dict(override))
    )
    if requested.mode == "full":
        return StockfishStrength(
            mode="full",
            elo=requested.elo,
            skill=requested.skill,
            depth=requested.depth,
            movetime_ms=requested.movetime_ms,
            threads=requested.threads,
            hash_mb=requested.hash_mb,
        )
    return StockfishStrength(
        mode=requested.mode,
        elo=requested.elo,
        skill=requested.skill,
        depth=requested.depth or profile_depth,
        movetime_ms=requested.movetime_ms or profile_movetime,
        threads=requested.threads,
        hash_mb=requested.hash_mb,
    )


def bot_search_limits(
    profile: BotProfile,
    strength: StockfishStrength,
) -> tuple[int | None, int | None]:
    """Return bounded search limits for a bot move in the selected strength mode."""
    if strength.mode == "full":
        return strength.depth, strength.movetime_ms
    return (
        strength.depth or max(1, profile.depth + 1),
        strength.movetime_ms or max(1, profile.movetime_ms),
    )


class BotPlayer:
    """Chooses moves according to a bot profile's strength and style."""

    def __init__(
        self,
        profile: BotProfile,
        seed: int | None = None,
        config_path: str | None = None,
    ) -> None:
        self.profile = profile
        self.random = random.Random(seed)
        self.searcher = Searcher()
        self.config_path = config_path

    def _stockfish_move(
        self,
        board: Board,
        strength: StockfishStrength | None = None,
    ) -> int | None:
        selected, _message, binary = select_engine(
            STOCKFISH_ENGINE, config_path=self.config_path
        )
        if selected != STOCKFISH_ENGINE:
            return None
        engine = create_engine(
            STOCKFISH_ENGINE, config_path=self.config_path, binary=binary
        )
        try:
            engine.start()
            effective_strength = strength or bot_strength(self.profile)
            if hasattr(engine, "configure_strength"):
                engine.configure_strength(effective_strength)
            else:
                engine.set_strength(self.profile.level, elo=self.profile.elo)
            depth, movetime_ms = bot_search_limits(self.profile, effective_strength)
            analysis = engine.analyse(
                board,
                depth=depth,
                movetime_ms=movetime_ms,
                multipv=1,
            )
            if analysis.best_move:
                return board.parse_uci(analysis.best_move)
        except (RuntimeError, ValueError):
            return None
        finally:
            engine.close()
        return None

    def choose_move(
        self,
        board: Board,
        strength: StockfishStrength | None = None,
    ) -> int | None:
        legal = board.legal_moves()
        if not legal:
            return None
        if len(legal) == 1:
            return legal[0]
        if self.random.random() < self.profile.blunder_chance:
            return self.random.choice(legal)
        stockfish_move = self._stockfish_move(board, strength=strength)
        if stockfish_move is not None:
            return stockfish_move
        depth = self.profile.depth
        if board.fullmove_number > 20:
            depth = max(1, depth - 1)
        multi_pv = min(5, len(legal)) if self.profile.randomness_cp > 0 else 1
        result = self.searcher.search(
            board,
            depth=depth,
            movetime_ms=self.profile.movetime_ms,
            multi_pv=multi_pv,
        )
        if not result.best_move:
            return legal[0]
        candidates = result.multipv or [(result.best_move, result.score, result.pv)]
        scored = self._apply_style(board, candidates)
        best_score = scored[0][0]
        # Randomize among near-best moves according to the bot's level.
        acceptable = [
            (score, move)
            for score, move in scored
            if score >= best_score - self.profile.randomness_cp
        ]
        if not acceptable:
            return result.best_move
        return self.random.choice(acceptable)[1]

    def _apply_style(
        self, board: Board, candidates: list[tuple[int, int, list[int]]]
    ) -> list[tuple[int, int]]:
        style = self.profile.style
        scored: list[tuple[int, int]] = []
        for move, score, _pv in candidates:
            adjusted = score
            from_square = move_from(move)
            to_square = move_to(move)
            piece = board.squares[from_square]
            if style == "Thích đổi quân" and move_flags(move) & MOVE_CAPTURE:
                adjusted += 15
            if style == "Tấn công cánh" and piece >= 0 and piece % 6 in (0, 2, 4):
                rank = to_square // 8
                if (board.turn == 0 and rank >= 4) or (board.turn == 1 and rank <= 3):
                    adjusted += 18
            if style == "Tấn công mạnh" and piece >= 0 and piece % 6 == 4:
                adjusted += 20
            if style == "Phòng thủ vững" and move_flags(move) & MOVE_CAPTURE:
                adjusted -= 5
            scored.append((adjusted, move))
        scored.sort(key=lambda item: item[0], reverse=True)
        return scored


def list_bots() -> list[dict[str, object]]:
    return [
        {
            "id": bot.id,
            "name": bot.name,
            "elo": bot.elo,
            "level": bot.level,
            "style": bot.style,
            "description": bot.description,
            "personality": BOT_PERSONALITIES.get(bot.id, "balanced"),
        }
        for bot in BOTS
    ]


__all__ = [
    "BotProfile",
    "BOTS",
    "BOTS_BY_LEVEL",
    "BOTS_BY_ID",
    "BOT_PERSONALITIES",
    "bot_strength",
    "bot_search_limits",
    "BotPlayer",
    "list_bots",
]
