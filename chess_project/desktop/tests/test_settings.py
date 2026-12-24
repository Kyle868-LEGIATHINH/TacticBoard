"""Tests for persisted desktop settings and engine selection logic."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from chess_project.desktop.app import config as config_module
from chess_project.desktop.app.config import DesktopSettings, load_settings, save_settings
from chess_project.desktop.app.context import AppContext
from chess_project.desktop.pages.settings_page import SettingsPage
from chess_project.engine.base import ORIGINAL_MODEL, STOCKFISH_ENGINE


def test_settings_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "desktop-settings.json"
    monkeypatch.setattr(config_module, "SETTINGS_FILE", target)
    settings = DesktopSettings(
        board_theme="forest",
        piece_set="neon",
        light_mode=True,
        accent_theme="amber",
        analysis_engine="original",
        sound=False,
        auto_promote=True,
    )
    save_settings(settings)
    loaded = load_settings()
    assert loaded.board_theme == "forest"
    assert loaded.piece_set == "neon"
    assert loaded.light_mode is True
    assert loaded.accent_theme == "amber"
    assert loaded.analysis_engine == "original"
    assert loaded.sound is False
    assert loaded.auto_promote is True


def test_settings_ignores_invalid_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "desktop-settings.json"
    target.write_text("{bad json", encoding="utf-8")
    monkeypatch.setattr(config_module, "SETTINGS_FILE", target)
    loaded = load_settings()
    assert loaded.analysis_engine == "auto"


def test_context_default_engine_auto_falls_back_without_stockfish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("STOCKFISH_PATH", raising=False)
    monkeypatch.setattr("shutil.which", lambda _name: None)
    ctx = AppContext.create(
        db_path=":memory:",
        config_path=tmp_path / "missing.json",
        settings=DesktopSettings(analysis_engine="auto"),
    )
    try:
        assert ctx.stockfish_available is False
        assert ctx.default_engine == ORIGINAL_MODEL
        selected, message, fallback = ctx.selected_engine()
        assert selected == ORIGINAL_MODEL
        assert fallback is True
        assert message and "Stockfish" in message
    finally:
        ctx.close()


def test_context_default_engine_prefers_stockfish_when_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mock_stockfish: Path
) -> None:
    ctx = AppContext.create(
        db_path=":memory:",
        config_path=tmp_path / "missing.json",
        settings=DesktopSettings(analysis_engine="auto"),
    )
    try:
        assert ctx.stockfish_available is True
        assert ctx.default_engine == STOCKFISH_ENGINE
        selected, message, fallback = ctx.selected_engine()
        assert selected == STOCKFISH_ENGINE
        assert message is None
        assert fallback is False
    finally:
        ctx.close()


def test_settings_page_refresh_keeps_stockfish_for_auto(
    qapp, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mock_stockfish: Path
) -> None:
    from chess_project.desktop.app.notifications import NotificationBus

    ctx = AppContext.create(
        db_path=":memory:",
        config_path=tmp_path / "missing.json",
        settings=DesktopSettings(analysis_engine="auto", sound=False),
    )
    page = SettingsPage(ctx, NotificationBus())
    try:
        assert page.engine_selector.current_engine() == STOCKFISH_ENGINE
        page.board_combo.setCurrentIndex(page.board_combo.findData("forest"))
        page.piece_combo.setCurrentIndex(page.piece_combo.findData("neon"))
        page.light_check.setChecked(True)
        page.engine_selector.select(ORIGINAL_MODEL)
        changed: list[bool] = []
        page.settingsChanged.connect(lambda: changed.append(True))
        page.save()
        assert ctx.settings.board_theme == "forest"
        assert ctx.settings.piece_set == "neon"
        assert ctx.settings.light_mode is True
        assert ctx.settings.analysis_engine == ORIGINAL_MODEL
        assert changed == [True]
    finally:
        page.shutdown()
        ctx.close()


def test_save_preferences_updates_logged_in_user(
    qapp, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from chess_project.desktop.app.notifications import NotificationBus

    monkeypatch.setattr("chess_project.desktop.app.context.save_settings", lambda _settings: None)
    ctx = AppContext.create(
        db_path=":memory:",
        config_path=tmp_path / "missing.json",
        settings=DesktopSettings(analysis_engine="original", sound=False),
    )
    try:
        ctx.register("user_one", "user_one@example.com", "matkhau1234", "User One")
        page = SettingsPage(ctx, NotificationBus())
        page.light_check.setChecked(True)
        page.sound_check.setChecked(False)
        page.save()
        user = ctx.refresh_user()
        assert user is not None
        assert user["analysis_engine"] == ORIGINAL_MODEL
        assert user["sound"] is False
        page.shutdown()
    finally:
        ctx.close()
