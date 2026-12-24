"""Complete chess rules on a 64-bit board with incremental Zobrist hashing."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .attacks import (
    KING_ATTACKS,
    KNIGHT_ATTACKS,
    PAWN_ATTACKERS,
    PAWN_ATTACKS,
    bishop_attacks,
    queen_attacks,
    rook_attacks,
)
from .constants import (
    ALL_MASK,
    BISHOP,
    BLACK,
    CASTLE_BK,
    CASTLE_BQ,
    CASTLE_WK,
    CASTLE_WQ,
    CHAR_TO_PIECE,
    FILE_A_MASK,
    FILE_H_MASK,
    KING,
    KNIGHT,
    MOVE_CAPTURE,
    MOVE_CASTLE,
    MOVE_DOUBLE,
    MOVE_EP,
    PAWN,
    PIECE_CHARS,
    PIECE_LETTERS,
    PROMO_PIECES,
    QUEEN,
    RANK_1_MASK,
    RANK_3_MASK,
    RANK_6_MASK,
    RANK_8_MASK,
    ROOK,
    START_FEN,
    UNICODE_PIECES,
    WHITE,
    file_of,
    make_square,
    parse_square,
    piece_color,
    piece_index,
    piece_type,
    rank_of,
    square_name,
)
from .move import (
    encode_move,
    move_flags,
    move_from,
    move_from_uci,
    move_promo,
    move_to,
    move_to_uci,
)
from .zobrist import CASTLE_KEYS, EP_KEYS, PIECE_KEYS, SIDE_KEY


@dataclass(slots=True)
class _HistoryEntry:
    move: int
    moved_piece: int
    captured_piece: int
    captured_square: int
    rook_from: int
    rook_to: int
    old_castling: tuple[int, int, int, int]
    old_ep: int
    old_halfmove: int
    old_fullmove: int
    old_hash: int


class Board:
    """Mutable chess board supporting standard chess and Chess960."""

    def __init__(self, fen: str = START_FEN, chess960: bool | None = None) -> None:
        self.squares: list[int] = [-1] * 64
        self.bitboards: list[int] = [0] * 12
        self.color_occ: list[int] = [0, 0]
        self.occupancy: int = 0
        self.turn: int = WHITE
        self.castling: list[int] = [-1, -1, -1, -1]
        self.ep_square: int = -1
        self.halfmove_clock: int = 0
        self.fullmove_number: int = 1
        self.king_square: list[int] = [-1, -1]
        self.hash_key: int = 0
        self.history: list[_HistoryEntry] = []
        self._null_history: list[tuple[int, int, int, int, int]] = []
        self.position_history: list[int] = []
        self.chess960: bool = bool(chess960)
        self.set_fen(fen, chess960=chess960)

    # ------------------------------------------------------------------
    # FEN
    # ------------------------------------------------------------------
    def set_fen(self, fen: str, chess960: bool | None = None) -> None:
        parts = fen.strip().split()
        if len(parts) != 6:
            raise ValueError(f"FEN must contain 6 fields: {fen!r}")
        placement, turn_text, castling_text, ep_text, halfmove_text, fullmove_text = parts
        if turn_text not in ("w", "b"):
            raise ValueError(f"Invalid side to move: {turn_text!r}")
        try:
            halfmove = int(halfmove_text)
            fullmove = int(fullmove_text)
        except ValueError as exc:
            raise ValueError("Invalid move counters in FEN") from exc
        if halfmove < 0 or fullmove < 1:
            raise ValueError("Move counters must be non-negative and fullmove >= 1")

        new_squares = [-1] * 64
        rows = placement.split("/")
        if len(rows) != 8:
            raise ValueError("FEN board must have 8 ranks")
        for row_index, row in enumerate(rows):
            rank_index = 7 - row_index
            file_index = 0
            for char in row:
                if char.isdigit():
                    file_index += int(char)
                    if file_index > 8:
                        raise ValueError("FEN rank exceeds 8 files")
                else:
                    if char not in CHAR_TO_PIECE:
                        raise ValueError(f"Unknown piece in FEN: {char!r}")
                    if file_index >= 8:
                        raise ValueError("FEN rank exceeds 8 files")
                    new_squares[rank_index * 8 + file_index] = CHAR_TO_PIECE[char]
                    file_index += 1
            if file_index != 8:
                raise ValueError("FEN rank does not fill 8 files")

        self.squares = new_squares
        self.bitboards = [0] * 12
        self.color_occ = [0, 0]
        self.king_square = [-1, -1]
        for square, piece in enumerate(self.squares):
            if piece < 0:
                continue
            bit = 1 << square
            self.bitboards[piece] |= bit
            color = piece_color(piece)
            self.color_occ[color] |= bit
            if piece_type(piece) == KING:
                self.king_square[color] = square
        self.occupancy = self.color_occ[0] | self.color_occ[1]
        self.turn = WHITE if turn_text == "w" else BLACK
        self.ep_square = -1 if ep_text == "-" else parse_square(ep_text)
        self.halfmove_clock = halfmove
        self.fullmove_number = fullmove
        self.history.clear()
        self._null_history.clear()

        has_file_letters = any(char not in "KQkq-" for char in castling_text)
        if chess960 is None:
            king_on_e = self.king_square[0] == 4 and self.king_square[1] == 60
            self.chess960 = has_file_letters or (castling_text != "-" and not king_on_e)
        else:
            self.chess960 = chess960
        self.castling = self._parse_castling(castling_text)
        self.hash_key = self._compute_hash()
        self.position_history = [self.hash_key]

    def _parse_castling(self, text: str) -> list[int]:
        rights = [-1, -1, -1, -1]
        if text == "-":
            return rights

        # Shredder-FEN: rook file letters identify castling rooks directly.
        for char in text:
            if char == "-":
                continue
            if char in "ABCDEFGH":
                color = WHITE
                file_index = ord(char) - ord("A")
                base = 0
            elif char in "abcdefgh":
                color = BLACK
                file_index = ord(char) - ord("a")
                base = 56
            else:
                continue
            rook_square = base + file_index
            king_square = self.king_square[color]
            if king_square < 0:
                continue
            if piece_type(self.squares[rook_square]) != ROOK or piece_color(self.squares[rook_square]) != color:
                continue
            side = CASTLE_WK if color == WHITE else CASTLE_BK
            if file_index < file_of(king_square):
                side += 1
            rights[side] = rook_square

        # Standard / X-FEN: K/Q/k/q select the outermost rook on that side.
        for char in text:
            if char in "KQ":
                color = WHITE
                base = 0
                king_square = self.king_square[WHITE]
            elif char in "kq":
                color = BLACK
                base = 56
                king_square = self.king_square[BLACK]
            else:
                continue
            if king_square < 0:
                continue
            kingside = char in "Kk"
            candidates = [
                sq
                for sq in range(base, base + 8)
                if self.squares[sq] == piece_index(color, ROOK)
                and ((file_of(sq) > file_of(king_square)) if kingside else (file_of(sq) < file_of(king_square)))
            ]
            if not candidates:
                continue
            rook_square = max(candidates) if kingside else min(candidates)
            side = CASTLE_WK if color == WHITE else CASTLE_BK
            if not kingside:
                side += 1
            if rights[side] < 0:
                rights[side] = rook_square
        return rights

    def fen(self, chess960: bool | None = None) -> str:
        rows: list[str] = []
        for rank_index in range(7, -1, -1):
            empty = 0
            row: list[str] = []
            for file_index in range(8):
                piece = self.squares[rank_index * 8 + file_index]
                if piece < 0:
                    empty += 1
                else:
                    if empty:
                        row.append(str(empty))
                        empty = 0
                    row.append(PIECE_CHARS[(piece_color(piece), piece_type(piece))])
            if empty:
                row.append(str(empty))
            rows.append("".join(row))

        use_960 = self.chess960 if chess960 is None else chess960
        castling_chars: list[str] = []
        if use_960:
            for side, square in enumerate(self.castling):
                if square < 0:
                    continue
                file_index = file_of(square)
                castling_chars.append(("ABCDEFGH"[file_index]) if side < 2 else ("abcdefgh"[file_index]))
        else:
            if self.castling[CASTLE_WK] >= 0:
                castling_chars.append("K")
            if self.castling[CASTLE_WQ] >= 0:
                castling_chars.append("Q")
            if self.castling[CASTLE_BK] >= 0:
                castling_chars.append("k")
            if self.castling[CASTLE_BQ] >= 0:
                castling_chars.append("q")
        castling_text = "".join(castling_chars) if castling_chars else "-"
        ep_text = "-" if self.ep_square < 0 else square_name(self.ep_square)
        return (
            "/".join(rows)
            + f" {'w' if self.turn == WHITE else 'b'} {castling_text} {ep_text} "
            + f"{self.halfmove_clock} {self.fullmove_number}"
        )

    def copy(self) -> "Board":
        clone = Board(self.fen(), chess960=self.chess960)
        clone.history = list(self.history)
        clone._null_history = list(self._null_history)
        clone.position_history = list(self.position_history)
        return clone

    # ------------------------------------------------------------------
    # Hashing
    # ------------------------------------------------------------------
    def _castling_hash(self, castling: Iterable[int] | None = None) -> int:
        rights = self.castling if castling is None else castling
        value = 0
        for side, square in enumerate(rights):
            if square >= 0:
                value ^= CASTLE_KEYS[side][square]
        return value

    def _ep_hash(self, ep_square: int | None = None, turn: int | None = None) -> int:
        ep = self.ep_square if ep_square is None else ep_square
        side = self.turn if turn is None else turn
        if ep < 0:
            return 0
        # Only hash en passant when a legal-looking capture is available.
        if PAWN_ATTACKERS[side][ep] & self.bitboards[piece_index(side, PAWN)]:
            return EP_KEYS[file_of(ep)]
        return 0

    def _compute_hash(self) -> int:
        value = 0
        for piece in range(12):
            bits = self.bitboards[piece]
            while bits:
                least = bits & -bits
                square = least.bit_length() - 1
                value ^= PIECE_KEYS[piece][square]
                bits ^= least
        if self.turn == BLACK:
            value ^= SIDE_KEY
        value ^= self._castling_hash()
        value ^= self._ep_hash()
        return value & ALL_MASK

    # ------------------------------------------------------------------
    # Piece helpers
    # ------------------------------------------------------------------
    def piece_at(self, square: int) -> int:
        return self.squares[square]

    def _add_piece(self, square: int, piece: int) -> None:
        bit = 1 << square
        self.squares[square] = piece
        self.bitboards[piece] |= bit
        color = piece_color(piece)
        self.color_occ[color] |= bit
        self.occupancy |= bit
        if piece_type(piece) == KING:
            self.king_square[color] = square

    def _remove_piece(self, square: int, piece: int) -> None:
        bit = 1 << square
        self.squares[square] = -1
        self.bitboards[piece] &= ~bit
        color = piece_color(piece)
        self.color_occ[color] &= ~bit
        self.occupancy &= ~bit

    # ------------------------------------------------------------------
    # Attacks and checks
    # ------------------------------------------------------------------
    def is_attacked(self, square: int, by_color: int, occupancy: int | None = None) -> bool:
        occ = self.occupancy if occupancy is None else occupancy
        if PAWN_ATTACKERS[by_color][square] & self.bitboards[piece_index(by_color, PAWN)]:
            return True
        if KNIGHT_ATTACKS[square] & self.bitboards[piece_index(by_color, KNIGHT)]:
            return True
        if KING_ATTACKS[square] & self.bitboards[piece_index(by_color, KING)]:
            return True
        if bishop_attacks(square, occ) & (
            self.bitboards[piece_index(by_color, BISHOP)] | self.bitboards[piece_index(by_color, QUEEN)]
        ):
            return True
        if rook_attacks(square, occ) & (
            self.bitboards[piece_index(by_color, ROOK)] | self.bitboards[piece_index(by_color, QUEEN)]
        ):
            return True
        return False

    def in_check(self, color: int | None = None) -> bool:
        side = self.turn if color is None else color
        king_square = self.king_square[side]
        if king_square < 0:
            return False
        return self.is_attacked(king_square, side ^ 1)

    def attackers_to(self, square: int, by_color: int, occupancy: int | None = None) -> int:
        occ = self.occupancy if occupancy is None else occupancy
        attackers = PAWN_ATTACKERS[by_color][square] & self.bitboards[piece_index(by_color, PAWN)]
        attackers |= KNIGHT_ATTACKS[square] & self.bitboards[piece_index(by_color, KNIGHT)]
        attackers |= KING_ATTACKS[square] & self.bitboards[piece_index(by_color, KING)]
        bishops_queens = self.bitboards[piece_index(by_color, BISHOP)] | self.bitboards[piece_index(by_color, QUEEN)]
        rooks_queens = self.bitboards[piece_index(by_color, ROOK)] | self.bitboards[piece_index(by_color, QUEEN)]
        attackers |= bishop_attacks(square, occ) & bishops_queens
        attackers |= rook_attacks(square, occ) & rooks_queens
        return attackers

    # ------------------------------------------------------------------
    # Move generation
    # ------------------------------------------------------------------
    def _bits(self, bits: int) -> Iterable[int]:
        while bits:
            least = bits & -bits
            yield least.bit_length() - 1
            bits ^= least

    def _generate_pawn_moves(self, moves: list[int], color: int) -> None:
        pawns = self.bitboards[piece_index(color, PAWN)]
        enemy = self.color_occ[color ^ 1]
        empty = ~self.occupancy & ALL_MASK
        if color == WHITE:
            single = (pawns << 8) & empty
            double = ((single & RANK_3_MASK) << 8) & empty
            capture_east = ((pawns & ~FILE_H_MASK) << 9) & enemy
            capture_west = ((pawns & ~FILE_A_MASK) << 7) & enemy
            promo_rank = RANK_8_MASK
            single_from_shift = 8
        else:
            single = (pawns >> 8) & empty
            double = ((single & RANK_6_MASK) >> 8) & empty
            capture_east = ((pawns & ~FILE_H_MASK) >> 7) & enemy
            capture_west = ((pawns & ~FILE_A_MASK) >> 9) & enemy
            promo_rank = RANK_1_MASK
            single_from_shift = -8

        for to_square in self._bits(single):
            from_square = to_square - single_from_shift
            if (1 << to_square) & promo_rank:
                for promo in PROMO_PIECES:
                    moves.append(encode_move(from_square, to_square, promo))
            else:
                moves.append(encode_move(from_square, to_square))

        for to_square in self._bits(double):
            from_square = to_square - 2 * single_from_shift
            moves.append(encode_move(from_square, to_square, 0, MOVE_DOUBLE))

        for capture_bits, delta in ((capture_east, 9 if color == WHITE else -7), (capture_west, 7 if color == WHITE else -9)):
            for to_square in self._bits(capture_bits):
                from_square = to_square - delta
                if (1 << to_square) & promo_rank:
                    for promo in PROMO_PIECES:
                        moves.append(encode_move(from_square, to_square, promo, MOVE_CAPTURE))
                else:
                    moves.append(encode_move(from_square, to_square, 0, MOVE_CAPTURE))

        if self.ep_square >= 0:
            ep = self.ep_square
            candidates = PAWN_ATTACKERS[color][ep] & pawns
            for from_square in self._bits(candidates):
                moves.append(encode_move(from_square, ep, 0, MOVE_CAPTURE | MOVE_EP))

    def _generate_piece_moves(self, moves: list[int], color: int) -> None:
        enemy = self.color_occ[color ^ 1]
        occ = self.occupancy
        for ptype, attacks_func in (
            (KNIGHT, lambda sq: KNIGHT_ATTACKS[sq]),
            (BISHOP, lambda sq: bishop_attacks(sq, occ)),
            (ROOK, lambda sq: rook_attacks(sq, occ)),
            (QUEEN, lambda sq: queen_attacks(sq, occ)),
            (KING, lambda sq: KING_ATTACKS[sq]),
        ):
            pieces = self.bitboards[piece_index(color, ptype)]
            for from_square in self._bits(pieces):
                targets = attacks_func(from_square) & ~self.color_occ[color]
                quiet = targets & ~enemy
                captures = targets & enemy
                for to_square in self._bits(quiet):
                    moves.append(encode_move(from_square, to_square))
                for to_square in self._bits(captures):
                    moves.append(encode_move(from_square, to_square, 0, MOVE_CAPTURE))

    def _generate_castling_moves(self, moves: list[int], color: int) -> None:
        king_from = self.king_square[color]
        if king_from < 0:
            return
        base_rank = 0 if color == WHITE else 7
        enemy = color ^ 1
        king_targets = (base_rank * 8 + 6, base_rank * 8 + 2)
        rook_targets = (base_rank * 8 + 5, base_rank * 8 + 3)
        rights = (CASTLE_WK, CASTLE_WQ) if color == WHITE else (CASTLE_BK, CASTLE_BQ)
        for side_offset, right_index in enumerate(rights):
            rook_from = self.castling[right_index]
            if rook_from < 0:
                continue
            if self.squares[rook_from] != piece_index(color, ROOK):
                continue
            king_to = king_targets[side_offset]
            rook_to = rook_targets[side_offset]
            # All squares between king and its destination, and rook and its
            # destination, must be empty except for the castling king and rook.
            king_path = self._between_inclusive(king_from, king_to)
            rook_path = self._between_inclusive(rook_from, rook_to)
            occupied_required = (king_path | rook_path) & ~((1 << king_from) | (1 << rook_from))
            if occupied_required & self.occupancy:
                continue
            # Test attacks with king and rook removed from occupancy.
            occ_without = self.occupancy & ~((1 << king_from) | (1 << rook_from))
            attacked = False
            for square in self._bits(king_path):
                if self.is_attacked(square, enemy, occ_without):
                    attacked = True
                    break
            if attacked:
                continue
            moves.append(encode_move(king_from, rook_from, 0, MOVE_CASTLE))

    @staticmethod
    def _between_inclusive(a: int, b: int) -> int:
        if a > b:
            a, b = b, a
        mask = 0
        for square in range(a, b + 1):
            mask |= 1 << square
        return mask

    @staticmethod
    def _castle_is_kingside(move: int) -> bool:
        """Return True when a castling move is on the kingside.

        Internal castling moves encode the king origin in ``from`` and the
        castling rook origin in ``to``. The rook is always on the kingside
        when its file is to the right of the king's file.
        """
        return file_of(move_to(move)) > file_of(move_from(move))

    @classmethod
    def _castle_king_destination(cls, move: int) -> int:
        base_rank = rank_of(move_from(move))
        return base_rank * 8 + (6 if cls._castle_is_kingside(move) else 2)

    def pseudo_legal_moves(self) -> list[int]:
        moves: list[int] = []
        self._generate_pawn_moves(moves, self.turn)
        self._generate_piece_moves(moves, self.turn)
        self._generate_castling_moves(moves, self.turn)
        return moves

    def legal_moves(self) -> list[int]:
        legal: list[int] = []
        mover = self.turn
        for move in self.pseudo_legal_moves():
            self.make_move(move)
            if not self.in_check(mover):
                legal.append(move)
            self.unmake_move()
        return legal

    def has_legal_move(self) -> bool:
        mover = self.turn
        for move in self.pseudo_legal_moves():
            self.make_move(move)
            legal = not self.in_check(mover)
            self.unmake_move()
            if legal:
                return True
        return False

    # ------------------------------------------------------------------
    # Making and unmaking moves
    # ------------------------------------------------------------------
    def make_move(self, move: int) -> None:
        from_square = move_from(move)
        to_square = move_to(move)
        flags = move_flags(move)
        promo = move_promo(move)
        moved_piece = self.squares[from_square]
        if moved_piece < 0:
            raise ValueError("Cannot make a move from an empty square")
        mover = piece_color(moved_piece)
        if mover != self.turn:
            raise ValueError("Cannot move a piece of the side not to move")

        old_castling = tuple(self.castling)
        old_ep = self.ep_square
        old_halfmove = self.halfmove_clock
        old_fullmove = self.fullmove_number
        old_hash = self.hash_key
        old_castle_hash = self._castling_hash()
        old_ep_hash = self._ep_hash()

        captured_square = -1
        captured_piece = -1
        if flags & MOVE_EP:
            captured_square = to_square - 8 if mover == WHITE else to_square + 8
            captured_piece = self.squares[captured_square]
        elif flags & MOVE_CAPTURE:
            captured_square = to_square
            captured_piece = self.squares[to_square]

        rook_from = -1
        rook_to = -1
        king_destination = to_square
        if flags & MOVE_CASTLE:
            base_rank = 0 if mover == WHITE else 7
            kingside = self._castle_is_kingside(move)
            rook_from = to_square
            rook_to = base_rank * 8 + (5 if kingside else 3)
            king_destination = base_rank * 8 + (6 if kingside else 2)

        new_hash = old_hash ^ SIDE_KEY ^ old_castle_hash ^ old_ep_hash

        if captured_piece >= 0:
            self._remove_piece(captured_square, captured_piece)
            new_hash ^= PIECE_KEYS[captured_piece][captured_square]

        self._remove_piece(from_square, moved_piece)
        new_hash ^= PIECE_KEYS[moved_piece][from_square]

        if flags & MOVE_CASTLE:
            # Remove both pieces before placing them so Chess960 castling
            # positions where origins and destinations overlap stay valid.
            rook_piece = piece_index(mover, ROOK)
            self._remove_piece(rook_from, rook_piece)
            new_hash ^= PIECE_KEYS[rook_piece][rook_from]
            self._add_piece(king_destination, moved_piece)
            new_hash ^= PIECE_KEYS[moved_piece][king_destination]
            self._add_piece(rook_to, rook_piece)
            new_hash ^= PIECE_KEYS[rook_piece][rook_to]
        elif promo:
            promoted_piece = piece_index(mover, promo)
            self._add_piece(king_destination, promoted_piece)
            new_hash ^= PIECE_KEYS[promoted_piece][king_destination]
        else:
            self._add_piece(king_destination, moved_piece)
            new_hash ^= PIECE_KEYS[moved_piece][king_destination]

        # Update castling rights.
        if flags & MOVE_CASTLE:
            # Castling consumes both rights for the moving side. Doing this
            # explicitly also handles Chess960 squares where the king origin
            # equals the rook destination.
            if mover == WHITE:
                self.castling[CASTLE_WK] = -1
                self.castling[CASTLE_WQ] = -1
            else:
                self.castling[CASTLE_BK] = -1
                self.castling[CASTLE_BQ] = -1
        elif piece_type(moved_piece) == KING:
            if mover == WHITE:
                self.castling[CASTLE_WK] = -1
                self.castling[CASTLE_WQ] = -1
            else:
                self.castling[CASTLE_BK] = -1
                self.castling[CASTLE_BQ] = -1
        for right_index in range(4):
            if self.castling[right_index] == from_square:
                self.castling[right_index] = -1
            if captured_square >= 0 and self.castling[right_index] == captured_square:
                self.castling[right_index] = -1

        # Update en passant square.
        if flags & MOVE_DOUBLE:
            self.ep_square = (from_square + to_square) // 2
        else:
            self.ep_square = -1

        # Halfmove clock and fullmove number.
        if piece_type(moved_piece) == PAWN or captured_piece >= 0:
            self.halfmove_clock = 0
        else:
            self.halfmove_clock += 1
        if mover == BLACK:
            self.fullmove_number += 1

        self.turn ^= 1
        new_castle_hash = self._castling_hash()
        new_ep_hash = self._ep_hash()
        self.hash_key = (new_hash ^ new_castle_hash ^ new_ep_hash) & ALL_MASK
        self.position_history.append(self.hash_key)
        self.history.append(
            _HistoryEntry(
                move=move,
                moved_piece=moved_piece,
                captured_piece=captured_piece,
                captured_square=captured_square,
                rook_from=rook_from,
                rook_to=rook_to,
                old_castling=old_castling,  # type: ignore[arg-type]
                old_ep=old_ep,
                old_halfmove=old_halfmove,
                old_fullmove=old_fullmove,
                old_hash=old_hash,
            )
        )

    def unmake_move(self) -> None:
        if not self.history:
            raise IndexError("No move to unmake")
        entry = self.history.pop()
        self.position_history.pop()
        move = entry.move
        from_square = move_from(move)
        to_square = move_to(move)
        flags = move_flags(move)
        promo = move_promo(move)
        mover = piece_color(entry.moved_piece)

        if flags & MOVE_CASTLE:
            base_rank = 0 if mover == WHITE else 7
            kingside = self._castle_is_kingside(move)
            king_destination = base_rank * 8 + (6 if kingside else 2)
            self._remove_piece(king_destination, entry.moved_piece)
            rook_piece = piece_index(mover, ROOK)
            if entry.rook_from >= 0:
                self._remove_piece(entry.rook_to, rook_piece)
            self._add_piece(from_square, entry.moved_piece)
            if entry.rook_from >= 0:
                self._add_piece(entry.rook_from, rook_piece)
        else:
            if promo:
                promoted_piece = piece_index(mover, promo)
                self._remove_piece(to_square, promoted_piece)
            else:
                self._remove_piece(to_square, entry.moved_piece)
            self._add_piece(from_square, entry.moved_piece)
            if entry.rook_from >= 0:
                rook_piece = piece_index(mover, ROOK)
                self._remove_piece(entry.rook_to, rook_piece)
                self._add_piece(entry.rook_from, rook_piece)

        if entry.captured_piece >= 0:
            self._add_piece(entry.captured_square, entry.captured_piece)

        self.castling = list(entry.old_castling)
        self.ep_square = entry.old_ep
        self.halfmove_clock = entry.old_halfmove
        self.fullmove_number = entry.old_fullmove
        self.turn ^= 1
        self.hash_key = entry.old_hash

    def make_null_move(self) -> None:
        old_ep = self.ep_square
        old_hash = self.hash_key
        old_ep_hash = self._ep_hash()
        self._null_history.append((old_ep, old_hash, old_ep_hash, self.halfmove_clock, self.fullmove_number))
        self.ep_square = -1
        self.hash_key = (self.hash_key ^ SIDE_KEY ^ old_ep_hash) & ALL_MASK
        self.turn ^= 1
        if self.turn == WHITE:
            self.fullmove_number += 1
        self.halfmove_clock += 1
        self.position_history.append(self.hash_key)

    def unmake_null_move(self) -> None:
        if not self._null_history:
            raise IndexError("No null move to unmake")
        old_ep, old_hash, _, old_halfmove, old_fullmove = self._null_history.pop()
        self.position_history.pop()
        self.turn ^= 1
        self.ep_square = old_ep
        self.hash_key = old_hash
        self.halfmove_clock = old_halfmove
        self.fullmove_number = old_fullmove

    # ------------------------------------------------------------------
    # Game state
    # ------------------------------------------------------------------
    def is_checkmate(self) -> bool:
        return self.in_check() and not self.has_legal_move()

    def is_stalemate(self) -> bool:
        return not self.in_check() and not self.has_legal_move()

    def is_insufficient_material(self) -> bool:
        if self.bitboards[piece_index(WHITE, PAWN)] or self.bitboards[piece_index(BLACK, PAWN)]:
            return False
        if (
            self.bitboards[piece_index(WHITE, ROOK)]
            or self.bitboards[piece_index(BLACK, ROOK)]
            or self.bitboards[piece_index(WHITE, QUEEN)]
            or self.bitboards[piece_index(BLACK, QUEEN)]
        ):
            return False
        knights = self.bitboards[piece_index(WHITE, KNIGHT)] | self.bitboards[piece_index(BLACK, KNIGHT)]
        bishops = self.bitboards[piece_index(WHITE, BISHOP)] | self.bitboards[piece_index(BLACK, BISHOP)]
        minor_count = knights.bit_count() + bishops.bit_count()
        if minor_count <= 1:
            return True
        if knights:
            return False
        light_bishops = 0x55AA55AA55AA55AA
        return (bishops & light_bishops) == 0 or (bishops & ~light_bishops) == 0

    def is_fifty_move_draw(self) -> bool:
        return self.halfmove_clock >= 100

    def is_threefold_repetition(self) -> bool:
        return self.position_history.count(self.hash_key) >= 3

    def is_fivefold_repetition(self) -> bool:
        return self.position_history.count(self.hash_key) >= 5

    def is_seventyfive_move_draw(self) -> bool:
        return self.halfmove_clock >= 150

    def is_draw(self) -> bool:
        return (
            self.is_stalemate()
            or self.is_insufficient_material()
            or self.is_fifty_move_draw()
            or self.is_threefold_repetition()
        )

    def is_game_over(self) -> bool:
        return self.is_checkmate() or self.is_draw()

    def outcome(self, claim_draw: bool = False) -> tuple[str, str] | None:
        if self.is_checkmate():
            winner = "black" if self.turn == WHITE else "white"
            return (winner, "checkmate")
        if self.is_stalemate():
            return ("draw", "stalemate")
        if self.is_insufficient_material():
            return ("draw", "insufficient_material")
        if self.is_seventyfive_move_draw():
            return ("draw", "seventyfive_move")
        if self.is_fivefold_repetition():
            return ("draw", "fivefold_repetition")
        if claim_draw:
            if self.is_fifty_move_draw():
                return ("draw", "fifty_move")
            if self.is_threefold_repetition():
                return ("draw", "threefold_repetition")
        return None

    # ------------------------------------------------------------------
    # SAN and UCI
    # ------------------------------------------------------------------
    def _san_for_move(self, move: int) -> str:
        from_square = move_from(move)
        to_square = move_to(move)
        flags = move_flags(move)
        promo = move_promo(move)
        piece = self.squares[from_square]
        ptype = piece_type(piece)
        if flags & MOVE_CASTLE:
            base = "O-O" if self._castle_is_kingside(move) else "O-O-O"
        elif ptype == PAWN:
            base = ""
            if flags & MOVE_CAPTURE:
                base = "abcdefgh"[file_of(from_square)] + "x"
            base += square_name(to_square)
            if promo:
                base += "=" + PIECE_LETTERS[promo]
        else:
            base = PIECE_LETTERS[ptype]
            # Disambiguation among legal moves of the same piece type to target.
            others: list[int] = []
            for candidate in self.legal_moves():
                if candidate == move:
                    continue
                cfrom = move_from(candidate)
                cto = move_to(candidate)
                cpiece = self.squares[cfrom]
                if cto != to_square or piece_type(cpiece) != ptype or piece_color(cpiece) != piece_color(piece):
                    continue
                others.append(cfrom)
            if others:
                same_file = any(file_of(sq) == file_of(from_square) for sq in others)
                same_rank = any(rank_of(sq) == rank_of(from_square) for sq in others)
                if not same_file:
                    base += "abcdefgh"[file_of(from_square)]
                elif not same_rank:
                    base += str(rank_of(from_square) + 1)
                else:
                    base += square_name(from_square)
            if flags & MOVE_CAPTURE:
                base += "x"
            base += square_name(to_square)

        self.make_move(move)
        if self.in_check():
            base += "#" if not self.has_legal_move() else "+"
        self.unmake_move()
        return base

    def move_to_san(self, move: int) -> str:
        if move not in self.legal_moves():
            raise ValueError(f"Illegal move: {self.uci_for_move(move)}")
        return self._san_for_move(move)

    def san_moves(self) -> list[str]:
        return [self._san_for_move(move) for move in self.legal_moves()]

    def parse_uci(self, uci: str) -> int:
        try:
            from_square, to_square, promo = move_from_uci(uci)
        except ValueError as exc:
            raise ValueError(f"Invalid UCI move: {uci!r}") from exc
        legal = self.legal_moves()
        for move in legal:
            if move_from(move) == from_square and move_to(move) == to_square and move_promo(move) == promo:
                return move
        # Chess960 UCI can encode castling as king-takes-own-rook.
        for move in legal:
            if not (move_flags(move) & MOVE_CASTLE):
                continue
            if move_from(move) != from_square or promo:
                continue
            if move_to(move) == to_square:
                return move
            # Also accept standard king-destination UCI (e1g1/e1c1) so
            # positions and PGN tools using standard UCI interoperate.
            if self._castle_king_destination(move) == to_square:
                return move
        raise ValueError(f"Illegal move: {uci!r}")

    def parse_san(self, san: str) -> int:
        cleaned = san.strip().replace("0", "O")
        cleaned = cleaned.rstrip("!?")
        cleaned = cleaned.replace("e.p.", "").replace("ep", "").strip()
        if not cleaned:
            raise ValueError("Empty SAN")
        legal = self.legal_moves()
        for move in legal:
            candidate = self._san_for_move(move)
            if candidate == cleaned or candidate.rstrip("+#") == cleaned.rstrip("+#"):
                return move
        # Allow UCI as a convenience fallback.
        try:
            return self.parse_uci(cleaned)
        except ValueError as exc:
            raise ValueError(f"Illegal SAN move: {san!r}") from exc

    def push_uci(self, uci: str) -> int:
        move = self.parse_uci(uci)
        self.make_move(move)
        return move

    def push_san(self, san: str) -> int:
        move = self.parse_san(san)
        self.make_move(move)
        return move

    def uci_for_move(self, move: int) -> str:
        """Return canonical UCI text for a move.

        Standard chess castling is emitted as king destination (e1g1/e1c1);
        Chess960 castling uses king-takes-own-rook as required by UCI.
        """
        if move_flags(move) & MOVE_CASTLE:
            if self.chess960:
                return move_to_uci(move)
            king_to = self._castle_king_destination(move)
            return square_name(move_from(move)) + square_name(king_to)
        return move_to_uci(move)

    # ------------------------------------------------------------------
    # Display helpers
    # ------------------------------------------------------------------
    def ascii_board(self, flipped: bool = False, unicode: bool = False) -> str:
        lines: list[str] = []
        ranks = range(1, 9) if flipped else range(8, 0, -1)
        files = "hgfedcba" if flipped else "abcdefgh"
        for rank_number in ranks:
            row: list[str] = [str(rank_number)]
            for file_char in files:
                square = (rank_number - 1) * 8 + "abcdefgh".index(file_char)
                piece = self.squares[square]
                if piece < 0:
                    row.append("·" if unicode else ".")
                else:
                    if unicode:
                        row.append(UNICODE_PIECES[(piece_color(piece), piece_type(piece))])
                    else:
                        row.append(PIECE_CHARS[(piece_color(piece), piece_type(piece))])
            lines.append(" ".join(row))
        lines.append("  " + " ".join(files))
        return "\n".join(lines)

    def __str__(self) -> str:
        return self.ascii_board()


__all__ = ["Board"]
