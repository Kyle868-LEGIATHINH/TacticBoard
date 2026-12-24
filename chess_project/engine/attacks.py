"""Precomputed attack tables and fast bitboard sliding attacks."""

from __future__ import annotations

from .constants import (
    ALL_MASK,
    BISHOP,
    KING,
    KNIGHT,
    PAWN,
    QUEEN,
    ROOK,
    WHITE,
    BLACK,
    file_of,
    rank_of,
)

DIRECTIONS = (
    (0, 1),    # 0: north
    (0, -1),   # 1: south
    (1, 0),    # 2: east
    (-1, 0),   # 3: west
    (1, 1),    # 4: north-east
    (-1, 1),   # 5: north-west
    (1, -1),   # 6: south-east
    (-1, -1),  # 7: south-west
)
POSITIVE_DIRECTIONS = (True, False, True, False, True, True, False, False)


def _build_ray_tables() -> tuple[tuple[int, ...], ...]:
    tables: list[tuple[int, ...]] = []
    for square in range(64):
        file_index = file_of(square)
        rank_index = rank_of(square)
        rays: list[int] = []
        for delta_file, delta_rank in DIRECTIONS:
            ray = 0
            current_file = file_index + delta_file
            current_rank = rank_index + delta_rank
            while 0 <= current_file < 8 and 0 <= current_rank < 8:
                ray |= 1 << (current_rank * 8 + current_file)
                current_file += delta_file
                current_rank += delta_rank
            rays.append(ray)
        tables.append(tuple(rays))
    return tuple(tables)


def _build_leaper_table(offsets: tuple[tuple[int, int], ...]) -> tuple[int, ...]:
    table: list[int] = []
    for square in range(64):
        file_index = file_of(square)
        rank_index = rank_of(square)
        attacks = 0
        for delta_file, delta_rank in offsets:
            target_file = file_index + delta_file
            target_rank = rank_index + delta_rank
            if 0 <= target_file < 8 and 0 <= target_rank < 8:
                attacks |= 1 << (target_rank * 8 + target_file)
        table.append(attacks)
    return tuple(table)


def _build_pawn_attacks() -> tuple[tuple[int, ...], tuple[int, ...]]:
    white: list[int] = []
    black: list[int] = []
    for square in range(64):
        file_index = file_of(square)
        rank_index = rank_of(square)
        white_attacks = 0
        black_attacks = 0
        if rank_index < 7:
            if file_index > 0:
                white_attacks |= 1 << ((rank_index + 1) * 8 + file_index - 1)
            if file_index < 7:
                white_attacks |= 1 << ((rank_index + 1) * 8 + file_index + 1)
        if rank_index > 0:
            if file_index > 0:
                black_attacks |= 1 << ((rank_index - 1) * 8 + file_index - 1)
            if file_index < 7:
                black_attacks |= 1 << ((rank_index - 1) * 8 + file_index + 1)
        white.append(white_attacks)
        black.append(black_attacks)
    return tuple(white), tuple(black)


RAYS = _build_ray_tables()
KNIGHT_ATTACKS = _build_leaper_table(
    ((1, 2), (2, 1), (2, -1), (1, -2), (-1, -2), (-2, -1), (-2, 1), (-1, 2))
)
KING_ATTACKS = _build_leaper_table(
    ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (-1, 1), (1, -1), (-1, -1))
)
PAWN_ATTACKS = _build_pawn_attacks()


def _build_pawn_attackers() -> tuple[tuple[int, ...], tuple[int, ...]]:
    white = [0] * 64
    black = [0] * 64
    for square in range(64):
        # A white pawn attacks `square` from squares that are one rank below.
        for attacker_square in range(64):
            if PAWN_ATTACKS[WHITE][attacker_square] & (1 << square):
                white[square] |= 1 << attacker_square
            if PAWN_ATTACKS[BLACK][attacker_square] & (1 << square):
                black[square] |= 1 << attacker_square
    return tuple(white), tuple(black)


PAWN_ATTACKERS = _build_pawn_attackers()


def _sliding_attacks(square: int, occupancy: int, directions: tuple[int, ...]) -> int:
    attacks = 0
    rays = RAYS[square]
    for direction in directions:
        ray = rays[direction]
        blockers = occupancy & ray
        if blockers:
            if POSITIVE_DIRECTIONS[direction]:
                blocker_square = (blockers & -blockers).bit_length() - 1
            else:
                blocker_square = blockers.bit_length() - 1
            attacks |= ray ^ RAYS[blocker_square][direction]
        else:
            attacks |= ray
    return attacks


def rook_attacks(square: int, occupancy: int) -> int:
    return _sliding_attacks(square, occupancy, (0, 1, 2, 3))


def bishop_attacks(square: int, occupancy: int) -> int:
    return _sliding_attacks(square, occupancy, (4, 5, 6, 7))


def queen_attacks(square: int, occupancy: int) -> int:
    return _sliding_attacks(square, occupancy, (0, 1, 2, 3, 4, 5, 6, 7))


def sliding_attacks(piece_type: int, square: int, occupancy: int) -> int:
    if piece_type == ROOK:
        return rook_attacks(square, occupancy)
    if piece_type == BISHOP:
        return bishop_attacks(square, occupancy)
    if piece_type == QUEEN:
        return queen_attacks(square, occupancy)
    if piece_type == KNIGHT:
        return KNIGHT_ATTACKS[square]
    if piece_type == KING:
        return KING_ATTACKS[square]
    if piece_type == PAWN:
        return PAWN_ATTACKS[WHITE][square]
    return 0


def knight_attacks(square: int) -> int:
    return KNIGHT_ATTACKS[square]


__all__ = [
    "RAYS",
    "KNIGHT_ATTACKS",
    "KING_ATTACKS",
    "PAWN_ATTACKS",
    "PAWN_ATTACKERS",
    "rook_attacks",
    "bishop_attacks",
    "queen_attacks",
    "sliding_attacks",
    "knight_attacks",
]
