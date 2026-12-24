"""Background Qt workers for engine calls and game review.

Engines run outside the GUI thread. Each worker creates and closes its own
EngineBase instance through the shared factory, so the original model and
Stockfish share the exact same lifecycle contract and a crashed or slow engine
never blocks the window.
"""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QThread, pyqtSignal

from chess_project.engine.analysis import analyze_game, hint_from_engine
from chess_project.engine.base import create_engine, normalize_engine_name, select_engine
from chess_project.engine.board import Board
from chess_project.engine.stockfish.adapter import StockfishStrength
from chess_project.services.bots import BOTS_BY_LEVEL
from chess_project.i18n import t


class EngineWorker(QThread):
    """Generic worker executing one engine operation in a background thread."""

    finishedResult = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(
        self,
        task: dict[str, Any],
        *,
        config_path: str | None = None,
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self.task = dict(task)
        self.config_path = config_path
        self.engine: Any = None
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True
        engine = self.engine
        if engine is not None:
            try:
                engine.stop()
            except Exception:
                pass

    def _resolve_engine(self) -> tuple[str, str | None]:
        requested = normalize_engine_name(str(self.task.get("engine") or "stockfish"))
        selected, message, _binary = select_engine(
            requested,
            config_path=self.config_path,
            binary=self.task.get("binary"),
        )
        return selected, message

    def _strength(self) -> StockfishStrength:
        raw = self.task.get("strength")
        if isinstance(raw, StockfishStrength):
            return raw
        if isinstance(raw, dict):
            return StockfishStrength.from_dict(raw)
        return StockfishStrength()

    def run(self) -> None:  # noqa: D401 - QThread API
        try:
            result = self._execute()
            if not self._cancelled:
                self.finishedResult.emit(result)
        except Exception as exc:
            if not self._cancelled:
                self.failed.emit(str(exc) or "Bộ máy gặp lỗi.")

    def _execute(self) -> dict[str, Any]:
        mode = str(self.task.get("mode") or "analyse")
        selected, fallback_message = self._resolve_engine()
        if mode == "best_move":
            return self._best_move(selected, fallback_message)
        if mode == "hint":
            return self._hint(selected, fallback_message)
        if mode == "review":
            return self._review(selected, fallback_message)
        return self._analyse(selected, fallback_message)

    def _best_move(self, selected: str, fallback_message: str | None) -> dict[str, Any]:
        board = Board(str(self.task.get("fen") or ""), chess960=bool(self.task.get("chess960", False)))
        level = int(self.task.get("level") or 3)
        profile = BOTS_BY_LEVEL.get(max(1, min(8, level)), BOTS_BY_LEVEL[3])
        strength = self._strength()
        if not self.task.get("strength"):
            strength = StockfishStrength(
                mode="elo",
                elo=int(self.task.get("elo") or profile.elo),
                skill=max(0, min(20, (profile.level - 1) * 3)),
                depth=int(self.task.get("depth") or profile.depth),
                movetime_ms=int(self.task.get("movetime_ms") or profile.movetime_ms),
                threads=max(0, int(self.task.get("threads") or 0)),
                hash_mb=max(1, int(self.task.get("hash_mb") or 128)),
            )
        engine = create_engine(
            selected,
            config_path=self.config_path,
            binary=self.task.get("binary"),
            strength=strength if selected == "stockfish" else None,
        )
        self.engine = engine
        try:
            engine.start()
            if selected == "stockfish" and hasattr(engine, "configure_strength"):
                engine.configure_strength(strength)
            else:
                engine.set_strength(profile.level, elo=self.task.get("elo") or profile.elo)
            search_depth = strength.depth
            search_movetime = strength.movetime_ms
            if search_depth is None and strength.mode != "full":
                search_depth = int(self.task.get("depth") or profile.depth)
            if search_movetime is None and strength.mode != "full":
                search_movetime = int(self.task.get("movetime_ms") or profile.movetime_ms)
            if search_depth is None and self.task.get("depth"):
                search_depth = int(self.task["depth"])
            if search_movetime is None and self.task.get("movetime_ms"):
                search_movetime = int(self.task["movetime_ms"])
            move_uci = engine.best_move(
                board,
                depth=search_depth,
                movetime_ms=search_movetime,
            )
            return {
                "mode": "best_move",
                "engine": engine.name,
                "engine_label": t("engine.stockfish") if engine.name == "stockfish" else t("engine.original"),
                "engine_version": getattr(engine, "id_name", ""),
                "best_move": move_uci,
                "fallback_message": fallback_message,
            }
        finally:
            self.engine = None
            engine.close()

    def _hint(self, selected: str, fallback_message: str | None) -> dict[str, Any]:
        board = Board(str(self.task.get("fen") or ""), chess960=bool(self.task.get("chess960", False)))
        hint = hint_from_engine(
            board,
            preference=selected,
            binary=self.task.get("binary"),
            depth=int(self.task.get("depth") or 4),
            movetime_ms=int(self.task.get("movetime_ms") or 500),
            multi_pv=int(self.task.get("multipv") or 3),
            config_path=self.config_path,
        )
        hint["engine_label"] = t("engine.stockfish") if hint.get("engine") == "stockfish" else t("engine.original")
        hint["fallback_message"] = fallback_message
        return hint

    def _analyse(self, selected: str, fallback_message: str | None) -> dict[str, Any]:
        board = Board(str(self.task.get("fen") or ""), chess960=bool(self.task.get("chess960", False)))
        strength = self._strength()
        engine = create_engine(
            selected,
            config_path=self.config_path,
            binary=self.task.get("binary"),
            strength=strength if selected == "stockfish" else None,
        )
        self.engine = engine
        try:
            engine.start()
            if selected == "stockfish" and hasattr(engine, "configure_strength"):
                engine.configure_strength(strength)
            analysis = engine.analyse(
                board,
                depth=strength.depth or int(self.task.get("depth") or 8),
                movetime_ms=strength.movetime_ms or int(self.task.get("movetime_ms") or 600),
                multipv=max(1, int(self.task.get("multipv") or 3)),
            )
            payload = analysis.to_dict()
            lines = []
            for index, line in enumerate(payload.get("lines", [])):
                pv = list(line.get("pv") or [])
                first = pv[0] if pv else ""
                san = first
                if first:
                    try:
                        san = board.move_to_san(board.parse_uci(first))
                    except ValueError:
                        san = first
                lines.append(
                    {
                        **line,
                        "uci": first,
                        "san": san,
                        "multipv": line.get("multipv") or index + 1,
                    }
                )
            payload["lines"] = lines
            payload["engine"] = analysis.engine
            payload["engine_label"] = t("engine.stockfish") if analysis.engine == "stockfish" else t("engine.original")
            payload["engine_version"] = getattr(engine, "id_name", "")
            payload["fallback_message"] = fallback_message
            payload["fen"] = board.fen()
            return payload
        finally:
            self.engine = None
            engine.close()

    def _review(self, selected: str, fallback_message: str | None) -> dict[str, Any]:
        start_fen = str(self.task.get("start_fen") or "")
        moves = [str(move) for move in self.task.get("moves_uci") or []]
        analysis = analyze_game(
            start_fen,
            moves,
            depth=int(self.task.get("depth") or 5),
            movetime_ms=int(self.task.get("movetime_ms") or 220),
            engine_preference=selected,
            config_path=self.config_path,
            binary=self.task.get("binary"),
            strength=self._strength() if selected == "stockfish" else None,
        )
        return {
            "mode": "review",
            "engine": analysis.engine,
            "engine_label": t("engine.stockfish") if analysis.engine == "stockfish" else t("engine.original"),
            "fallback_message": fallback_message or analysis.engine_message,
            "white_accuracy": analysis.white_accuracy,
            "black_accuracy": analysis.black_accuracy,
            "opening_name": analysis.opening_name,
            "summary": analysis.summary,
            "eval_graph": analysis.eval_graph,
            "moves": [
                {
                    "ply": report.ply,
                    "move_number": report.move_number,
                    "color": report.color,
                    "uci": report.uci,
                    "san": report.san,
                    "classification": report.classification,
                    "classification_vi": report.classification_vi,
                    "loss_cp": report.loss_cp,
                    "eval_before": report.eval_before,
                    "eval_after": report.eval_after,
                    "best_uci": report.best_uci,
                    "best_san": report.best_san,
                    "best_eval": report.best_eval,
                    "accuracy": report.accuracy,
                    "explanation": report.explanation,
                    "pv": report.pv,
                    "top_moves": report.top_moves,
                    "engine": report.engine,
                }
                for report in analysis.moves
            ],
        }


__all__ = ["EngineWorker"]
