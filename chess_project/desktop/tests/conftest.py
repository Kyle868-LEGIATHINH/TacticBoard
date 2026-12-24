"""Shared Qt fixtures for the offscreen desktop test-suite."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NEON_CHESS_NO_STOCKFISH_DISCOVERY", "1")

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt6.QtWidgets import QApplication  # noqa: E402

from chess_project.desktop.app.config import DesktopSettings  # noqa: E402
from chess_project.desktop.app.context import AppContext  # noqa: E402
from chess_project.desktop.app.notifications import NotificationBus  # noqa: E402
from chess_project.desktop.app.sound import SoundManager  # noqa: E402


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(["pytest-desktop"])
    app.setStyle("Fusion")
    return app


@pytest.fixture
def context(tmp_path: Path) -> AppContext:
    config = tmp_path / "stockfish.json"
    settings = DesktopSettings(analysis_engine="original", sound=False, animation=False)
    ctx = AppContext.create(db_path=":memory:", config_path=config, settings=settings)
    yield ctx
    ctx.close()


@pytest.fixture
def notifications(qapp: QApplication) -> NotificationBus:
    return NotificationBus()


@pytest.fixture
def sound() -> SoundManager:
    return SoundManager(enabled=False)


@pytest.fixture
def mock_stockfish(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    mock_binary = ROOT / "chess_project" / "tests" / "mock_uci.py"
    wrapper = tmp_path / "mock-stockfish"
    wrapper.write_text(
        f"#!/bin/sh\nexec {sys.executable} {mock_binary}\n",
        encoding="utf-8",
    )
    wrapper.chmod(0o755)
    monkeypatch.setenv("STOCKFISH_PATH", str(wrapper))
    return wrapper
