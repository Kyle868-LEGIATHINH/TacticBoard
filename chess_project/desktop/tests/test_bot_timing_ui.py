"""Desktop integration tests for the human-like bot delay gate."""

from __future__ import annotations

import time

from chess_project.desktop.pages.play_page import PlayPage
from chess_project.engine.base import ORIGINAL_MODEL


def _prepare_bot_turn(page: PlayPage) -> int:
    page._begin_new_game(
        {
            "mode": "bot",
            "bot_level": 3,
            "engine": ORIGINAL_MODEL,
            "opponent_name": "Bot",
            "time_control": "rapid",
            "initial_seconds": 600,
            "increment_seconds": 5,
            "color": "white",
            "variant": "standard",
            "rated": False,
        }
    )
    page._on_move_requested("e2e4")
    page._cancel_bot_move()
    page._bot_thinking = True
    page._bot_started_at = time.monotonic()
    page._bot_request_seq += 1
    page._refresh_players()
    return page._bot_request_seq


def test_play_page_holds_bot_move_until_delay(qapp, context, notifications, sound) -> None:
    page = PlayPage(context, notifications, sound)
    try:
        request_id = _prepare_bot_turn(page)
        page._compute_bot_delay = lambda _context, _profile: 150
        page._on_bot_result(
            {"engine": ORIGINAL_MODEL, "best_move": "e7e5"},
            request_id=request_id,
        )
        assert page._bot_thinking is True
        assert page._bot_gate is not None
        assert page.session.history_uci == ["e2e4"]
        assert page.top_player.is_thinking() is True

        time.sleep(0.05)
        qapp.processEvents()
        assert page.session.history_uci == ["e2e4"]

        deadline = time.monotonic() + 1.5
        while page.session.history_uci == ["e2e4"] and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.02)
        assert page.session.history_uci == ["e2e4", "e7e5"]
        assert page._bot_thinking is False
        assert page.top_player.is_thinking() is False
    finally:
        page.shutdown()


def test_play_page_instant_speed_emits_without_waiting(qapp, context, notifications, sound) -> None:
    context.settings.bot_speed = "instant"
    page = PlayPage(context, notifications, sound)
    try:
        request_id = _prepare_bot_turn(page)
        page._on_bot_result(
            {"engine": ORIGINAL_MODEL, "best_move": "e7e5"},
            request_id=request_id,
        )
        assert page.session.history_uci == ["e2e4", "e7e5"]
        assert page._bot_thinking is False
    finally:
        page.shutdown()


def test_play_page_engine_time_longer_than_delay_plays_immediately(
    qapp, context, notifications, sound
) -> None:
    page = PlayPage(context, notifications, sound)
    try:
        request_id = _prepare_bot_turn(page)
        page._compute_bot_delay = lambda _context, _profile: 500
        page._bot_started_at = time.monotonic() - 1.0
        page._on_bot_result(
            {"engine": ORIGINAL_MODEL, "best_move": "e7e5"},
            request_id=request_id,
        )
        assert page.session.history_uci == ["e2e4", "e7e5"]
        assert page._bot_gate is None
    finally:
        page.shutdown()


def test_play_page_takeback_cancels_pending_bot_move(qapp, context, notifications, sound) -> None:
    page = PlayPage(context, notifications, sound)
    try:
        request_id = _prepare_bot_turn(page)
        page._compute_bot_delay = lambda _context, _profile: 500
        page._on_bot_result(
            {"engine": ORIGINAL_MODEL, "best_move": "e7e5"},
            request_id=request_id,
        )
        assert page._bot_gate is not None
        page.takeback()
        assert page._bot_gate is None
        assert page._bot_thinking is False
        assert page.session.history_uci == []
    finally:
        page.shutdown()
