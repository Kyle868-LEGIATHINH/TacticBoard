"""Tests for the UI-agnostic human-like bot timing model."""

from __future__ import annotations

import random

from chess_project.engine.board import Board
from chess_project.services.bot_timing import (
    MAX_CLOCK_FRACTION,
    MIN_DELAY_MS,
    BotMoveGate,
    TimingContext,
    compute_delay_ms,
    estimate_evaluation_swing,
)


def test_delay_respects_bounds_and_instant_mode() -> None:
    context = TimingContext(
        time_control="rapid",
        initial_ms=600_000,
        remaining_ms=600_000,
        legal_move_count=20,
    )
    for seed in range(20):
        delay = compute_delay_ms(context, personality="balanced", speed="human", seed=seed)
        assert delay >= MIN_DELAY_MS
        assert delay <= int(context.remaining_ms * MAX_CLOCK_FRACTION)
    assert compute_delay_ms(context, speed="instant", seed=1) == 0
    assert compute_delay_ms(context, speed="fast", seed=1) < compute_delay_ms(
        context, speed="human", seed=1
    )
    assert compute_delay_ms(context, speed="slow", seed=1) > compute_delay_ms(
        context, speed="human", seed=1
    )


def test_clock_cap_prevents_flagging() -> None:
    for remaining in (600, 1_500, 3_000, 30_000):
        context = TimingContext(
            time_control="bullet",
            initial_ms=60_000,
            remaining_ms=remaining,
            legal_move_count=30,
        )
        delay = compute_delay_ms(context, personality="careful", speed="slow", seed=7)
        assert delay <= int(remaining * MAX_CLOCK_FRACTION)
    assert compute_delay_ms(TimingContext(remaining_ms=0), seed=1) == 0


def test_forced_move_and_recapture_shortcuts() -> None:
    forced_board = Board("7k/8/6K1/8/8/8/8/7Q b - - 0 1")
    forced_context = TimingContext.from_board(
        forced_board,
        "h8g8",
        time_control="rapid",
        remaining_ms=600_000,
        initial_ms=600_000,
    )
    assert forced_context.forced_move is True
    normal_context = TimingContext(
        time_control="rapid",
        initial_ms=600_000,
        remaining_ms=600_000,
        legal_move_count=30,
    )
    forced_delay = compute_delay_ms(forced_context, personality="careful", seed=11)
    normal_delay = compute_delay_ms(normal_context, personality="careful", seed=11)
    assert forced_delay <= 650
    assert forced_delay < normal_delay

    recapture_board = Board("4k3/8/2p5/3N4/4P3/8/8/4K3 b - - 0 1")
    recapture_board.make_move(recapture_board.parse_uci("c6d5"))
    recapture_context = TimingContext.from_board(
        recapture_board,
        "e4d5",
        time_control="rapid",
        remaining_ms=600_000,
        initial_ms=600_000,
        history_uci=["c6d5"],
    )
    assert recapture_context.obvious_recapture is True
    recapture_delay = compute_delay_ms(recapture_context, personality="balanced", seed=5)
    plain_delay = compute_delay_ms(
        TimingContext(
            time_control="rapid",
            initial_ms=600_000,
            remaining_ms=600_000,
            legal_move_count=30,
        ),
        personality="balanced",
        seed=5,
    )
    assert recapture_delay < plain_delay


def test_seed_reproducibility_and_rng_injection() -> None:
    context = TimingContext(
        time_control="blitz",
        initial_ms=180_000,
        remaining_ms=150_000,
        legal_move_count=26,
        capture_count=3,
        check_count=1,
        evaluation_swing_cp=120,
    )
    first = compute_delay_ms(context, personality="impulsive", speed="human", seed=1234)
    second = compute_delay_ms(context, personality="impulsive", speed="human", seed=1234)
    assert first == second
    rng_a = random.Random(99)
    rng_b = random.Random(99)
    assert compute_delay_ms(context, rng=rng_a) == compute_delay_ms(context, rng=rng_b)


def test_gate_never_emits_before_delay_and_handles_elapsed_engine_time() -> None:
    gate = BotMoveGate(500, "e2e4")
    assert gate.engine_finished(100.0) is None
    assert gate.poll(100.25) is None
    assert gate.poll(100.49) is None
    assert gate.poll(100.5) == "e2e4"
    assert gate.poll(101.0) is None
    assert gate.emitted is True

    fast_gate = BotMoveGate(500, "d2d4")
    assert fast_gate.engine_finished(200.0, elapsed_ms=500) == "d2d4"
    assert fast_gate.poll(200.0) is None


def test_evaluation_swing_uses_multipv_scores() -> None:
    assert estimate_evaluation_swing([]) is None
    assert estimate_evaluation_swing([{"score_cp": 20}]) is None
    assert estimate_evaluation_swing([{"score_cp": -35}, {"score_cp": 90}]) == 125
