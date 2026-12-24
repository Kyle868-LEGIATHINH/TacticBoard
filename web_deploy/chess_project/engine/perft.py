"""Perft move-generation verification utilities."""

from __future__ import annotations

from .board import Board
from .move import move_to_uci


def perft(board: Board, depth: int) -> int:
    if depth <= 0:
        return 1
    if depth == 1:
        return len(board.legal_moves())
    nodes = 0
    for move in board.legal_moves():
        board.make_move(move)
        nodes += perft(board, depth - 1)
        board.unmake_move()
    return nodes


def perft_divide(board: Board, depth: int) -> dict[str, int]:
    result: dict[str, int] = {}
    for move in board.legal_moves():
        board.make_move(move)
        result[move_to_uci(move)] = perft(board, depth - 1)
        board.unmake_move()
    return result


__all__ = ["perft", "perft_divide"]
