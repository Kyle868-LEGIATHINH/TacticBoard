"""Compact move encoding and decoding helpers."""

from __future__ import annotations

from .constants import (
    MOVE_CAPTURE,
    MOVE_CASTLE,
    MOVE_DOUBLE,
    MOVE_EP,
    PIECE_LETTERS,
    file_of,
    rank_of,
    square_name,
)

FROM_MASK = 0x3F
TO_SHIFT = 6
PROMO_SHIFT = 12
PROMO_MASK = 0x7
FLAG_SHIFT = 15


def encode_move(from_square: int, to_square: int, promo: int = 0, flags: int = 0) -> int:
    return from_square | (to_square << TO_SHIFT) | (promo << PROMO_SHIFT) | flags


def move_from(move: int) -> int:
    return move & FROM_MASK


def move_to(move: int) -> int:
    return (move >> TO_SHIFT) & FROM_MASK


def move_promo(move: int) -> int:
    return (move >> PROMO_SHIFT) & PROMO_MASK


def move_flags(move: int) -> int:
    return move & ~0x7FFF


def is_capture(move: int) -> bool:
    return bool(move & MOVE_CAPTURE)


def is_ep(move: int) -> bool:
    return bool(move & MOVE_EP)


def is_castle(move: int) -> bool:
    return bool(move & MOVE_CASTLE)


def is_double(move: int) -> bool:
    return bool(move & MOVE_DOUBLE)


def is_promotion(move: int) -> bool:
    return move_promo(move) != 0


def move_to_uci(move: int) -> str:
    text = square_name(move_from(move)) + square_name(move_to(move))
    promo = move_promo(move)
    if promo:
        text += PIECE_LETTERS[promo].lower()
    return text


def move_to_text(move: int) -> str:
    return move_to_uci(move)


def move_from_uci(uci: str) -> tuple[int, int, int]:
    uci = uci.strip().lower()
    if len(uci) < 4:
        raise ValueError(f"Invalid UCI move: {uci!r}")
    files = "abcdefgh"
    ranks = "12345678"
    if uci[0] not in files or uci[2] not in files or uci[1] not in ranks or uci[3] not in ranks:
        raise ValueError(f"Invalid UCI move: {uci!r}")
    from_square = ranks.index(uci[1]) * 8 + files.index(uci[0])
    to_square = ranks.index(uci[3]) * 8 + files.index(uci[2])
    promo = 0
    if len(uci) >= 5:
        promo = {"n": 1, "b": 2, "r": 3, "q": 4}.get(uci[4], 0)
    return from_square, to_square, promo


__all__ = [
    "encode_move",
    "move_from",
    "move_to",
    "move_promo",
    "move_flags",
    "is_capture",
    "is_ep",
    "is_castle",
    "is_double",
    "is_promotion",
    "move_to_uci",
    "move_to_text",
    "move_from_uci",
]
