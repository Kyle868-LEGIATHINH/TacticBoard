"""Negamax alpha-beta search with iterative deepening and MultiPV."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

from .board import Board
from .constants import KING, PAWN, PIECE_LETTERS, WHITE
from .evaluation import INF, MATE_SCORE, MATE_THRESHOLD, PIECE_VALUES, evaluate
from .move import (
    MOVE_CAPTURE,
    move_flags,
    move_from,
    move_promo,
    move_to,
    move_to_uci,
)

TT_EXACT = 0
TT_LOWER = 1
TT_UPPER = 2
MAX_PLY = 64


class SearchTimeout(Exception):
    pass


@dataclass(slots=True)
class TTEntry:
    key: int
    depth: int
    score: int
    flag: int
    move: int


@dataclass(slots=True)
class SearchResult:
    best_move: int | None
    score: int
    depth: int
    nodes: int
    time_ms: int
    pv: list[int] = field(default_factory=list)
    multipv: list[tuple[int, int, list[int]]] = field(default_factory=list)
    mate_in: int | None = None
    nps: int = 0

    @property
    def best_uci(self) -> str | None:
        return None if self.best_move is None else move_to_uci(self.best_move)


class Searcher:
    """Alpha-beta searcher with a fixed-size transposition table."""

    def __init__(self, tt_size: int = 1 << 17) -> None:
        self.tt_size = max(1024, tt_size)
        self.tt: dict[int, TTEntry] = {}
        self.killers: list[list[int]] = [[0, 0] for _ in range(MAX_PLY)]
        self.history: dict[tuple[int, int], int] = {}
        self.nodes = 0
        self.deadline = math.inf
        self.stopped = False
        self._root_board: Board | None = None
        self._game_ply = 0

    def clear_tables(self) -> None:
        self.tt.clear()
        self.killers = [[0, 0] for _ in range(MAX_PLY)]
        self.history.clear()

    def _store_tt(self, key: int, depth: int, score: int, flag: int, move: int) -> None:
        if len(self.tt) >= self.tt_size:
            # Keep memory bounded by dropping the oldest half.
            for old_key in list(self.tt.keys())[: self.tt_size // 2]:
                self.tt.pop(old_key, None)
        self.tt[key] = TTEntry(key, depth, score, flag, move)

    def _check_time(self) -> None:
        if (self.nodes & 1023) == 0 and time.perf_counter() >= self.deadline:
            self.stopped = True
        if self.stopped:
            raise SearchTimeout()

    def _mvv_lva(self, board: Board, move: int) -> int:
        if not (move_flags(move) & MOVE_CAPTURE):
            return 0
        to_square = move_to(move)
        victim = board.squares[to_square]
        if victim < 0:
            victim = board.squares[to_square - 8 if board.turn == WHITE else to_square + 8]
        if victim < 0:
            return 100
        attacker = board.squares[move_from(move)]
        victim_type = victim % 6
        attacker_type = attacker % 6 if attacker >= 0 else 5
        return 100_000 + PIECE_VALUES[victim_type] * 10 - PIECE_VALUES[attacker_type]

    def _order_moves(self, board: Board, moves: list[int], ply: int, tt_move: int) -> list[int]:
        def key(move: int) -> int:
            if move == tt_move:
                return 10_000_000
            if move_flags(move) & MOVE_CAPTURE:
                return self._mvv_lva(board, move)
            if move_promo(move):
                return 900_000 + PIECE_VALUES[move_promo(move)]
            killer_0, killer_1 = self.killers[ply]
            if move == killer_0:
                return 800_000
            if move == killer_1:
                return 700_000
            return self.history.get((board.turn, move), 0)

        return sorted(moves, key=key, reverse=True)

    def quiescence(self, board: Board, alpha: int, beta: int, ply: int) -> int:
        self.nodes += 1
        self._check_time()
        if ply >= MAX_PLY:
            return evaluate(board)
        stand_pat = evaluate(board)
        if stand_pat >= beta:
            return beta
        if stand_pat > alpha:
            alpha = stand_pat
        if board.is_insufficient_material():
            return 0

        moves = [move for move in board.legal_moves() if move_flags(move) & MOVE_CAPTURE or move_promo(move)]
        moves = self._order_moves(board, moves, ply, 0)
        for move in moves:
            board.make_move(move)
            score = -self.quiescence(board, -beta, -alpha, ply + 1)
            board.unmake_move()
            if score >= beta:
                return beta
            if score > alpha:
                alpha = score
        return alpha

    def negamax(
        self,
        board: Board,
        depth: int,
        alpha: int,
        beta: int,
        ply: int,
        allow_null: bool = True,
    ) -> int:
        self.nodes += 1
        self._check_time()
        if ply > 0 and (board.is_fifty_move_draw() or board.is_threefold_repetition()):
            return 0
        if board.is_insufficient_material():
            return 0

        key = board.hash_key
        tt_move = 0
        entry = self.tt.get(key)
        if entry is not None:
            tt_move = entry.move
            if entry.depth >= depth and ply > 0:
                score = entry.score
                if score > MATE_THRESHOLD:
                    score -= ply
                elif score < -MATE_THRESHOLD:
                    score += ply
                if entry.flag == TT_EXACT:
                    return score
                if entry.flag == TT_LOWER and score >= beta:
                    return score
                if entry.flag == TT_UPPER and score <= alpha:
                    return score

        in_check = board.in_check()
        if in_check:
            depth += 1
        if depth <= 0:
            return self.quiescence(board, alpha, beta, ply)

        # Null-move pruning: skip when in check, near endgame, or in a PV node.
        if (
            allow_null
            and not in_check
            and depth >= 3
            and beta < MATE_THRESHOLD
            and ply > 0
            and self._has_non_pawn_material(board, board.turn)
        ):
            board.make_null_move()
            null_score = -self.negamax(board, depth - 3, -beta, -beta + 1, ply + 1, False)
            board.unmake_null_move()
            if null_score >= beta:
                return beta

        moves = board.legal_moves()
        if not moves:
            if in_check:
                return -MATE_SCORE + ply
            return 0
        moves = self._order_moves(board, moves, ply, tt_move)

        best_score = -INF
        best_move = 0
        original_alpha = alpha
        quiet_moves_tried = 0
        for index, move in enumerate(moves):
            board.make_move(move)
            gives_check = board.in_check()
            is_quiet = not (move_flags(move) & MOVE_CAPTURE) and not move_promo(move)
            if index == 0:
                score = -self.negamax(board, depth - 1, -beta, -alpha, ply + 1)
            else:
                reduction = 0
                if (
                    depth >= 3
                    and index >= 4
                    and is_quiet
                    and not in_check
                    and not gives_check
                ):
                    reduction = 1 + (1 if index >= 10 and depth >= 5 else 0)
                score = -self.negamax(
                    board,
                    depth - 1 - reduction,
                    -alpha - 1,
                    -alpha,
                    ply + 1,
                )
                if score > alpha and reduction > 0:
                    score = -self.negamax(board, depth - 1, -alpha - 1, -alpha, ply + 1)
                if alpha < score < beta:
                    score = -self.negamax(board, depth - 1, -beta, -alpha, ply + 1)
            board.unmake_move()

            if score > best_score:
                best_score = score
                best_move = move
            if score > alpha:
                alpha = score
            if alpha >= beta:
                if is_quiet:
                    self.killers[ply][1] = self.killers[ply][0]
                    self.killers[ply][0] = move
                    self.history[(board.turn, move)] = self.history.get((board.turn, move), 0) + depth * depth
                break
            if is_quiet:
                quiet_moves_tried += 1

        flag = TT_UPPER if best_score <= original_alpha else (TT_LOWER if best_score >= beta else TT_EXACT)
        stored_score = best_score
        if stored_score > MATE_THRESHOLD:
            stored_score += ply
        elif stored_score < -MATE_THRESHOLD:
            stored_score -= ply
        if best_move:
            self._store_tt(key, depth, stored_score, flag, best_move)
        return best_score

    @staticmethod
    def _has_non_pawn_material(board: Board, color: int) -> bool:
        for ptype in (1, 2, 3, 4):
            if board.bitboards[color * 6 + ptype]:
                return True
        return False

    def _extract_pv(self, board: Board, first_move: int, max_length: int = 12) -> list[int]:
        pv: list[int] = []
        played: list[int] = []
        if first_move:
            pv.append(first_move)
        current = first_move
        for _ in range(max_length):
            if not current:
                break
            legal = board.legal_moves()
            if current not in legal:
                break
            board.make_move(current)
            played.append(current)
            entry = self.tt.get(board.hash_key)
            next_move = entry.move if entry is not None else 0
            if next_move and next_move in board.legal_moves() and next_move not in pv:
                pv.append(next_move)
                current = next_move
            else:
                break
        for move in reversed(played):
            board.unmake_move()
        return pv

    def _root_search(
        self,
        board: Board,
        depth: int,
        first_move: int | None,
        multi_pv: int,
    ) -> list[tuple[int, int, list[int]]]:
        root_moves = board.legal_moves()
        if not root_moves:
            return []
        root_moves = self._order_moves(board, root_moves, 0, first_move or 0)
        results: list[tuple[int, int, list[int]]] = []
        alpha = -INF
        beta = INF
        searched: set[int] = set()
        for pv_index in range(min(multi_pv, len(root_moves))):
            best_score = -INF
            best_move = 0
            local_alpha = alpha if pv_index == 0 else -INF
            for move in root_moves:
                if move in searched:
                    continue
                board.make_move(move)
                if pv_index == 0:
                    score = -self.negamax(board, depth - 1, -beta, -local_alpha, 1)
                else:
                    score = -self.negamax(board, depth - 1, -INF, -local_alpha, 1)
                board.unmake_move()
                if score > best_score:
                    best_score = score
                    best_move = move
                if score > local_alpha:
                    local_alpha = score
            if not best_move:
                break
            searched.add(best_move)
            pv = self._extract_pv(board, best_move)
            results.append((best_move, best_score, pv))
            if pv_index == 0:
                alpha = best_score
        results.sort(key=lambda item: item[1], reverse=True)
        return results

    def search(
        self,
        board: Board,
        depth: int = 3,
        movetime_ms: int | None = None,
        max_depth: int | None = None,
        multi_pv: int = 1,
        avoid_moves: set[int] | None = None,
    ) -> SearchResult:
        """Search a board without mutating the caller's position permanently."""
        if depth < 1:
            depth = 1
        if max_depth is not None:
            depth = min(depth, max_depth)
        start = time.perf_counter()
        self.nodes = 0
        self.stopped = False
        if movetime_ms is not None:
            self.deadline = start + max(0.005, movetime_ms / 1000.0)
        else:
            self.deadline = math.inf

        working = board.copy()
        legal = working.legal_moves()
        if not legal:
            return SearchResult(None, 0, 0, 0, 0)
        if avoid_moves:
            filtered = [move for move in legal if move not in avoid_moves]
            if filtered:
                legal = filtered
        if len(legal) == 1:
            move = legal[0]
            elapsed = int((time.perf_counter() - start) * 1000)
            return SearchResult(move, 0, 1, 1, elapsed, [move], [(move, 0, [move])], None, 1)

        best_result: SearchResult | None = None
        completed_depth = 0
        for current_depth in range(1, depth + 1):
            try:
                if multi_pv <= 1:
                    lines = self._root_search(working, current_depth, None, 1)
                else:
                    lines = self._root_search(working, current_depth, None, multi_pv)
            except SearchTimeout:
                break
            if not lines:
                break
            completed_depth = current_depth
            best_move, best_score, best_pv = lines[0]
            elapsed = max(1, int((time.perf_counter() - start) * 1000))
            mate_in = self._mate_distance(best_score)
            best_result = SearchResult(
                best_move=best_move,
                score=best_score,
                depth=current_depth,
                nodes=self.nodes,
                time_ms=elapsed,
                pv=best_pv,
                multipv=lines,
                mate_in=mate_in,
                nps=int(self.nodes / (elapsed / 1000.0)),
            )
            if mate_in is not None:
                break
            if movetime_ms is not None and (time.perf_counter() - start) * 1000 >= movetime_ms * 0.65:
                break

        if best_result is None:
            fallback = legal[0]
            elapsed = max(1, int((time.perf_counter() - start) * 1000))
            return SearchResult(
                best_move=fallback,
                score=evaluate(working),
                depth=1,
                nodes=self.nodes,
                time_ms=elapsed,
                pv=[fallback],
                multipv=[(fallback, 0, [fallback])],
            )
        return best_result

    @staticmethod
    def _mate_distance(score: int) -> int | None:
        if score > MATE_THRESHOLD:
            return (MATE_SCORE - score + 1) // 2
        if score < -MATE_THRESHOLD:
            return -((MATE_SCORE + score) // 2)
        return None


def search_move(
    board: Board,
    depth: int = 3,
    movetime_ms: int | None = None,
    multi_pv: int = 1,
) -> SearchResult:
    return Searcher().search(board, depth=depth, movetime_ms=movetime_ms, multi_pv=multi_pv)


def format_score(score: int, mate_in: int | None = None) -> str:
    if mate_in is not None:
        return f"#{mate_in}" if mate_in >= 0 else f"#-{abs(mate_in)}"
    return f"{score / 100:+.2f}"


__all__ = [
    "SearchResult",
    "Searcher",
    "SearchTimeout",
    "search_move",
    "format_score",
    "TT_EXACT",
    "TT_LOWER",
    "TT_UPPER",
]
