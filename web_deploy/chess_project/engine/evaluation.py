"""Tapered evaluation: material, piece-square tables, pawns, king safety, mobility."""

from __future__ import annotations

from .attacks import bishop_attacks, knight_attacks, queen_attacks, rook_attacks
from .board import Board
from .constants import (
    BISHOP,
    BLACK,
    FILE_A_MASK,
    FILE_H_MASK,
    KING,
    KNIGHT,
    PAWN,
    QUEEN,
    ROOK,
    WHITE,
    file_of,
    rank_of,
    square_name,
)

INF = 10**9
MATE_SCORE = 100_000
MATE_THRESHOLD = MATE_SCORE - 1_000

PIECE_VALUES = (100, 320, 330, 500, 900, 0)
PHASE_WEIGHTS = (0, 1, 1, 2, 4, 0)

# Piece-square tables are written from White's point of view, rank 8 to rank 1.
_MG_PAWN = (
     0,   0,   0,   0,   0,   0,   0,   0,
    50,  50,  50,  50,  50,  50,  50,  50,
    10,  10,  20,  30,  30,  20,  10,  10,
     5,   5,  10,  25,  25,  10,   5,   5,
     0,   0,   0,  20,  20,   0,   0,   0,
     5,  -5, -10,   0,   0, -10,  -5,   5,
     5,  10,  10, -20, -20,  10,  10,   5,
     0,   0,   0,   0,   0,   0,   0,   0,
)
_EG_PAWN = (
     0,   0,   0,   0,   0,   0,   0,   0,
    90,  90,  90,  90,  90,  90,  90,  90,
    55,  55,  55,  55,  55,  55,  55,  55,
    30,  30,  30,  30,  30,  30,  30,  30,
    15,  15,  15,  15,  15,  15,  15,  15,
     5,   5,   5,   5,   5,   5,   5,   5,
     0,   0,   0,   0,   0,   0,   0,   0,
     0,   0,   0,   0,   0,   0,   0,   0,
)
_MG_KNIGHT = (
   -50, -40, -30, -30, -30, -30, -40, -50,
   -40, -20,   0,   0,   0,   0, -20, -40,
   -30,   0,  10,  15,  15,  10,   0, -30,
   -30,   5,  15,  20,  20,  15,   5, -30,
   -30,   0,  15,  20,  20,  15,   0, -30,
   -30,   5,  10,  15,  15,  10,   5, -30,
   -40, -20,   0,   5,   5,   0, -20, -40,
   -50, -40, -30, -30, -30, -30, -40, -50,
)
_EG_KNIGHT = tuple(value // 2 for value in _MG_KNIGHT)
_MG_BISHOP = (
   -20, -10, -10, -10, -10, -10, -10, -20,
   -10,   0,   0,   0,   0,   0,   0, -10,
   -10,   0,   5,  10,  10,   5,   0, -10,
   -10,   5,   5,  10,  10,   5,   5, -10,
   -10,   0,  10,  10,  10,  10,   0, -10,
   -10,  10,  10,  10,  10,  10,  10, -10,
   -10,   5,   0,   0,   0,   0,   5, -10,
   -20, -10, -10, -10, -10, -10, -10, -20,
)
_EG_BISHOP = tuple(value // 2 for value in _MG_BISHOP)
_MG_ROOK = (
     0,   0,   0,   0,   0,   0,   0,   0,
     5,  10,  10,  10,  10,  10,  10,   5,
    -5,   0,   0,   0,   0,   0,   0,  -5,
    -5,   0,   0,   0,   0,   0,   0,  -5,
    -5,   0,   0,   0,   0,   0,   0,  -5,
    -5,   0,   0,   0,   0,   0,   0,  -5,
    -5,   0,   0,   0,   0,   0,   0,  -5,
     0,   0,   0,   5,   5,   0,   0,   0,
)
_EG_ROOK = tuple(value // 2 for value in _MG_ROOK)
_MG_QUEEN = (
   -20, -10, -10,  -5,  -5, -10, -10, -20,
   -10,   0,   0,   0,   0,   0,   0, -10,
   -10,   0,   5,   5,   5,   5,   0, -10,
    -5,   0,   5,   5,   5,   5,   0,  -5,
     0,   0,   5,   5,   5,   5,   0,  -5,
   -10,   5,   5,   5,   5,   5,   0, -10,
   -10,   0,   5,   0,   0,   0,   0, -10,
   -20, -10, -10,  -5,  -5, -10, -10, -20,
)
_EG_QUEEN = tuple(value // 2 for value in _MG_QUEEN)
_MG_KING = (
   -30, -40, -40, -50, -50, -40, -40, -30,
   -30, -40, -40, -50, -50, -40, -40, -30,
   -30, -40, -40, -50, -50, -40, -40, -30,
   -30, -40, -40, -50, -50, -40, -40, -30,
   -20, -30, -30, -40, -40, -30, -30, -20,
   -10, -20, -20, -20, -20, -20, -20, -10,
    20,  20,   0,   0,   0,   0,  20,  20,
    20,  30,  10,   0,   0,  10,  30,  20,
)
_EG_KING = (
   -50, -40, -30, -20, -20, -30, -40, -50,
   -30, -20, -10,   0,   0, -10, -20, -30,
   -30, -10,  20,  30,  30,  20, -10, -30,
   -30, -10,  30,  40,  40,  30, -10, -30,
   -30, -10,  30,  40,  40,  30, -10, -30,
   -30, -10,  20,  30,  30,  20, -10, -30,
   -30, -30,   0,   0,   0,   0, -30, -30,
   -50, -30, -30, -30, -30, -30, -30, -50,
)
MG_TABLES = (_MG_PAWN, _MG_KNIGHT, _MG_BISHOP, _MG_ROOK, _MG_QUEEN, _MG_KING)
EG_TABLES = (_EG_PAWN, _EG_KNIGHT, _EG_BISHOP, _EG_ROOK, _EG_QUEEN, _EG_KING)


def _square_rank_from_white(square: int, color: int) -> int:
    return rank_of(square) if color == WHITE else 7 - rank_of(square)


def _table_value(table: tuple[int, ...], square: int, color: int) -> int:
    file_index = file_of(square)
    rank_from_white = _square_rank_from_white(square, color)
    index = (7 - rank_from_white) * 8 + file_index
    return table[index]


def game_phase(board: Board) -> int:
    phase = 0
    for piece in range(12):
        phase += board.bitboards[piece].bit_count() * PHASE_WEIGHTS[piece % 6]
    return min(24, phase)


def _pawn_structure(board: Board, color: int) -> tuple[int, int]:
    mg = 0
    eg = 0
    pawns = board.bitboards[color * 6 + PAWN]
    own_files = [0] * 8
    enemy_pawns = board.bitboards[(color ^ 1) * 6 + PAWN]
    enemy_files = [0] * 8
    for file_index in range(8):
        own_files[file_index] = (pawns & (0x0101010101010101 << file_index)).bit_count()
        enemy_files[file_index] = (enemy_pawns & (0x0101010101010101 << file_index)).bit_count()
    bits = pawns
    while bits:
        least = bits & -bits
        square = least.bit_length() - 1
        bits ^= least
        file_index = file_of(square)
        rank_from_white = _square_rank_from_white(square, color)
        if own_files[file_index] > 1:
            mg -= 12
            eg -= 18
        adjacent = 0
        if file_index > 0:
            adjacent |= own_files[file_index - 1]
        if file_index < 7:
            adjacent |= own_files[file_index + 1]
        if adjacent == 0:
            mg -= 15
            eg -= 22
        left_open = file_index == 0 or enemy_files[file_index - 1] == 0
        right_open = file_index == 7 or enemy_files[file_index + 1] == 0
        if enemy_files[file_index] == 0 and left_open and right_open:
            mg += 12
            eg += 20
        if enemy_files[file_index] == 0 and (left_open or right_open):
            mg += 6
            eg += 10
        # Passed pawn: no enemy pawn ahead on same or adjacent files.
        passed = True
        for check_file in range(max(0, file_index - 1), min(8, file_index + 2)):
            enemy_file_pawns = enemy_pawns & (0x0101010101010101 << check_file)
            if color == WHITE:
                ahead = enemy_file_pawns >> ((rank_of(square) + 1) * 8)
            else:
                ahead = enemy_file_pawns & ((1 << ((rank_of(square)) * 8)) - 1)
            if ahead:
                passed = False
                break
        if passed:
            bonus = 10 + rank_from_white * 12
            mg += bonus
            eg += bonus * 2
    return mg, eg


def _king_safety(board: Board, color: int) -> int:
    king_square = board.king_square[color]
    if king_square < 0:
        return 0
    king_file = file_of(king_square)
    king_rank = rank_of(king_square)
    own_pawns = board.bitboards[color * 6 + PAWN]
    shield = 0
    direction = 1 if color == WHITE else -1
    for file_index in range(max(0, king_file - 1), min(8, king_file + 2)):
        for distance in (1, 2):
            check_rank = king_rank + direction * distance
            if 0 <= check_rank < 8:
                if own_pawns & (1 << (check_rank * 8 + file_index)):
                    shield += 12 if distance == 1 else 6
                    break
        if own_pawns & (1 << (king_rank * 8 + file_index)):
            shield += 4
    # Open file next to king is a danger.
    enemy_rooks_queens = board.bitboards[(color ^ 1) * 6 + ROOK] | board.bitboards[(color ^ 1) * 6 + QUEEN]
    open_file_penalty = 0
    if enemy_rooks_queens & (0x0101010101010101 << king_file):
        open_file_penalty = 18
    return shield - open_file_penalty


def _mobility(board: Board, color: int) -> int:
    occ = board.occupancy
    score = 0
    knights = board.bitboards[color * 6 + KNIGHT]
    bishops = board.bitboards[color * 6 + BISHOP]
    rooks = board.bitboards[color * 6 + ROOK]
    queens = board.bitboards[color * 6 + QUEEN]
    bits = knights
    while bits:
        least = bits & -bits
        square = least.bit_length() - 1
        bits ^= least
        score += (knight_attacks(square) & ~board.color_occ[color]).bit_count() * 4
    bits = bishops
    while bits:
        least = bits & -bits
        square = least.bit_length() - 1
        bits ^= least
        score += (bishop_attacks(square, occ) & ~board.color_occ[color]).bit_count() * 4
    bits = rooks
    while bits:
        least = bits & -bits
        square = least.bit_length() - 1
        bits ^= least
        score += (rook_attacks(square, occ) & ~board.color_occ[color]).bit_count() * 2
    bits = queens
    while bits:
        least = bits & -bits
        square = least.bit_length() - 1
        bits ^= least
        score += (queen_attacks(square, occ) & ~board.color_occ[color]).bit_count() * 1
    return score


def evaluate(board: Board) -> int:
    """Return static evaluation in centipawns from White's perspective."""
    if board.is_insufficient_material():
        return 0
    mg_score = 0
    eg_score = 0
    phase = game_phase(board)
    for color in (WHITE, BLACK):
        sign = 1 if color == WHITE else -1
        for ptype in range(6):
            piece = color * 6 + ptype
            bits = board.bitboards[piece]
            while bits:
                least = bits & -bits
                square = least.bit_length() - 1
                bits ^= least
                mg_score += sign * (
                    PIECE_VALUES[ptype]
                    + _table_value(MG_TABLES[ptype], square, color)
                )
                eg_score += sign * (
                    PIECE_VALUES[ptype]
                    + _table_value(EG_TABLES[ptype], square, color)
                )
        pawn_mg, pawn_eg = _pawn_structure(board, color)
        mg_score += sign * pawn_mg
        eg_score += sign * pawn_eg
        mg_score += sign * _king_safety(board, color)
        mobility = _mobility(board, color)
        mg_score += sign * mobility
        eg_score += sign * (mobility // 2)

    # Bishop pair bonus.
    for color in (WHITE, BLACK):
        bishops = board.bitboards[color * 6 + BISHOP]
        if bishops.bit_count() >= 2:
            sign = 1 if color == WHITE else -1
            mg_score += sign * 25
            eg_score += sign * 40

    # Rook on open/semi-open file and connected rooks.
    for color in (WHITE, BLACK):
        sign = 1 if color == WHITE else -1
        own_pawns = board.bitboards[color * 6 + PAWN]
        enemy_pawns = board.bitboards[(color ^ 1) * 6 + PAWN]
        rooks = board.bitboards[color * 6 + ROOK]
        bits = rooks
        while bits:
            least = bits & -bits
            square = least.bit_length() - 1
            bits ^= least
            file_mask = 0x0101010101010101 << file_of(square)
            if not (file_mask & own_pawns):
                mg_score += sign * (8 if not (file_mask & enemy_pawns) else 4)
                eg_score += sign * (12 if not (file_mask & enemy_pawns) else 6)
        if rooks.bit_count() >= 2:
            mg_score += sign * 12
            eg_score += sign * 18

    phase = max(0, min(24, phase))
    score = (mg_score * phase + eg_score * (24 - phase)) // 24
    # Small tempo bonus.
    score += 10 if board.turn == WHITE else -10
    return score


__all__ = [
    "INF",
    "MATE_SCORE",
    "MATE_THRESHOLD",
    "PIECE_VALUES",
    "evaluate",
    "game_phase",
]
