"""Common engine interface and factory used by all services and interfaces."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from .board import Board
from chess_project.i18n import t

ORIGINAL_MODEL = "original"
STOCKFISH_ENGINE = "stockfish"
ENGINE_LABELS = {
    ORIGINAL_MODEL: "Original model",
    STOCKFISH_ENGINE: "Stockfish",
}
ENGINE_LABELS_VI = {
    ORIGINAL_MODEL: "Mô hình gốc",
    STOCKFISH_ENGINE: "Stockfish",
}
STOCKFISH_INSTALL_MESSAGE = t("engine.missing_stockfish")


def stockfish_install_message() -> str:
    return t("engine.missing_stockfish")


def normalize_engine_name(name: str | None) -> str:
    cleaned = (name or "").strip().lower()
    if cleaned in {STOCKFISH_ENGINE, "sf"}:
        return STOCKFISH_ENGINE
    if cleaned in {ORIGINAL_MODEL, "builtin", "built-in", "native", "original_model", "original model", "mô hình gốc"}:
        return ORIGINAL_MODEL
    return ORIGINAL_MODEL


def _normalize_preference(name: str | None) -> str:
    """Normalize a selection/factory preference, treating ``auto`` as Stockfish."""
    cleaned = (name or "").strip().lower()
    if cleaned == "auto":
        return STOCKFISH_ENGINE
    return normalize_engine_name(name)


def _validated_binary(binary: str | None) -> str | None:
    """Return a resolved path when an explicit binary passes the UCI handshake."""
    if not binary:
        return None
    from .stockfish.adapter import probe_stockfish_binary

    info = probe_stockfish_binary(binary)
    return info.path if info is not None else None


def engine_label(name: str | None, *, vietnamese: bool = True) -> str:
    normalized = normalize_engine_name(name)
    if normalized == STOCKFISH_ENGINE:
        return t("engine.stockfish")
    return t("engine.original")


@dataclass(slots=True)
class AnalysisLine:
    multipv: int
    depth: int
    score_cp: int | None
    mate_in: int | None
    pv: list[str] = field(default_factory=list)
    nodes: int = 0
    nps: int = 0
    time_ms: int = 0

    @property
    def score_text(self) -> str:
        if self.mate_in is not None:
            return f"#{self.mate_in}" if self.mate_in >= 0 else f"#-{abs(self.mate_in)}"
        score = self.score_cp or 0
        return f"{score / 100:+.2f}"


@dataclass(slots=True)
class EngineAnalysis:
    engine: str
    best_move: str | None
    score_cp: int | None
    mate_in: int | None
    depth: int
    lines: list[AnalysisLine] = field(default_factory=list)
    nodes: int = 0
    time_ms: int = 0
    error: str | None = None

    @property
    def engine_label(self) -> str:
        return ENGINE_LABELS.get(self.engine, self.engine)

    @property
    def score_text(self) -> str:
        if self.mate_in is not None:
            return f"#{self.mate_in}" if self.mate_in >= 0 else f"#-{abs(self.mate_in)}"
        score = self.score_cp or 0
        return f"{score / 100:+.2f}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "engine": self.engine,
            "engine_label": self.engine_label,
            "best_move": self.best_move,
            "score_cp": self.score_cp,
            "mate_in": self.mate_in,
            "score_text": self.score_text,
            "depth": self.depth,
            "nodes": self.nodes,
            "time_ms": self.time_ms,
            "error": self.error,
            "lines": [
                {
                    "multipv": line.multipv,
                    "depth": line.depth,
                    "score_cp": line.score_cp,
                    "mate_in": line.mate_in,
                    "score_text": line.score_text,
                    "pv": line.pv,
                    "nodes": line.nodes,
                    "nps": line.nps,
                    "time_ms": line.time_ms,
                }
                for line in self.lines
            ],
        }


class EngineBase(ABC):
    """Unified lifecycle and analysis interface for every engine."""

    name: str = ORIGINAL_MODEL
    label: str = "Mô hình gốc"

    @abstractmethod
    def start(self) -> None:
        """Start or initialize the engine."""

    @abstractmethod
    def set_position(self, fen: str, moves: list[str] | None = None) -> None:
        """Set the current position."""

    @abstractmethod
    def set_strength(self, level: int, elo: int | None = None) -> None:
        """Configure playing strength for bot games."""

    @abstractmethod
    def best_move(
        self,
        board: Board | None = None,
        *,
        depth: int | None = None,
        movetime_ms: int | None = None,
    ) -> str | None:
        """Return the best move in UCI notation."""

    @abstractmethod
    def analyse(
        self,
        board: Board | None = None,
        *,
        depth: int | None = None,
        movetime_ms: int | None = None,
        multipv: int = 1,
        nodes: int | None = None,
    ) -> EngineAnalysis:
        """Analyze the current or supplied position, with MultiPV support."""

    @abstractmethod
    def stop(self) -> None:
        """Stop any current computation."""

    @abstractmethod
    def close(self) -> None:
        """Release resources and shut down cleanly."""

    def __enter__(self) -> "EngineBase":
        self.start()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()


def _resolve_stockfish(config_path: str | None) -> tuple[str | None, str]:
    from .stockfish.adapter import find_usable_stockfish_binary

    return find_usable_stockfish_binary(config_path)


def engine_available(engine_name: str, config_path: str | None = None) -> tuple[bool, str | None, str]:
    normalized = _normalize_preference(engine_name)
    if normalized == ORIGINAL_MODEL:
        return True, None, "builtin"
    binary, source = _resolve_stockfish(config_path)
    return binary is not None, binary, source


def select_engine(
    preference: str | None = "stockfish",
    *,
    config_path: str | None = None,
    binary: str | None = None,
) -> tuple[str, str | None, str | None]:
    """Select an engine, defaulting to Stockfish when available.

    Returns (engine_name, fallback_message, binary_path). If Stockfish is
    requested but unavailable, falls back to the Original model with a clear
    Vietnamese message.
    """
    normalized = _normalize_preference(preference or STOCKFISH_ENGINE)
    if normalized == STOCKFISH_ENGINE:
        resolved = _validated_binary(binary) or _resolve_stockfish(config_path)[0]
        if resolved is not None:
            return STOCKFISH_ENGINE, None, resolved
        return ORIGINAL_MODEL, stockfish_install_message(), None
    return ORIGINAL_MODEL, None, None


def create_engine(
    name: str | None = "stockfish",
    *,
    config_path: str | None = None,
    fallback: bool = True,
    binary: str | None = None,
    strength: Any = None,
    **kwargs: Any,
) -> EngineBase:
    """Create an engine implementing EngineBase.

    With fallback=True (default), an unavailable Stockfish transparently falls
    back to the Original model so callers never crash.
    """
    normalized = _normalize_preference(name or STOCKFISH_ENGINE)
    if normalized == STOCKFISH_ENGINE:
        resolved = _validated_binary(binary) or _resolve_stockfish(config_path)[0]
        if resolved is not None:
            from .stockfish.adapter import StockfishEngine

            if strength is not None:
                kwargs.setdefault("strength", strength)
            return StockfishEngine(resolved, **kwargs)
        if not fallback:
            raise FileNotFoundError(stockfish_install_message())
    from .native_engine import NativeEngine

    return NativeEngine(**kwargs)


def available_engines(config_path: str | None = None) -> list[dict[str, Any]]:
    """Describe engine choices for UI selectors."""
    from .stockfish.adapter import discover_stockfish_binaries

    stockfish_ok, binary, source = engine_available(STOCKFISH_ENGINE, config_path)
    binaries = [item.to_dict() for item in discover_stockfish_binaries(config_path)] if stockfish_ok else []
    return [
        {
            "id": ORIGINAL_MODEL,
            "label": ENGINE_LABELS[ORIGINAL_MODEL],
            "label_vi": ENGINE_LABELS_VI[ORIGINAL_MODEL],
            "available": True,
            "message": None,
        },
        {
            "id": STOCKFISH_ENGINE,
            "label": ENGINE_LABELS[STOCKFISH_ENGINE],
            "label_vi": ENGINE_LABELS_VI[STOCKFISH_ENGINE],
            "available": stockfish_ok,
            "binary": binary,
            "source": source,
            "binaries": binaries,
            "message": None if stockfish_ok else stockfish_install_message(),
        },
    ]


__all__ = [
    "ORIGINAL_MODEL",
    "STOCKFISH_ENGINE",
    "ENGINE_LABELS",
    "ENGINE_LABELS_VI",
    "STOCKFISH_INSTALL_MESSAGE",
    "AnalysisLine",
    "EngineAnalysis",
    "EngineBase",
    "normalize_engine_name",
    "engine_available",
    "select_engine",
    "create_engine",
    "available_engines",
]
