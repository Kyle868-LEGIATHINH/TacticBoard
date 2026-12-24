"""Tests for the common engine interface, factory, selector and Stockfish adapter."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("NEON_CHESS_NO_STOCKFISH_DISCOVERY", "1")

from chess_project.engine import Board
from chess_project.engine.base import (
    ORIGINAL_MODEL,
    STOCKFISH_ENGINE,
    STOCKFISH_INSTALL_MESSAGE,
    EngineBase,
    available_engines,
    create_engine,
    engine_available,
    engine_label,
    normalize_engine_name,
    select_engine,
)
from chess_project.engine.native_engine import NativeEngine
from chess_project.engine.stockfish.adapter import (
    StockfishEngine,
    StockfishUnavailable,
    find_stockfish_binary,
)

MOCK_BINARY = Path(__file__).with_name("mock_uci.py")


@pytest.fixture
def mock_stockfish(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    wrapper = tmp_path / "mock-stockfish"
    wrapper.write_text(f"#!/bin/sh\nexec {sys.executable} {MOCK_BINARY}\n", encoding="utf-8")
    wrapper.chmod(0o755)
    monkeypatch.setenv("STOCKFISH_PATH", str(wrapper))
    return wrapper


def test_factory_returns_original_when_requested() -> None:
    engine = create_engine(ORIGINAL_MODEL)
    assert isinstance(engine, EngineBase)
    assert isinstance(engine, NativeEngine)
    with engine:
        analysis = engine.analyse(Board(), depth=2, movetime_ms=100, multipv=2)
        assert analysis.engine == ORIGINAL_MODEL
        assert analysis.best_move is not None
        assert len(analysis.lines) >= 1


def test_factory_falls_back_to_original_when_stockfish_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("STOCKFISH_PATH", raising=False)
    monkeypatch.setattr("shutil.which", lambda name: None)
    engine = create_engine(STOCKFISH_ENGINE, config_path=str(tmp_path / "missing.json"))
    assert isinstance(engine, NativeEngine)


def test_selector_defaults_to_stockfish_when_available(mock_stockfish: Path) -> None:
    selected, message, binary = select_engine(STOCKFISH_ENGINE)
    assert selected == STOCKFISH_ENGINE
    assert message is None
    assert binary == str(mock_stockfish)


def test_selector_falls_back_with_vietnamese_message(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("STOCKFISH_PATH", raising=False)
    monkeypatch.setattr("shutil.which", lambda name: None)
    selected, message, binary = select_engine(STOCKFISH_ENGINE, config_path=str(tmp_path / "none.json"))
    assert selected == ORIGINAL_MODEL
    assert binary is None
    assert message == STOCKFISH_INSTALL_MESSAGE
    assert "Stockfish" in message and "Không tìm thấy" in message


def test_binary_lookup_order_config_env_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mock_stockfish: Path) -> None:
    config_binary = tmp_path / "from-config"
    config_binary.write_text("#!/bin/sh\n", encoding="utf-8")
    config_binary.chmod(0o755)
    config = tmp_path / "stockfish.json"
    config.write_text('{"stockfish_path": "' + str(config_binary) + '"}', encoding="utf-8")
    binary, source = find_stockfish_binary(str(config))
    assert binary == str(config_binary)
    assert source.startswith("config:")
    # Remove config, env var should win over PATH.
    monkeypatch.setattr("shutil.which", lambda name: "/from/path")
    binary, source = find_stockfish_binary(str(tmp_path / "absent.json"))
    assert binary == str(mock_stockfish)
    assert source == "STOCKFISH_PATH"
    # Remove env var, PATH should win.
    monkeypatch.delenv("STOCKFISH_PATH", raising=False)
    binary, source = find_stockfish_binary(str(tmp_path / "absent.json"))
    assert binary == "/from/path"
    assert source == "PATH"


def test_stockfish_adapter_with_mock_process(mock_stockfish: Path) -> None:
    engine = StockfishEngine(str(mock_stockfish))
    engine.start()
    try:
        assert engine.strength_bounds()["UCI_Elo"]["min"] == 800
        assert engine.strength_bounds()["UCI_Elo"]["max"] == 2850
        engine.set_strength(4, elo=9999)
        analysis = engine.analyse(Board(), depth=8, movetime_ms=50, multipv=2)
        assert analysis.engine == STOCKFISH_ENGINE
        assert analysis.best_move == "e2e4"
        assert analysis.score_cp == 42
        assert analysis.depth == 12
        assert len(analysis.lines) == 2
        assert analysis.lines[0].pv[0] == "e2e4"
    finally:
        engine.close()


def test_stockfish_adapter_restarts_after_crash(mock_stockfish: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MOCK_UCI_CRASH_ON_GO", "1")
    engine = StockfishEngine(str(mock_stockfish))
    engine.start()
    try:
        with pytest.raises(StockfishUnavailable):
            engine.analyse(Board(), depth=4, movetime_ms=20)
        monkeypatch.delenv("MOCK_UCI_CRASH_ON_GO")
        analysis = engine.analyse(Board(), depth=4, movetime_ms=20)
        assert analysis.best_move == "e2e4"
    finally:
        engine.close()


def test_available_engines_reports_stockfish_state(mock_stockfish: Path) -> None:
    engines = available_engines()
    by_id = {item["id"]: item for item in engines}
    assert by_id[ORIGINAL_MODEL]["available"] is True
    assert by_id[STOCKFISH_ENGINE]["available"] is True
    assert by_id[STOCKFISH_ENGINE]["binary"] == str(mock_stockfish)


def test_engine_name_normalization_and_labels() -> None:
    assert normalize_engine_name("Mô hình gốc") == ORIGINAL_MODEL
    assert normalize_engine_name("builtin") == ORIGINAL_MODEL
    assert normalize_engine_name("sf") == STOCKFISH_ENGINE
    assert normalize_engine_name("unknown") == ORIGINAL_MODEL
    assert engine_label(ORIGINAL_MODEL) == "Mô hình gốc"
    assert engine_label(STOCKFISH_ENGINE, vietnamese=False) == "Stockfish"
