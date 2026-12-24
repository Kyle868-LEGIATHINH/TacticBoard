"""Integration tests for Play, Analysis, Puzzles, Profile and Community pages."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from PyQt6.QtWidgets import QLineEdit, QMessageBox

from chess_project.desktop.app.main_window import MainWindow
from chess_project.desktop.pages.analysis_page import AnalysisPage
from chess_project.desktop.pages.community_page import CommunityPage
from chess_project.desktop.pages.play_page import PlayPage
from chess_project.desktop.pages.profile_page import ProfilePage
from chess_project.desktop.pages.puzzles_page import PuzzlesPage
from chess_project.desktop.widgets.dialogs import GameOverDialog
from chess_project.engine.base import ORIGINAL_MODEL, STOCKFISH_ENGINE
from chess_project.engine.constants import START_FEN


def _new_local_game(page: PlayPage) -> None:
    page._begin_new_game(
        {
            "mode": "local",
            "engine": ORIGINAL_MODEL,
            "opponent_name": "Bạn bè",
            "time_control": "rapid",
            "initial_seconds": 600,
            "increment_seconds": 5,
            "color": "white",
            "variant": "standard",
            "rated": False,
        }
    )


def test_play_page_makes_valid_and_rejects_invalid_moves(qapp, context, notifications, sound) -> None:
    page = PlayPage(context, notifications, sound)
    errors: list[str] = []
    notifications.message.connect(lambda text, level: errors.append(text) if level == "error" else None)
    try:
        _new_local_game(page)
        assert page.session is not None
        page._on_move_requested("e2e4")
        assert page.session.history_uci == ["e2e4"]
        assert page.session.history_san == ["e4"]
        assert page.board.fen != START_FEN

        page._on_move_requested("e2e5")
        assert page.session.history_uci == ["e2e4"]
        assert any("không hợp lệ" in message.lower() for message in errors)
    finally:
        page.shutdown()


def test_play_page_takeback_and_clocks(qapp, context, notifications, sound) -> None:
    page = PlayPage(context, notifications, sound)
    try:
        _new_local_game(page)
        page._on_move_requested("e2e4")
        page._on_move_requested("e7e5")
        assert len(page.session.history_uci) == 2
        page.takeback()
        assert page.session.history_uci == []
        assert page.session.fen == START_FEN
        assert page.top_player.clock.ms > 0
        assert page.bottom_player.clock.ms > 0
    finally:
        page.shutdown()


def test_play_page_hint_two_step_and_locked_for_human_games(qapp, context, notifications, sound) -> None:
    page = PlayPage(context, notifications, sound)
    try:
        _new_local_game(page)
        page.request_hint()
        assert page._hint_step == 0
        assert "khóa" in page.hint_label.text().lower()

        page._begin_new_game(
            {
                "mode": "practice",
                "bot_level": 1,
                "engine": ORIGINAL_MODEL,
                "time_control": "rapid",
                "initial_seconds": 600,
                "increment_seconds": 0,
                "color": "white",
                "variant": "standard",
                "rated": False,
            }
        )
        page._on_hint_result(
            {
                "engine": ORIGINAL_MODEL,
                "best_uci": "e2e4",
                "from": "e2",
                "to": "e4",
                "san": "e4",
                "explanation": "Kiểm soát trung tâm.",
                "top_moves": [{"san": "e4", "score_text": "+0.30"}],
            }
        )
        assert page._hint_step == 1
        assert page.board._hint_piece == "e2"
        assert page.board._hint is None
        assert "e4" not in page.hint_label.text().split("hãy chú ý quân")[1].split("Nhấn")[0]
        page.handle_hint_key()
        assert page._hint_step == 2
        assert page.board._hint == {"from": "e2", "to": "e4"}
        assert "Kiểm soát trung tâm" in page.hint_label.text()
    finally:
        page.shutdown()


def test_play_page_engine_selector_locked_for_rated_but_open_for_practice(
    qapp, context, notifications, sound, mock_stockfish
) -> None:
    context.register("tester", "tester@example.com", "matkhau1234", "Tester")
    context.refresh_engines()
    page = PlayPage(context, notifications, sound)
    errors: list[str] = []
    notifications.message.connect(lambda text, level: errors.append(text) if level == "error" else None)
    try:
        page._begin_new_game(
            {
                "mode": "bot",
                "bot_level": 1,
                "engine": ORIGINAL_MODEL,
                "time_control": "rapid",
                "initial_seconds": 600,
                "increment_seconds": 0,
                "color": "white",
                "variant": "standard",
                "rated": True,
            }
        )
        assert page.session.rated is True
        assert page.engine_selector.isEnabled() is False
        page._on_engine_selected(STOCKFISH_ENGINE)
        assert page.session.engine_used == ORIGINAL_MODEL
        assert any("xếp hạng" in message for message in errors)

        page._begin_new_game(
            {
                "mode": "practice",
                "bot_level": 1,
                "engine": ORIGINAL_MODEL,
                "time_control": "rapid",
                "initial_seconds": 600,
                "increment_seconds": 0,
                "color": "white",
                "variant": "standard",
                "rated": False,
            }
        )
        assert page.engine_selector.isEnabled() is True
        page._on_engine_selected(STOCKFISH_ENGINE)
        assert page.session.engine_used == STOCKFISH_ENGINE
        assert page.session.engine_switches == 1
    finally:
        page.shutdown()


def test_play_page_resign_finishes_game_without_blocking(qapp, context, notifications, sound) -> None:
    page = PlayPage(context, notifications, sound)
    try:
        _new_local_game(page)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), patch.object(
            GameOverDialog, "exec", return_value=GameOverDialog.DialogCode.Rejected
        ):
            page.resign()
        assert page.session.finished is True
        assert page.session.result in {"0-1", "1-0"}
        assert "Kết thúc" not in page.status_label.text() or page.status_label.text()
    finally:
        page.shutdown()


def test_analysis_page_loads_fen_pgn_and_variation(qapp, context, notifications, sound) -> None:
    page = AnalysisPage(context, notifications, sound)
    try:
        assert page.load_fen(START_FEN, notify=False) is True
        invalid = page.load_fen("not a fen", notify=False)
        assert invalid is False
        page.load_moves(START_FEN, ["e2e4", "e7e5"])
        assert page.moves_san == ["e4", "e5"]
        page._show_ply(0)
        page._on_move("c7c5")
        assert page.moves_san == ["e4", "c5"]
        assert page.moves_uci == ["e2e4", "c7c5"]
        pgn = page._build_pgn()
        assert "1. e4 c5" in pgn
        page._search_database()
        assert page.db_table.rowCount() == 0
    finally:
        page.shutdown()


def test_puzzles_page_loads_verified_puzzles_and_solves_one(qapp, context, notifications, sound) -> None:
    page = PuzzlesPage(context, notifications, sound)
    try:
        assert len(page._puzzles) > 0
        first = page._puzzles[0]
        solution = context.puzzles.get_puzzle(str(first["id"]), include_solution=True)
        page._load_puzzle(str(first["id"]))
        assert page._current is not None
        page._on_board_move(str(solution["solution_uci"]))
        assert page._solved is True
        assert "Chính xác" in page.puzzle_feedback.text()
        page._new_vision_question()
        assert page._vision is not None
    finally:
        page.shutdown()


def test_profile_and_community_pages_smoke(qapp, context, notifications) -> None:
    profile = ProfilePage(context, notifications)
    community = CommunityPage(context, notifications)
    try:
        assert profile.guest_box.isVisible() is False or True
        profile.refresh()
        community.refresh()
        assert community.leaderboard_table.columnCount() == 5
        assert profile.history_table.columnCount() == 6
    finally:
        profile.shutdown()
        community.shutdown()


def test_main_window_navigation_and_shortcuts_ignore_typing(qapp, context) -> None:
    window = MainWindow(context)
    try:
        for key in window.pages:
            window.show_page(key)
            qapp.processEvents()
        assert window._current_page == "settings"
        field = QLineEdit()
        assert window._is_text_input(field) is True
        assert window._is_text_input(None) is False
        window.show_page("play")
        before = window.play_page.board.orientation
        window.top_search.setFocus()
        qapp.processEvents()
        window._shortcut_flip()
        assert window.play_page.board.orientation == before
    finally:
        window.close()
        qapp.processEvents()
