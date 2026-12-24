"""Terminal UI helper and command tests."""

from __future__ import annotations

from chess_project.engine import Board
from chess_project.ui.commands import help_text, parse_command
from chess_project.ui.terminal import THEMES, board_lines, format_clock, move_list_text


def test_command_parser_and_help() -> None:
    parsed = parse_command("  NEW bot 3 white stockfish rapid  ")
    assert parsed.name == "new"
    assert parsed.args == ["bot", "3", "white", "stockfish", "rapid"]
    text = help_text()
    assert "hint" in text and "engine" in text


def test_terminal_board_rendering_and_helpers() -> None:
    board = Board()
    lines = board_lines(board, selected=12, targets={28, 20}, last_move=(12, 28), hint_from=12, hint_to=28)
    rendered = "\n".join(lines)
    assert "♔" in rendered and "♟" in rendered
    assert "[" in rendered
    assert "Gợi ý: e2 ↑ e4" in rendered
    flipped = "\n".join(board_lines(board, flipped=True))
    assert flipped.splitlines()[0].startswith("1")
    assert format_clock(65_000) == "1:05"
    assert "1. e4 e5" in move_list_text(["e4", "e5", "Nf3"])
    assert set(THEMES) >= {"neon", "amber", "ice", "magenta"}


def test_app_instantiates_without_running() -> None:
    from chess_project.ui.app import NeonChessApp
    app = NeonChessApp(db_path=":memory:")
    assert app.pending_engine in {"stockfish", "original"}
    assert app.title == "NEON CHESS // TERMINAL"


def test_board_click_selection_and_shortcut_guard() -> None:
    import asyncio

    from textual.widgets import Input

    from chess_project.ui.app import NeonChessApp

    async def scenario() -> None:
        app = NeonChessApp(db_path=":memory:")
        async with app.run_test() as pilot:
            app._start_game(mode="friend", engine_name="original")
            assert app.session is not None
            e2 = 12
            app._handle_board_click(e2)
            assert app.selected_square == e2
            assert 28 in app.legal_targets
            app._handle_board_click(28)
            assert app.session.history_uci == ["e2e4"]
            command_input = app.query_one("#command", Input)
            app.set_focus(command_input)
            await pilot.pause()
            assert app.check_action("hint", ()) is False
            assert app.check_action("flip", ()) is False

    asyncio.run(scenario())
