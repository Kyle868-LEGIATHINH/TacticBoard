"""Regression tests for the remaining desktop bugs and settings persistence."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from chess_project.desktop.app import config as config_module
from chess_project.desktop.app.config import DesktopSettings, load_settings, save_settings
from chess_project.desktop.pages.play_page import PlayPage
from chess_project.desktop.widgets.stockfish_controls import (
    StockfishStrengthWidget,
    StockfishVersionWidget,
)
from chess_project.engine.base import ORIGINAL_MODEL, STOCKFISH_ENGINE, create_engine, select_engine
from chess_project.engine.native_engine import NativeEngine
from chess_project.engine.stockfish.adapter import StockfishUnavailable, add_stockfish_binary
from chess_project.services.game_service import GameError


def test_settings_roundtrip_engine_animation_and_bot_fields(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "desktop-settings.json"
    monkeypatch.setattr(config_module, "SETTINGS_FILE", target)
    settings = DesktopSettings(
        analysis_engine="auto",
        stockfish_binary="/opt/homebrew/bin/stockfish",
        stockfish_version="Stockfish 17",
        strength_mode="elo",
        strength_elo=1500,
        strength_skill=7,
        strength_depth=10,
        strength_movetime_ms=250,
        strength_threads=2,
        strength_hash_mb=256,
        animation_mode="fast",
        particles=False,
        bot_speed="slow",
        bot_seed=42,
    )
    save_settings(settings)
    loaded = load_settings()
    assert loaded.analysis_engine == "auto"
    assert loaded.stockfish_binary == "/opt/homebrew/bin/stockfish"
    assert loaded.stockfish_version == "Stockfish 17"
    assert loaded.strength_mode == "elo"
    assert loaded.strength_elo == 1500
    assert loaded.strength_skill == 7
    assert loaded.strength_depth == 10
    assert loaded.strength_movetime_ms == 250
    assert loaded.strength_threads == 2
    assert loaded.strength_hash_mb == 256
    assert loaded.animation_mode == "fast"
    assert loaded.particles is False
    assert loaded.bot_speed == "slow"
    assert loaded.bot_seed == 42


def test_strength_widget_clamps_and_modes_are_exclusive(qapp) -> None:
    widget = StockfishStrengthWidget()
    widget.set_bounds(elo_min=800, elo_max=2000, skill_min=0, skill_max=20)
    widget.set_values({"mode": "elo", "elo": 9999, "skill": 10})
    assert widget.values()["elo"] == 2000
    assert widget.estimated_elo() == 2000

    widget.set_values({"mode": "skill", "elo": 9999, "skill": 99})
    values = widget.values()
    assert values["mode"] == "skill"
    assert values["skill"] == 20
    assert values["elo"] == 2000
    assert widget.estimated_elo() == 3000

    widget.set_values({"mode": "full", "elo": 1200, "skill": 5})
    assert widget.values()["mode"] == "full"
    assert widget.estimated_elo() == 2000


def test_version_widget_empty_guard(qapp) -> None:
    widget = StockfishVersionWidget()
    widget.set_binaries([])
    assert widget.current_path() == ""
    assert widget.current_name() == ""
    widget.set_binaries([{"name": "Stockfish 17", "path": "/tmp/stockfish"}])
    assert widget.current_path() == "/tmp/stockfish"
    assert widget.current_name() == "Stockfish 17"


def test_add_stockfish_binary_writes_list_config(tmp_path: Path, mock_stockfish: Path) -> None:
    config = tmp_path / "stockfish.json"
    info = add_stockfish_binary(config, mock_stockfish)
    data = json.loads(config.read_text(encoding="utf-8"))
    assert isinstance(data, list)
    assert data and data[0]["path"] == info.path
    assert data[0]["name"] == info.display_name

    invalid = tmp_path / "not-stockfish"
    invalid.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    invalid.chmod(0o755)
    before = config.read_text(encoding="utf-8")
    with pytest.raises(StockfishUnavailable):
        add_stockfish_binary(config, invalid)
    assert config.read_text(encoding="utf-8") == before


def test_invalid_binary_and_auto_fall_back_safely(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("STOCKFISH_PATH", raising=False)
    monkeypatch.setattr("shutil.which", lambda _name: None)
    bad = tmp_path / "not-stockfish"
    bad.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    bad.chmod(0o755)
    config = tmp_path / "missing.json"

    selected, message, binary = select_engine(STOCKFISH_ENGINE, config_path=str(config), binary=str(bad))
    assert selected == ORIGINAL_MODEL
    assert binary is None
    assert message
    assert isinstance(create_engine(STOCKFISH_ENGINE, config_path=str(config), binary=str(bad)), NativeEngine)

    selected, message, binary = select_engine("auto", config_path=str(config))
    assert selected == ORIGINAL_MODEL
    assert message
    assert binary is None


def test_game_service_surfaces_fallback_and_uses_i18n_errors(
    context, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("STOCKFISH_PATH", raising=False)
    monkeypatch.setattr("shutil.which", lambda _name: None)
    session = context.games.create_game(
        mode="bot",
        engine=STOCKFISH_ENGINE,
        config_path=context.config_path,
    )
    assert session.engine_used == ORIGINAL_MODEL
    assert session.fallback_message
    assert session.to_dict()["fallback_message"] == session.fallback_message

    practice = context.games.create_game(
        mode="practice",
        engine=ORIGINAL_MODEL,
        config_path=context.config_path,
    )
    with pytest.raises(GameError):
        context.games.set_engine(practice.id or 0, STOCKFISH_ENGINE, config_path=context.config_path)


def test_play_page_notifies_fallback_once(
    qapp, context, notifications, sound, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("STOCKFISH_PATH", raising=False)
    monkeypatch.setattr("shutil.which", lambda _name: None)
    page = PlayPage(context, notifications, sound)
    infos: list[str] = []
    notifications.message.connect(lambda text, level: infos.append(text) if level == "info" else None)
    try:
        page._begin_new_game(
            {
                "mode": "bot",
                "engine": STOCKFISH_ENGINE,
                "bot_level": 2,
                "time_control": "rapid",
                "initial_seconds": 600,
                "increment_seconds": 0,
                "color": "white",
                "variant": "standard",
                "rated": False,
            }
        )
        fallback = [message for message in infos if "Stockfish" in message]
        assert len(fallback) == 1
    finally:
        page.shutdown()


def test_login_and_update_profile_preserve_auto(qapp, context) -> None:
    user = context.register("auto_user", "auto_user@example.com", "matkhau1234", "Auto User")
    updated = context.accounts.update_profile(int(user["id"]), analysis_engine="auto")
    assert updated["analysis_engine"] == "auto"
    logged_in = context.login("auto_user", "matkhau1234")
    assert logged_in is not None
    assert context.settings.analysis_engine == "auto"
