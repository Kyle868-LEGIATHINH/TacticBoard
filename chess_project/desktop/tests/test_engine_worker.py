"""Engine worker tests for both the Original model and mock Stockfish."""

from __future__ import annotations

import pytest

from chess_project.desktop.workers.engine_worker import EngineWorker
from chess_project.engine.base import ORIGINAL_MODEL, STOCKFISH_ENGINE
from chess_project.engine.constants import START_FEN


def _run_worker(qapp, task: dict, config_path: str | None = None) -> dict:
    worker = EngineWorker(task, config_path=config_path)
    results: list[dict] = []
    errors: list[str] = []
    worker.finishedResult.connect(results.append)
    worker.failed.connect(errors.append)
    worker.start()
    assert worker.wait(20_000)
    qapp.processEvents()
    assert errors == [], errors
    assert len(results) == 1
    return results[0]


def test_worker_best_move_original(qapp, context) -> None:
    result = _run_worker(
        qapp,
        {
            "mode": "best_move",
            "engine": ORIGINAL_MODEL,
            "fen": START_FEN,
            "depth": 2,
            "movetime_ms": 120,
            "level": 2,
        },
        context.config_path,
    )
    assert result["engine"] == ORIGINAL_MODEL
    assert result["engine_label"] == "Mô hình gốc"
    assert result["best_move"]


def test_worker_analyse_original_multipv(qapp, context) -> None:
    result = _run_worker(
        qapp,
        {
            "mode": "analyse",
            "engine": ORIGINAL_MODEL,
            "fen": START_FEN,
            "depth": 2,
            "movetime_ms": 150,
            "multipv": 3,
        },
        context.config_path,
    )
    assert result["engine"] == ORIGINAL_MODEL
    assert result["lines"]
    assert len(result["lines"]) <= 3
    assert result["lines"][0]["uci"]


def test_worker_hint_original(qapp, context) -> None:
    result = _run_worker(
        qapp,
        {
            "mode": "hint",
            "engine": ORIGINAL_MODEL,
            "fen": START_FEN,
            "depth": 2,
            "movetime_ms": 150,
            "multipv": 3,
        },
        context.config_path,
    )
    assert result["engine"] == ORIGINAL_MODEL
    assert result["best_uci"]
    assert result["from"] and result["to"]
    assert result.get("explanation")


def test_worker_review_original(qapp, context) -> None:
    result = _run_worker(
        qapp,
        {
            "mode": "review",
            "engine": ORIGINAL_MODEL,
            "start_fen": START_FEN,
            "moves_uci": ["e2e4", "e7e5", "g1f3"],
            "depth": 2,
            "movetime_ms": 100,
        },
        context.config_path,
    )
    assert result["engine"] == ORIGINAL_MODEL
    assert len(result["moves"]) == 3
    assert result["eval_graph"]
    assert result["white_accuracy"] >= 0
    assert result["black_accuracy"] >= 0


def test_worker_uses_mock_stockfish(qapp, context, mock_stockfish) -> None:
    result = _run_worker(
        qapp,
        {
            "mode": "analyse",
            "engine": STOCKFISH_ENGINE,
            "fen": START_FEN,
            "depth": 6,
            "movetime_ms": 100,
            "multipv": 2,
        },
        str(context.config_path),
    )
    assert result["engine"] == STOCKFISH_ENGINE
    assert result["engine_label"] == "Stockfish"
    assert result["best_move"] == "e2e4"
    assert result["score_cp"] == 42
    assert len(result["lines"]) == 2


def test_worker_falls_back_with_message_when_stockfish_missing(
    qapp, context, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.delenv("STOCKFISH_PATH", raising=False)
    monkeypatch.setattr("shutil.which", lambda _name: None)
    result = _run_worker(
        qapp,
        {
            "mode": "analyse",
            "engine": STOCKFISH_ENGINE,
            "fen": START_FEN,
            "depth": 2,
            "movetime_ms": 100,
            "multipv": 1,
        },
        str(tmp_path / "missing.json"),
    )
    assert result["engine"] == ORIGINAL_MODEL
    assert result["fallback_message"]
    assert "Stockfish" in result["fallback_message"]
