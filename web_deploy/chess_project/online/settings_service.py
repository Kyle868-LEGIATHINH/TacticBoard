"""Schema-versioned per-user settings with partial updates and timestamp-based local merge."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any

SETTINGS_SCHEMA_VERSION = 1

DEFAULT_SETTINGS: dict[str, Any] = {
    "theme": "dark",  # "system" | "light" | "dark"
    "boardTheme": "ocean",  # "ocean" | "forest" | "walnut" | "neon" | "midnight"
    "pieceSet": "classic",  # "classic" | "neon"
    "sound": True,
    "soundVolume": 0.6,
    "winSound": True,
    "animationMode": "normal",  # "off" | "fast" | "normal" | "slow"
    "particles": True,
    "botSpeed": "human",  # "instant" | "fast" | "human" | "slow" | "custom"
    "botThinkSeconds": 2.5,
    "premove": True,
    "autoPromote": False,
    "moveConfirm": False,
    "showCoordinates": True,
    "language": "en",  # "en" | "vi"
    "kidsMode": False,
    "analysisEngine": "stockfish",  # "auto" | "stockfish" | "original"
    "strengthMode": "elo",  # "elo" | "skill" | "full"
    "strengthElo": 1500,
    "strengthSkill": 10,
    "lastNewGame": {
        "mode": "bot",
        "timeControl": "rapid",
        "color": "white",
        "ranked": False,
        "botLevel": 3,
    },
    "notifications": True,
    "autoMatchTimeControl": "rapid",
    "autoMatchRanked": False,
}

_ENUM_VALIDATORS: dict[str, set[str]] = {
    "theme": {"system", "light", "dark"},
    "boardTheme": {"ocean", "forest", "walnut", "neon", "midnight"},
    "pieceSet": {"classic", "neon"},
    "animationMode": {"off", "fast", "normal", "slow"},
    "botSpeed": {"instant", "fast", "human", "slow", "custom"},
    "language": {"en", "vi"},
    "analysisEngine": {"auto", "stockfish", "original"},
    "strengthMode": {"elo", "skill", "full"},
    "autoMatchTimeControl": {
        "any",
        "bullet",
        "bullet_2_1",
        "blitz",
        "blitz_5_0",
        "rapid",
        "rapid_10_5",
        "rapid_15_10",
        "daily",
    },
}

_BOOL_KEYS: set[str] = {
    "sound",
    "winSound",
    "particles",
    "premove",
    "autoPromote",
    "moveConfirm",
    "showCoordinates",
    "kidsMode",
    "notifications",
    "autoMatchRanked",
}


class SettingsValidationError(ValueError):
    """Invalid user setting key or value."""


def validate_settings(patch: dict[str, Any], *, strict_unknown: bool = False) -> dict[str, Any]:
    """Validate and coerce a partial settings payload."""
    if not isinstance(patch, dict):
        raise SettingsValidationError("Settings payload must be an object.")
    cleaned: dict[str, Any] = {}
    for key, value in patch.items():
        if key == "lightMode":
            # Backwards-compatible alias used by existing web controls.
            cleaned["theme"] = "light" if bool(value) else "dark"
            continue
        if key not in DEFAULT_SETTINGS:
            if strict_unknown:
                raise SettingsValidationError(f"Unknown setting key: {key}")
            continue
        if key in _ENUM_VALIDATORS:
            text = str(value).strip().lower()
            if text not in _ENUM_VALIDATORS[key]:
                raise SettingsValidationError(f"Invalid value for {key}: {value}")
            cleaned[key] = text
        elif key in _BOOL_KEYS:
            if not isinstance(value, (bool, int)):
                raise SettingsValidationError(f"Expected boolean for {key}.")
            cleaned[key] = bool(value)
        elif key == "soundVolume":
            try:
                vol = float(value)
            except (TypeError, ValueError) as exc:
                raise SettingsValidationError("soundVolume must be a number.") from exc
            cleaned[key] = round(max(0.0, min(1.0, vol)), 2)
        elif key == "botThinkSeconds":
            try:
                secs = float(value)
            except (TypeError, ValueError) as exc:
                raise SettingsValidationError("botThinkSeconds must be a number.") from exc
            cleaned[key] = round(max(0.5, min(15.0, secs)), 1)
        elif key == "strengthElo":
            try:
                elo = int(value)
            except (TypeError, ValueError) as exc:
                raise SettingsValidationError("strengthElo must be an integer.") from exc
            cleaned[key] = max(400, min(3500, elo))
        elif key == "strengthSkill":
            try:
                skill = int(value)
            except (TypeError, ValueError) as exc:
                raise SettingsValidationError("strengthSkill must be an integer.") from exc
            cleaned[key] = max(0, min(20, skill))
        elif key == "lastNewGame":
            if not isinstance(value, dict):
                raise SettingsValidationError("lastNewGame must be an object.")
            base = dict(DEFAULT_SETTINGS["lastNewGame"])
            for sub_k, sub_v in value.items():
                if sub_k in base:
                    base[sub_k] = sub_v
            cleaned[key] = base
    return cleaned


class SettingsService:
    """Server-side per-user settings stored as JSON with per-key timestamps."""

    def __init__(self, db: Any) -> None:
        self.db = db

    def get(self, user_id: int) -> dict[str, Any]:
        row = self.db.fetch_one(
            "SELECT schema_version, settings_json, timestamps_json, updated_at "
            "FROM user_settings WHERE user_id = ?",
            (int(user_id),),
        )
        merged = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULT_SETTINGS.items()}
        timestamps: dict[str, float] = {}
        updated_at: str | None = None
        if row is not None:
            try:
                stored = json.loads(str(row["settings_json"] or "{}"))
                if isinstance(stored, dict):
                    merged.update(validate_settings(stored))
            except ValueError:
                pass
            try:
                raw_ts = json.loads(str(row["timestamps_json"] or "{}"))
                if isinstance(raw_ts, dict):
                    timestamps = {str(k): float(v) for k, v in raw_ts.items() if k in DEFAULT_SETTINGS}
            except (TypeError, ValueError):
                timestamps = {}
            updated_at = str(row["updated_at"]) if row["updated_at"] else None
        else:
            user_row = self.db.fetch_one("SELECT * FROM users WHERE id = ?", (int(user_id),))
            if user_row is not None:
                theme_map = {"neon": "neon", "amber": "walnut", "ice": "ocean", "magenta": "midnight"}
                mapped = theme_map.get(str(user_row["theme"] or ""), "ocean")
                merged["boardTheme"] = mapped
                merged["sound"] = bool(user_row["sound"])
                merged["showCoordinates"] = bool(user_row["show_coordinates"])
                merged["autoPromote"] = bool(user_row["auto_promote"])
                merged["kidsMode"] = bool(user_row["kids_mode"])
                eng = str(user_row["analysis_engine"] or "stockfish").lower()
                if eng in {"auto", "stockfish", "original"}:
                    merged["analysisEngine"] = eng
        return {
            "schema_version": SETTINGS_SCHEMA_VERSION,
            "settings": merged,
            "timestamps": timestamps,
            "updated_at": updated_at,
        }

    def update(
        self,
        user_id: int,
        patch: dict[str, Any],
        *,
        timestamps: dict[str, float] | None = None,
        strict_unknown: bool = False,
    ) -> dict[str, Any]:
        validated = validate_settings(patch, strict_unknown=strict_unknown)
        current = self.get(user_id)
        settings = dict(current["settings"])
        ts_map = dict(current["timestamps"])
        now_ts = time.time()

        for key, value in validated.items():
            incoming_ts = now_ts
            if timestamps and key in timestamps:
                try:
                    incoming_ts = float(timestamps[key])
                except (TypeError, ValueError):
                    incoming_ts = now_ts
            existing_ts = float(ts_map.get(key, 0.0))
            if timestamps is not None and key in timestamps and incoming_ts < existing_ts:
                continue
            settings[key] = value
            ts_map[key] = incoming_ts

        self._persist(int(user_id), settings, ts_map)
        return self.get(user_id)

    def merge_with_local(
        self,
        user_id: int,
        local_settings: dict[str, Any],
        local_timestamps: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """Merge browser localStorage settings on login; newer per-key timestamp wins."""
        validated = validate_settings(local_settings or {}, strict_unknown=False)
        ts_input: dict[str, float] = {}
        now_ts = time.time()
        for key in validated:
            if local_timestamps and key in local_timestamps:
                try:
                    ts_input[key] = float(local_timestamps[key])
                    continue
                except (TypeError, ValueError):
                    pass
            ts_input[key] = 1.0 if not local_timestamps else now_ts
        return self.update(user_id, validated, timestamps=ts_input, strict_unknown=False)

    def reset(self, user_id: int) -> dict[str, Any]:
        defaults = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULT_SETTINGS.items()}
        now_ts = time.time()
        ts_map = {key: now_ts for key in defaults}
        self._persist(int(user_id), defaults, ts_map)
        return self.get(user_id)

    def _persist(self, user_id: int, settings: dict[str, Any], timestamps: dict[str, float]) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        board_to_legacy = {"neon": "neon", "walnut": "amber", "ocean": "ice", "midnight": "magenta", "forest": "neon"}
        legacy_theme = board_to_legacy.get(str(settings.get("boardTheme") or "ocean"), "neon")
        eng = str(settings.get("analysisEngine") or "stockfish")
        if eng not in {"auto", "stockfish", "original"}:
            eng = "stockfish"
        with self.db.transaction() as tx:
            tx.execute(
                "INSERT OR REPLACE INTO user_settings "
                "(user_id, schema_version, settings_json, timestamps_json, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    user_id,
                    SETTINGS_SCHEMA_VERSION,
                    json.dumps(settings, sort_keys=True),
                    json.dumps(timestamps, sort_keys=True),
                    now_iso,
                ),
            )
            tx.execute(
                "UPDATE users SET theme = ?, analysis_engine = ?, sound = ?, "
                "show_coordinates = ?, auto_promote = ?, kids_mode = ?, updated_at = ? WHERE id = ?",
                (
                    legacy_theme,
                    eng,
                    1 if settings.get("sound", True) else 0,
                    1 if settings.get("showCoordinates", True) else 0,
                    1 if settings.get("autoPromote", False) else 0,
                    1 if settings.get("kidsMode", False) else 0,
                    now_iso,
                    user_id,
                ),
            )


__all__ = [
    "DEFAULT_SETTINGS",
    "SETTINGS_SCHEMA_VERSION",
    "SettingsService",
    "SettingsValidationError",
    "validate_settings",
]
