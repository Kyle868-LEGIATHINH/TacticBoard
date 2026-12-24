"""Tests for the custom board widget interaction and rendering state."""

from __future__ import annotations

from pathlib import Path

import pytest

from chess_project.desktop.widgets.board_widget import (
    BoardWidget,
    CLASSIFICATION_BADGES,
    index_to_square,
    parse_fen,
    piece_url,
    square_to_index,
)
from chess_project.desktop.widgets.utils import legal_moves_for_fen
from chess_project.engine.constants import START_FEN


def test_parse_fen_and_square_helpers() -> None:
    parsed = parse_fen(START_FEN)
    assert parsed["turn"] == "white"
    assert parsed["board"][square_to_index("e1")] == "K"
    assert parsed["board"][square_to_index("d8")] == "q"
    assert index_to_square(0) == "a1"
    assert index_to_square(63) == "h8"
    assert square_to_index("z9") == -1
    assert index_to_square(-1) == ""


def test_piece_url_points_to_original_assets() -> None:
    path = Path(piece_url("wP"))
    assert path.is_file()
    assert path.name == "wP.svg"
    assert "classic" in str(path)
    neon = Path(piece_url("bK", "neon"))
    assert neon.is_file()
    assert "neon" in str(neon)


def test_board_emits_legal_click_to_move(qapp) -> None:
    board = BoardWidget()
    board.resize(640, 640)
    board.set_position(START_FEN, legal_moves=legal_moves_for_fen(START_FEN))
    received: list[str] = []
    board.moveRequested.connect(received.append)

    board.click_square("e2")
    assert board.selected == "e2"
    board.click_square("e4")
    assert received == ["e2e4"]
    assert board.selected is None


def test_board_ignores_invalid_move(qapp) -> None:
    board = BoardWidget()
    board.resize(640, 640)
    board.set_position(START_FEN, legal_moves=legal_moves_for_fen(START_FEN))
    received: list[str] = []
    board.moveRequested.connect(received.append)

    board.click_square("e2")
    board.click_square("e5")
    assert received == []
    assert board.selected is None


def test_board_premove_signal_when_waiting(qapp) -> None:
    board = BoardWidget()
    board.resize(640, 640)
    board.set_position(START_FEN, legal_moves=legal_moves_for_fen(START_FEN))
    board.set_human_color("white")
    board.set_premove_enabled(True)
    board.set_position(
        "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1",
        legal_moves=legal_moves_for_fen("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"),
    )
    premoves: list[str] = []
    board.premoveRequested.connect(premoves.append)
    board.simulate_move("g1", "f3")
    assert premoves == ["g1f3"]


def test_board_auto_promotes_to_queen_when_enabled(qapp) -> None:
    fen = "4k3/6P1/8/8/8/8/8/4K3 w - - 0 1"
    board = BoardWidget()
    board.resize(640, 640)
    board.set_position(fen, legal_moves=legal_moves_for_fen(fen))
    board.set_auto_promote(True)
    received: list[str] = []
    board.moveRequested.connect(received.append)
    board.simulate_move("g7", "g8")
    assert received == ["g7g8q"]


def test_board_promotion_picker_without_auto(qapp) -> None:
    fen = "4k3/6P1/8/8/8/8/8/4K3 w - - 0 1"
    board = BoardWidget()
    board.resize(640, 640)
    board.set_position(fen, legal_moves=legal_moves_for_fen(fen))
    board.set_auto_promote(False)
    received: list[str] = []
    board.moveRequested.connect(received.append)
    board.simulate_move("g7", "g8")
    assert received == []
    assert board._promotion_context is not None
    board._choose_promotion("n")
    assert received == ["g7g8n"]


def test_hint_steps_and_annotations(qapp) -> None:
    board = BoardWidget()
    board.resize(640, 640)
    board.set_position(START_FEN)
    board.set_hint_piece("e2")
    assert board._hint_piece == "e2"
    assert board._hint is None
    board.set_hint({"from": "e2", "to": "e4"})
    assert board._hint == {"from": "e2", "to": "e4"}
    assert board._hint_piece is None
    board.clear_hint()
    assert board._hint is None
    board.set_arrows([{"from": "g1", "to": "f3", "color": "#7ee787"}])
    board.set_classification("e4", "Blunder")
    assert board._arrows[0]["from"] == "g1"
    assert board._classifications["e4"] == "Blunder"
    assert "Blunder" in CLASSIFICATION_BADGES


def test_slam_and_reaction_do_not_crash(qapp) -> None:
    board = BoardWidget()
    board.resize(640, 640)
    board.set_position(START_FEN)
    board.slam()
    assert board._slam_progress > 0
    board.set_reaction("👍", "e4")
    assert board._reaction == {"symbol": "👍", "square": "e4"}
    board.grab()
    board._clear_reaction()
    assert board._reaction is None


def test_orientation_flip_changes_square_geometry(qapp) -> None:
    board = BoardWidget()
    board.resize(640, 640)
    board.set_position(START_FEN)
    white_a1 = board.square_rect("a1")
    board.flip()
    assert board.orientation == "black"
    black_a1 = board.square_rect("a1")
    assert white_a1 != black_a1
    assert board.square_at(board.square_rect("h8").center()) == "h8"
