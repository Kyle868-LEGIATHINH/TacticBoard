"""Human-like bot thinking-time model without any UI dependencies."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any

from chess_project.engine.board import Board
from chess_project.engine.move import (
    MOVE_CAPTURE,
    move_flags,
    move_from_uci,
    move_from,
    move_to,
)


SPEED_MULTIPLIERS: dict[str, float] = {
    "instant": 0.0,
    "fast": 0.55,
    "human": 1.0,
    "slow": 1.45,
}

PERSONALITY_MULTIPLIERS: dict[str, float] = {
    "impulsive": 0.72,
    "balanced": 1.0,
    "careful": 1.27,
}

MIN_DELAY_MS = 220
MAX_CLOCK_FRACTION = 1.0 / 12.0
BASE_DELAY_MS: dict[str, float] = {
    "bullet": 700.0,
    "blitz": 1150.0,
    "rapid": 1950.0,
    "daily": 2000.0,
}


@dataclass(frozen=True, slots=True)
class TimingContext:
    time_control: str = "rapid"
    initial_ms: int = 600_000
    remaining_ms: int = 600_000
    increment_ms: int = 5_000
    forced_move: bool = False
    obvious_recapture: bool = False
    opening: bool = False
    middlegame: bool = False
    book_move: bool = False
    legal_move_count: int = 20
    capture_count: int = 0
    check_count: int = 0
    evaluation_swing_cp: int | None = None

    @classmethod
    def from_board(
        cls,
        board: Board,
        move_uci: str,
        *,
        time_control: str,
        remaining_ms: int,
        initial_ms: int = 600_000,
        increment_ms: int = 0,
        history_uci: list[str] | None = None,
        evaluation_swing_cp: int | None = None,
        is_book_move: bool = False,
    ) -> "TimingContext":
        legal = board.legal_moves()
        forced = len(legal) <= 1
        recapture = False
        capture_count = 0
        check_count = 0
        for move in legal:
            if move_flags(move) & MOVE_CAPTURE:
                capture_count += 1
            temp = board.copy()
            temp.make_move(move)
            if temp.in_check():
                check_count += 1
        if history_uci and board.history:
            previous = history_uci[-1]
            try:
                _previous_from, victim_square, _previous_promo = move_from_uci(previous)
                previous_was_capture = getattr(board.history[-1], "captured_piece", -1) >= 0
                if previous_was_capture:
                    for move in legal:
                        if move_to(move) == victim_square and move_flags(move) & MOVE_CAPTURE:
                            recapture = True
                            break
            except ValueError:
                recapture = False
        ply_count = len(history_uci or [])
        opening = ply_count < 12
        middlegame = 12 <= ply_count < 54
        return cls(
            time_control=time_control,
            initial_ms=max(0, int(initial_ms)),
            remaining_ms=max(0, int(remaining_ms)),
            increment_ms=max(0, int(increment_ms)),
            forced_move=forced,
            obvious_recapture=recapture,
            opening=opening,
            middlegame=middlegame,
            book_move=bool(is_book_move),
            legal_move_count=len(legal),
            capture_count=capture_count,
            check_count=check_count,
            evaluation_swing_cp=evaluation_swing_cp,
        )


def _time_band(time_control: str, initial_ms: int, remaining_ms: int) -> str:
    control = (time_control or "rapid").lower()
    if control == "bullet" or initial_ms <= 90_000 or remaining_ms <= 90_000:
        return "bullet"
    if control == "blitz" or initial_ms <= 300_000 or remaining_ms <= 300_000:
        return "blitz"
    return "rapid" if control != "daily" else "daily"


def _truncated_lognormal(rng: random.Random, sigma: float = 0.42) -> float:
    return max(0.62, min(1.65, math.exp(rng.gauss(0.0, sigma))))


def compute_delay_ms(
    context: TimingContext,
    *,
    personality: str = "balanced",
    speed: str = "human",
    seed: int | None = None,
    rng: random.Random | None = None,
) -> int:
    """Compute a human-like delay in milliseconds, bounded by the bot clock."""
    normalized_speed = (speed or "human").strip().lower()
    if normalized_speed == "instant":
        return 0
    if context.remaining_ms <= 0:
        return 0
    random_source = rng or random.Random(seed)
    band = _time_band(context.time_control, context.initial_ms, context.remaining_ms)
    base = BASE_DELAY_MS.get(band, 1800.0)
    personality_factor = PERSONALITY_MULTIPLIERS.get((personality or "balanced").lower(), 1.0)
    speed_factor = SPEED_MULTIPLIERS.get(normalized_speed, 1.0)
    delay = base * personality_factor * speed_factor * _truncated_lognormal(random_source)

    if context.forced_move:
        delay *= 0.14
    elif context.obvious_recapture:
        delay *= 0.28
    if context.book_move:
        delay *= 0.35
    elif context.opening:
        delay *= 0.58
    elif context.middlegame:
        delay *= 1.28

    complexity = 0.0
    complexity += min(1.0, max(0, context.legal_move_count - 16) / 22.0) * 0.42
    complexity += min(1.0, context.capture_count / 7.0) * 0.24
    complexity += min(1.0, context.check_count / 3.0) * 0.22
    if context.evaluation_swing_cp is not None:
        complexity += min(1.0, abs(int(context.evaluation_swing_cp)) / 300.0) * 0.35
    delay *= 0.80 + complexity

    if context.forced_move:
        delay = min(delay, 420.0)
    else:
        critical = (
            complexity >= 0.26
            or context.capture_count >= 4
            or context.check_count >= 2
            or (
                context.evaluation_swing_cp is not None
                and abs(int(context.evaluation_swing_cp)) >= 100
            )
        )
        if critical and context.middlegame and random_source.random() < 0.16:
            delay *= 1.9
        elif critical and not context.opening and random_source.random() < 0.10:
            delay *= 1.55
        elif not critical and random_source.random() < 0.15:
            delay *= 0.48

    if band == "bullet":
        delay *= 0.50
    elif band == "blitz":
        delay *= 0.76

    delay = max(float(MIN_DELAY_MS), delay)
    if context.forced_move:
        delay = min(delay, 420.0)

    clock_cap_ms = int(context.remaining_ms * MAX_CLOCK_FRACTION)
    hard_cap = max(0, clock_cap_ms)
    if hard_cap <= 0:
        return 0
    return int(max(0, min(delay, float(hard_cap))))


class PendingBotMove:
    """Holds a computed engine move until its human-like delay elapses."""

    def __init__(self, delay_ms: int, move_uci: str) -> None:
        self.delay_ms = max(0, int(delay_ms))
        self.move_uci = move_uci
        self.ready_at: float | None = None
        self.emitted = False

    def start(self, now: float) -> None:
        self.ready_at = now + self.delay_ms / 1000.0

    def ready(self, now: float) -> bool:
        return self.ready_at is not None and now >= self.ready_at

    def take(self, now: float) -> str | None:
        if not self.emitted and self.ready(now):
            self.emitted = True
            return self.move_uci
        return None


class BotMoveGate:
    """State machine for engine completion versus thinking-time delay."""

    def __init__(self, delay_ms: int, move_uci: str) -> None:
        self.pending = PendingBotMove(delay_ms, move_uci)
        self._engine_ready = False

    def engine_finished(self, now: float, *, elapsed_ms: int = 0) -> str | None:
        self._engine_ready = True
        self.pending.delay_ms = max(0, self.pending.delay_ms - max(0, int(elapsed_ms)))
        self.pending.start(now)
        return self.poll(now)

    def poll(self, now: float) -> str | None:
        if not self._engine_ready:
            return None
        return self.pending.take(now)

    @property
    def emitted(self) -> bool:
        return self.pending.emitted


def estimate_evaluation_swing(lines: list[Any]) -> int | None:
    """Return cp spread across MultiPV engine lines when available."""
    scores: list[int] = []
    for line in lines or []:
        score = getattr(line, "score_cp", None)
        if score is None and isinstance(line, dict):
            score = line.get("score_cp")
        if isinstance(score, int):
            scores.append(score)
    if len(scores) < 2:
        return None
    return max(scores) - min(scores)


__all__ = [
    "SPEED_MULTIPLIERS",
    "PERSONALITY_MULTIPLIERS",
    "MIN_DELAY_MS",
    "MAX_CLOCK_FRACTION",
    "TimingContext",
    "compute_delay_ms",
    "PendingBotMove",
    "BotMoveGate",
    "estimate_evaluation_swing",
]
