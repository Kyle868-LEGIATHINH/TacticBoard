"""Tests for the reusable engine selector and availability fallbacks."""

from __future__ import annotations

from chess_project.desktop.widgets.engine_selector import EngineSelector
from chess_project.engine.base import ORIGINAL_MODEL, STOCKFISH_ENGINE


def _engines(stockfish_available: bool, message: str | None = None) -> list[dict[str, object]]:
    return [
        {
            "id": ORIGINAL_MODEL,
            "label_vi": "Mô hình gốc",
            "available": True,
            "message": None,
        },
        {
            "id": STOCKFISH_ENGINE,
            "label_vi": "Stockfish",
            "available": stockfish_available,
            "message": message,
        },
    ]


def test_selector_disables_unavailable_stockfish_and_falls_back(qapp) -> None:
    message = "Không tìm thấy Stockfish. Hãy cài Stockfish."
    selector = EngineSelector(_engines(False, message), selected=STOCKFISH_ENGINE)
    assert selector.current_engine() == ORIGINAL_MODEL
    model = selector.combo.model()
    index = selector.combo.findData(STOCKFISH_ENGINE)
    assert index >= 0
    item = model.item(index) if model is not None else None
    assert item is not None and item.isEnabled() is False
    assert message in selector.message.text()
    selector.select(STOCKFISH_ENGINE)
    assert selector.current_engine() == ORIGINAL_MODEL


def test_selector_emits_changes_when_available(qapp) -> None:
    selector = EngineSelector(_engines(True), selected=ORIGINAL_MODEL)
    emitted: list[str] = []
    selector.engineChanged.connect(emitted.append)
    selector.select(STOCKFISH_ENGINE)
    assert selector.current_engine() == STOCKFISH_ENGINE
    assert emitted == [STOCKFISH_ENGINE]
    assert selector.message.text() == ""


def test_selector_select_unknown_falls_back(qapp) -> None:
    selector = EngineSelector(_engines(True), selected=STOCKFISH_ENGINE)
    selector.select("khong-ton-tai")
    assert selector.current_engine() == ORIGINAL_MODEL


def test_selector_can_disable_single_engine(qapp) -> None:
    selector = EngineSelector(_engines(True), selected=ORIGINAL_MODEL)
    selector.set_engine_enabled(STOCKFISH_ENGINE, False)
    model = selector.combo.model()
    index = selector.combo.findData(STOCKFISH_ENGINE)
    item = model.item(index) if model is not None else None
    assert item is not None and item.isEnabled() is False


def test_selector_full_missing_stockfish_shows_message_and_tooltips(qapp) -> None:
    message = "Stockfish is not installed. Install Stockfish or set STOCKFISH_PATH."
    selector = EngineSelector(_engines(False, message), selected=STOCKFISH_ENGINE)
    assert selector.current_engine() == ORIGINAL_MODEL
    assert selector.message.text() == message
    assert selector.message.toolTip() == message
    assert selector.combo.toolTip() == message
    assert selector.toolTip() == message


def test_selector_compact_missing_stockfish_keeps_full_tooltip(qapp) -> None:
    message = "Stockfish is not installed. Install Stockfish or set STOCKFISH_PATH."
    selector = EngineSelector(
        _engines(False, message),
        selected=STOCKFISH_ENGINE,
        compact=True,
    )
    assert selector.current_engine() == ORIGINAL_MODEL
    assert selector.message.text() != message
    assert "STOCKFISH_PATH" in selector.message.text()
    assert selector.message.toolTip() == message
    assert selector.combo.toolTip() == message
    assert selector.toolTip() == message
