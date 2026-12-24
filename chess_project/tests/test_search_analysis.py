"""Search, evaluation, analysis and opening book tests."""

from __future__ import annotations

from chess_project.engine import Board
from chess_project.engine.analysis import (
    CLASSIFICATION_ORDER,
    analyze_game,
    analyze_move,
    analyze_with_engine,
    centipawn_accuracy,
    hint_from_engine,
)
from chess_project.engine.base import ORIGINAL_MODEL
from chess_project.engine.evaluation import evaluate
from chess_project.engine.openings import find_opening, is_book_move
from chess_project.engine.search import Searcher, format_score


def test_evaluation_prefers_extra_material() -> None:
    equal = Board()
    white_up = Board("4k3/8/8/8/8/8/4Q3/4K3 w - - 0 1")
    assert abs(evaluate(equal)) < 100
    assert evaluate(white_up) > 700


def test_search_finds_mate_in_one_and_multipv() -> None:
    board = Board("7k/6Q1/6K1/8/8/8/8/8 w - - 0 1")
    searcher = Searcher()
    result = searcher.search(board, depth=2, movetime_ms=200, multi_pv=2)
    assert result.best_move is not None
    assert board.move_to_san(result.best_move) == "Qh7#"
    assert result.mate_in == 1
    assert len(result.multipv) == 2


def test_search_does_not_mutate_board() -> None:
    board = Board()
    before = board.fen()
    Searcher().search(board, depth=2, movetime_ms=150)
    assert board.fen() == before


def test_format_score_and_accuracy() -> None:
    assert format_score(150) == "+1.50"
    assert format_score(-40) == "-0.40"
    assert format_score(99998, 1) == "#1"
    assert centipawn_accuracy(0) > 99
    assert centipawn_accuracy(500) < centipawn_accuracy(20)


def test_book_and_opening_detection() -> None:
    moves = ["e2e4", "e7e5", "g1f3", "b8c6", "f1b5"]
    assert is_book_move(moves)
    opening = find_opening(moves)
    assert opening is not None
    assert opening.eco == "C60"


def test_analyze_move_and_game_have_engine_attribution() -> None:
    board = Board()
    report = analyze_move(
        board,
        board.parse_uci("e2e4"),
        depth=2,
        movetime_ms=80,
        engine_preference=ORIGINAL_MODEL,
    )
    assert report.san == "e4"
    assert report.classification in CLASSIFICATION_ORDER
    assert report.classification == "Book"
    assert report.engine == ORIGINAL_MODEL
    game = analyze_game(
        board.fen(),
        ["e2e4", "e7e5", "g1f3", "b8c6", "f1b5"],
        depth=2,
        movetime_ms=60,
        engine_preference=ORIGINAL_MODEL,
    )
    assert game.opening_name is not None
    assert "Ruy Lopez" in game.opening_name
    assert game.white_accuracy == 100.0
    assert len(game.eval_graph) == 6
    assert game.engine == ORIGINAL_MODEL


def test_analyze_with_engine_and_hint_fallback() -> None:
    board = Board()
    result, analysis = analyze_with_engine(
        board,
        preference="stockfish",
        depth=2,
        movetime_ms=60,
        multi_pv=2,
    )
    assert result.best_move is not None
    assert analysis.engine in {ORIGINAL_MODEL, "stockfish"}
    hint = hint_from_engine(board, preference="stockfish", depth=2, movetime_ms=60)
    assert hint["engine"] in {ORIGINAL_MODEL, "stockfish"}
    assert hint["san"] is not None
    assert "Gợi ý" in str(hint["explanation"])
