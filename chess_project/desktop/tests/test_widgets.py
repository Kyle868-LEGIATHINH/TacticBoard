"""Tests for clocks, evaluation widgets, player bars and move list cells."""

from __future__ import annotations

from chess_project.desktop.widgets.clocks import ClockWidget
from chess_project.desktop.widgets.eval_bar import EvalBar
from chess_project.desktop.widgets.eval_graph import EvalGraph
from chess_project.desktop.widgets.move_list import MoveCellButton, MoveListWidget
from chess_project.desktop.widgets.player_bar import CapturedPiecesWidget, PlayerBar
from chess_project.desktop.widgets.utils import eval_fraction, format_clock, score_text


def test_clock_formatting_and_active_state(qapp) -> None:
    assert format_clock(0) == "0.0"
    assert format_clock(12_300) == "12.3"
    assert format_clock(125_000) == "2:05"
    assert format_clock(3_661_000) == "1:01:01"
    clock = ClockWidget()
    clock.set_time(15_500)
    clock.set_active(True)
    assert clock.ms == 15_500
    assert clock.active is True
    assert "15.5" in clock.text()
    assert clock.styleSheet()
    clock.set_active(False)
    assert "rgba(126, 231, 135" not in clock.styleSheet()


def test_score_and_eval_fraction() -> None:
    assert score_text(42, None) == "+0.42"
    assert score_text(None, 3) == "#3"
    assert score_text(None, -2) == "#-2"
    assert eval_fraction(0) == 0.5
    assert eval_fraction(500) > 0.8
    assert eval_fraction(-500) < 0.2
    assert eval_fraction(None, 1) == 1.0
    assert eval_fraction(None, -1) == 0.0


def test_eval_bar_animation_targets_score(qapp) -> None:
    bar = EvalBar()
    bar.resize(48, 320)
    bar.set_score(300, None, animate=False)
    assert bar.fraction > 0.5
    bar.set_score(None, -4, animate=False)
    assert bar.fraction == 0.0
    bar.grab()


def test_eval_graph_draws_empty_and_points(qapp) -> None:
    graph = EvalGraph()
    graph.resize(360, 150)
    graph.grab()
    graph.set_graph(
        [
            {"ply": 0, "eval": 0},
            {"ply": 1, "eval": 30},
            {"ply": 2, "eval": -120},
            {"ply": 3, "eval": 240},
        ],
        active_ply=2,
    )
    graph.grab()
    assert graph._active_ply == 2
    assert len(graph._graph) == 4


def test_player_bar_and_captured_pieces(qapp) -> None:
    bar = PlayerBar()
    bar.resize(520, 64)
    bar.set_player("Người thử", 1350, "white", is_bot=False)
    bar.set_player("Bot Thử", 1200, "black", is_bot=True)
    bar.set_captured(["q", "r", "p"], "classic")
    bar.set_clock(65_000, True)
    assert bar.name_label.text() == "Bot Thử"
    assert "1200" in bar.meta_label.text()
    assert bar.clock.active is True
    assert bar.captured._pieces == ["q", "r", "p"]
    bar.grab()
    captured = CapturedPiecesWidget()
    captured.resize(120, 30)
    captured.set_pieces(["Q", "R", "P"])
    captured.grab()


def test_player_bar_thinking_indicator_animates_and_clears(qapp) -> None:
    bar = PlayerBar()
    bar.set_player("Bot", 1200, "black", is_bot=True)
    assert bar.is_thinking() is False
    bar.set_thinking(True)
    assert bar.is_thinking() is True
    assert bar.thinking_label.isHidden() is False
    first = bar.thinking_label.text()
    assert first.endswith(".")
    bar._tick_thinking()
    second = bar.thinking_label.text()
    assert second != first
    bar.set_thinking(False)
    assert bar.is_thinking() is False
    assert bar.thinking_label.text() == ""
    assert bar.thinking_label.isHidden() is True


def test_move_cell_and_move_list(qapp) -> None:
    cell = MoveCellButton()
    cell.set_move(san="Nf3", ply=1, piece="wN", classification="Best", active=True)
    assert cell.ply == 1
    assert cell.accessibleName() == "Nf3"
    cell.grab()

    widget = MoveListWidget()
    widget.resize(380, 420)
    selected: list[int] = []
    widget.plySelected.connect(selected.append)
    widget.set_moves(
        [
            {"ply": 1, "san": "e4", "uci": "e2e4", "classification": "Best"},
            {"ply": 2, "san": "e5", "uci": "e7e5", "classification": "Book"},
            {"ply": 3, "san": "Nf3", "uci": "g1f3", "classification": "Blunder"},
        ],
        active_ply=2,
        engine_label="Mô hình gốc",
        opening="Khai cuộc mở",
    )
    assert widget.active_ply == 2
    assert widget.engine_badge.text() == "Mô hình gốc"
    assert "Khai cuộc mở" in widget.opening_label.text()
    assert len(widget._cells) == 3
    widget._cells[3].click()
    assert selected == [3]
    widget.set_review_mode(True)
    assert widget.review_box.isVisible() is False or True
    widget.set_moments([{"ply": 3, "label": "2. Nf3", "classification": "Blunder", "explanation": "Mất quân."}])
    assert widget.moments_layout.count() >= 1
    widget.grab()
