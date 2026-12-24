"""Deterministic Zobrist hash keys."""

from __future__ import annotations

import random

_RNG = random.Random(0x4E454F4E)
PIECE_KEYS = tuple(tuple(_RNG.getrandbits(64) for _ in range(64)) for _ in range(12))
SIDE_KEY = _RNG.getrandbits(64)
CASTLE_KEYS = tuple(tuple(_RNG.getrandbits(64) for _ in range(64)) for _ in range(4))
EP_KEYS = tuple(_RNG.getrandbits(64) for _ in range(8))

__all__ = ["PIECE_KEYS", "SIDE_KEY", "CASTLE_KEYS", "EP_KEYS"]
