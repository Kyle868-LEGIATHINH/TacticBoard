"""Perft verification for standard positions."""

from __future__ import annotations

import pytest

from chess_project.engine import Board, perft
from chess_project.engine.constants import START_FEN

KIWIPETE = "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1"


@pytest.mark.parametrize(
    ("depth", "expected"),
    [(1, 20), (2, 400), (3, 8902), (4, 197281), (5, 4865609)],
)
def test_start_position_perft(depth: int, expected: int) -> None:
    assert perft(Board(START_FEN), depth) == expected


@pytest.mark.parametrize(("depth", "expected"), [(1, 48), (2, 2039), (3, 97862)])
def test_kiwipete_perft(depth: int, expected: int) -> None:
    assert perft(Board(KIWIPETE), depth) == expected


def test_perft_does_not_mutate_board() -> None:
    board = Board(KIWIPETE)
    before = board.fen()
    perft(board, 2)
    assert board.fen() == before
