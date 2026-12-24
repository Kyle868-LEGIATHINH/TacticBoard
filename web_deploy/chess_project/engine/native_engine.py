"""Original Python engine implementing the common EngineBase interface."""

from __future__ import annotations

from .base import ORIGINAL_MODEL, AnalysisLine, EngineAnalysis, EngineBase
from .board import Board
from .constants import START_FEN
from .search import Searcher


class NativeEngine(EngineBase):
    """Bitboard negamax engine wrapped behind the shared interface."""

    name = ORIGINAL_MODEL
    label = "Mô hình gốc"

    def __init__(self, tt_size: int = 1 << 17) -> None:
        self.searcher = Searcher(tt_size=tt_size)
        self.fen = START_FEN
        self.moves: list[str] = []
        self.strength_level = 3
        self.strength_elo: int | None = None
        self._stopped = False
        self._started = False

    def start(self) -> None:
        self._started = True

    def set_position(self, fen: str, moves: list[str] | None = None) -> None:
        self.fen = fen
        self.moves = list(moves or [])

    def set_strength(self, level: int, elo: int | None = None) -> None:
        self.strength_level = max(1, min(8, int(level)))
        self.strength_elo = elo

    def _board_from_state(self, board: Board | None) -> Board:
        working = board.copy() if board is not None else Board(self.fen)
        if board is None:
            for uci in self.moves:
                working.push_uci(uci)
        return working

    def best_move(
        self,
        board: Board | None = None,
        *,
        depth: int | None = None,
        movetime_ms: int | None = None,
    ) -> str | None:
        if not self._started:
            self.start()
        working = self._board_from_state(board)
        result = self.searcher.search(
            working,
            depth=depth or self.strength_level + 1,
            movetime_ms=movetime_ms or 400,
            multi_pv=1,
        )
        if result.best_move is None:
            return None
        return working.uci_for_move(result.best_move)

    def analyse(
        self,
        board: Board | None = None,
        *,
        depth: int | None = None,
        movetime_ms: int | None = None,
        multipv: int = 1,
        nodes: int | None = None,
    ) -> EngineAnalysis:
        if not self._started:
            self.start()
        working = self._board_from_state(board)
        result = self.searcher.search(
            working,
            depth=depth or 3,
            movetime_ms=movetime_ms or 400,
            multi_pv=max(1, multipv),
        )
        lines: list[AnalysisLine] = []
        source_lines = result.multipv or ([(result.best_move, result.score, result.pv)] if result.best_move is not None else [])
        for index, (move, score, pv) in enumerate(source_lines):
            mate_in = Searcher._mate_distance(score)
            score_cp = None if mate_in is not None else score
            pv_uci: list[str] = []
            temp = working.copy()
            for pv_move in pv:
                if pv_move not in temp.legal_moves():
                    break
                pv_uci.append(temp.uci_for_move(pv_move))
                temp.make_move(pv_move)
            lines.append(
                AnalysisLine(
                    multipv=index + 1,
                    depth=result.depth,
                    score_cp=score_cp,
                    mate_in=mate_in,
                    pv=pv_uci,
                    nodes=result.nodes,
                    nps=result.nps,
                    time_ms=result.time_ms,
                )
            )
        top = lines[0] if lines else None
        return EngineAnalysis(
            engine=ORIGINAL_MODEL,
            best_move=working.uci_for_move(result.best_move) if result.best_move is not None else None,
            score_cp=top.score_cp if top else None,
            mate_in=top.mate_in if top else None,
            depth=result.depth,
            lines=lines,
            nodes=result.nodes,
            time_ms=result.time_ms,
        )

    def stop(self) -> None:
        self._stopped = True
        self.searcher.stopped = True

    def close(self) -> None:
        self._started = False
        self.searcher.clear_tables()


__all__ = ["NativeEngine"]
