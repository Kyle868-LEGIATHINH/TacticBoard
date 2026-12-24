"""Shared application context: database, services, session and settings."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from chess_project.engine.base import (
    ORIGINAL_MODEL,
    STOCKFISH_ENGINE,
    available_engines,
    normalize_engine_name,
    select_engine,
)
from chess_project.services.accounts import AccountService
from chess_project.services.analysis_service import AnalysisService
from chess_project.services.community import CommunityService
from chess_project.services.database import Database
from chess_project.services.game_service import GameService
from chess_project.services.learning import LearningService
from chess_project.services.puzzles import PuzzleService, VisionService
from chess_project.services.spectate import SpectateService
from chess_project.desktop.app.config import (
    CONFIG_PATH,
    DEFAULT_DB_PATH,
    DesktopSettings,
    load_settings,
    save_settings,
)


@dataclass
class AppContext:
    db: Database
    settings: DesktopSettings
    config_path: str | None = None
    accounts: AccountService = field(init=False)
    games: GameService = field(init=False)
    analysis: AnalysisService = field(init=False)
    puzzles: PuzzleService = field(init=False)
    learning: LearningService = field(init=False)
    community: CommunityService = field(init=False)
    spectate: SpectateService = field(init=False)
    vision: VisionService = field(init=False)
    user: dict[str, Any] | None = None
    _engines: list[dict[str, Any]] = field(default_factory=list, init=False)

    def __post_init__(self) -> None:
        self.accounts = AccountService(self.db)
        self.games = GameService(self.db, self.accounts)
        self.analysis = AnalysisService(self.db)
        self.puzzles = PuzzleService(self.db)
        self.learning = LearningService(self.db)
        self.community = CommunityService(self.db)
        self.spectate = SpectateService(self.db)
        self.vision = VisionService()
        self.refresh_engines()

    @classmethod
    def create(
        cls,
        db_path: str | Path | None = None,
        config_path: str | Path | None = None,
        settings: DesktopSettings | None = None,
    ) -> "AppContext":
        db = Database(db_path if db_path is not None else DEFAULT_DB_PATH)
        resolved_config = str(config_path) if config_path is not None else (
            str(CONFIG_PATH) if CONFIG_PATH.is_file() else None
        )
        return cls(
            db=db,
            settings=settings or load_settings(),
            config_path=resolved_config,
        )

    def save_preferences(self) -> None:
        save_settings(self.settings)
        if self.user is not None:
            try:
                self.user = self.accounts.update_profile(
                    int(self.user["id"]),
                    analysis_engine=self.settings.analysis_engine,
                    theme=self.settings.accent_theme,
                    sound=self.settings.sound,
                    show_coordinates=self.settings.show_coordinates,
                    auto_promote=self.settings.auto_promote,
                    kids_mode=self.settings.kids_mode,
                )
            except Exception:
                pass

    def refresh_engines(self) -> list[dict[str, Any]]:
        self._engines = available_engines(self.config_path)
        return self._engines

    @property
    def engines(self) -> list[dict[str, Any]]:
        if not self._engines:
            self.refresh_engines()
        return self._engines

    @property
    def stockfish_available(self) -> bool:
        return any(item["id"] == STOCKFISH_ENGINE and item["available"] for item in self.engines)

    @property
    def default_engine(self) -> str:
        requested = (self.settings.analysis_engine or "auto").strip().lower()
        if requested == "auto":
            return STOCKFISH_ENGINE if self.stockfish_available else ORIGINAL_MODEL
        if normalize_engine_name(requested) == STOCKFISH_ENGINE and self.stockfish_available:
            return STOCKFISH_ENGINE
        return ORIGINAL_MODEL

    def engine_message(self) -> str | None:
        for item in self.engines:
            if item["id"] == STOCKFISH_ENGINE:
                return item.get("message")
        return None

    @property
    def stockfish_binaries(self) -> list[dict[str, Any]]:
        for item in self.engines:
            if item["id"] == STOCKFISH_ENGINE:
                return list(item.get("binaries") or [])
        return []

    def selected_stockfish_binary(self) -> str | None:
        binaries = self.stockfish_binaries
        if not binaries:
            return None
        wanted = (self.settings.stockfish_binary or "").strip()
        if wanted:
            for item in binaries:
                if str(item.get("path") or "") == wanted:
                    return str(item["path"])
        version = (self.settings.stockfish_version or "").strip()
        if version:
            for item in binaries:
                if str(item.get("name") or "") == version:
                    return str(item["path"])
        return str(binaries[0].get("path") or "") or None

    def stockfish_binary_info(self, path: str | None = None) -> dict[str, Any] | None:
        binaries = self.stockfish_binaries
        if not binaries:
            return None
        target = (path or self.selected_stockfish_binary() or "").strip()
        if target:
            for item in binaries:
                if str(item.get("path") or "") == target:
                    return dict(item)
        return dict(binaries[0])

    def strength_defaults(self) -> dict[str, Any]:
        elo_min = 1320
        elo_max = 3190
        skill_min = 0
        skill_max = 20
        info = self.stockfish_binary_info()
        if info:
            if isinstance(info.get("elo_min"), int):
                elo_min = int(info["elo_min"])
            if isinstance(info.get("elo_max"), int):
                elo_max = int(info["elo_max"])
            if isinstance(info.get("skill_min"), int):
                skill_min = int(info["skill_min"])
            if isinstance(info.get("skill_max"), int):
                skill_max = int(info["skill_max"])
        return {
            "mode": self.settings.strength_mode,
            "elo": max(elo_min, min(elo_max, int(self.settings.strength_elo or 1600))),
            "skill": max(skill_min, min(skill_max, int(self.settings.strength_skill or 10))),
            "depth": self.settings.strength_depth,
            "movetime_ms": self.settings.strength_movetime_ms,
            "threads": int(self.settings.strength_threads or 0),
            "hash_mb": max(1, int(self.settings.strength_hash_mb or 128)),
            "elo_min": elo_min,
            "elo_max": elo_max,
            "skill_min": skill_min,
            "skill_max": skill_max,
        }

    def selected_engine(self, preference: str | None = None) -> tuple[str, str | None, bool]:
        raw = preference or self.settings.analysis_engine or "auto"
        is_auto = str(raw).strip().lower() == "auto"
        requested = STOCKFISH_ENGINE if is_auto else normalize_engine_name(raw)
        selected, message, _binary = select_engine(
            requested,
            config_path=self.config_path,
            binary=self.selected_stockfish_binary() if requested == STOCKFISH_ENGINE else None,
        )
        return selected, message, selected != requested

    def engine_label(self, engine_id: str | None) -> str:
        from chess_project.engine.base import engine_label as shared_engine_label

        return shared_engine_label(engine_id)

    def login(self, identifier: str, password: str) -> dict[str, Any] | None:
        user = self.accounts.authenticate(identifier, password)
        if user is None:
            return None
        self.user = user
        token = self.accounts.create_session(int(user["id"]))
        self.user["_session_token"] = token
        raw_engine = str(user.get("analysis_engine") or "auto").strip().lower()
        self.settings.analysis_engine = (
            "auto" if raw_engine == "auto" else normalize_engine_name(raw_engine)
        )
        self.settings.sound = bool(user.get("sound", True))
        self.settings.show_coordinates = bool(user.get("show_coordinates", True))
        self.settings.auto_promote = bool(user.get("auto_promote", False))
        self.settings.kids_mode = bool(user.get("kids_mode", False))
        return self.user

    def register(self, username: str, email: str, password: str, display_name: str | None = None) -> dict[str, Any]:
        user = self.accounts.register(username, email, password, display_name)
        token = self.accounts.create_session(int(user["id"]))
        user["_session_token"] = token
        self.user = user
        return user

    def logout(self) -> None:
        if self.user and self.user.get("_session_token"):
            try:
                self.accounts.logout(str(self.user["_session_token"]))
            except Exception:
                pass
        self.user = None

    def refresh_user(self) -> dict[str, Any] | None:
        if self.user is None:
            return None
        fresh = self.accounts.get_user(int(self.user["id"]))
        if fresh is not None:
            token = self.user.get("_session_token")
            self.user = fresh
            if token:
                self.user["_session_token"] = token
        return self.user

    def close(self) -> None:
        self.save_preferences()
        self.db.close()


__all__ = ["AppContext"]
