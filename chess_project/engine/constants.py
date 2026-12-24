"""Shared constants and square helpers for the chess engine."""

from __future__ import annotations

WHITE = 0
BLACK = 1

PAWN = 0
KNIGHT = 1
BISHOP = 2
ROOK = 3
QUEEN = 4
KING = 5

PIECE_TYPES = (PAWN, KNIGHT, BISHOP, ROOK, QUEEN, KING)
PROMO_PIECES = (KNIGHT, BISHOP, ROOK, QUEEN)

PIECE_LETTERS = "PNBRQK"
PIECE_CHARS = {
    (WHITE, PAWN): "P",
    (WHITE, KNIGHT): "N",
    (WHITE, BISHOP): "B",
    (WHITE, ROOK): "R",
    (WHITE, QUEEN): "Q",
    (WHITE, KING): "K",
    (BLACK, PAWN): "p",
    (BLACK, KNIGHT): "n",
    (BLACK, BISHOP): "b",
    (BLACK, ROOK): "r",
    (BLACK, QUEEN): "q",
    (BLACK, KING): "k",
}
CHAR_TO_PIECE = {
    char: color * 6 + ptype
    for (color, ptype), char in PIECE_CHARS.items()
}

UNICODE_PIECES = {
    (WHITE, PAWN): "♙",
    (WHITE, KNIGHT): "♘",
    (WHITE, BISHOP): "♗",
    (WHITE, ROOK): "♖",
    (WHITE, QUEEN): "♕",
    (WHITE, KING): "♔",
    (BLACK, PAWN): "♟",
    (BLACK, KNIGHT): "♞",
    (BLACK, BISHOP): "♝",
    (BLACK, ROOK): "♜",
    (BLACK, QUEEN): "♛",
    (BLACK, KING): "♚",
}

ALL_MASK = (1 << 64) - 1
FILE_A_MASK = 0x0101010101010101
FILE_H_MASK = FILE_A_MASK << 7
RANK_1_MASK = 0xFF
RANK_2_MASK = RANK_1_MASK << 8
RANK_3_MASK = RANK_1_MASK << 16
RANK_4_MASK = RANK_1_MASK << 24
RANK_5_MASK = RANK_1_MASK << 32
RANK_6_MASK = RANK_1_MASK << 40
RANK_7_MASK = RANK_1_MASK << 48
RANK_8_MASK = RANK_1_MASK << 56
FILE_MASKS = tuple(FILE_A_MASK << file_index for file_index in range(8))
RANK_MASKS = tuple(RANK_1_MASK << (rank_index * 8) for rank_index in range(8))

START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

# Castling-right indices: 0=white king-side, 1=white queen-side,
# 2=black king-side, 3=black queen-side.
CASTLE_WK = 0
CASTLE_WQ = 1
CASTLE_BK = 2
CASTLE_BQ = 3

# Move flag bits. Promotion piece is stored in bits 12..14.
MOVE_CAPTURE = 1 << 15
MOVE_EP = 1 << 16
MOVE_CASTLE = 1 << 17
MOVE_DOUBLE = 1 << 18


def make_square(file_index: int, rank_index: int) -> int:
    return rank_index * 8 + file_index


def file_of(square: int) -> int:
    return square & 7


def rank_of(square: int) -> int:
    return square >> 3


def square_name(square: int) -> str:
    return "abcdefgh"[file_of(square)] + str(rank_of(square) + 1)


def parse_square(name: str) -> int:
    if len(name) != 2:
        raise ValueError(f"Invalid square: {name!r}")
    file_index = "abcdefgh".find(name[0].lower())
    rank_index = "12345678".find(name[1])
    if file_index < 0 or rank_index < 0:
        raise ValueError(f"Invalid square: {name!r}")
    return make_square(file_index, rank_index)


def piece_color(piece_index: int) -> int:
    return WHITE if piece_index < 6 else BLACK


def piece_type(piece_index: int) -> int:
    return piece_index % 6


def piece_index(color: int, piece_type_value: int) -> int:
    return color * 6 + piece_type_value
