"""Central configuration reference for ranked ratings, AFK rules, matchmaking and transport."""

from __future__ import annotations

import os
from typing import Any


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError:
        return default


TIME_CONTROLS: dict[str, dict[str, Any]] = {
    "bullet": {"label": "Bullet 1+0", "category": "bullet", "initial_seconds": 60, "increment_seconds": 0},
    "bullet_2_1": {"label": "Bullet 2+1", "category": "bullet", "initial_seconds": 120, "increment_seconds": 1},
    "blitz": {"label": "Blitz 3+2", "category": "blitz", "initial_seconds": 180, "increment_seconds": 2},
    "blitz_5_0": {"label": "Blitz 5+0", "category": "blitz", "initial_seconds": 300, "increment_seconds": 0},
    "rapid": {"label": "Rapid 10+0", "category": "rapid", "initial_seconds": 600, "increment_seconds": 0},
    "rapid_10_5": {"label": "Rapid 10+5", "category": "rapid", "initial_seconds": 600, "increment_seconds": 5},
    "rapid_15_10": {"label": "Rapid 15+10", "category": "rapid", "initial_seconds": 900, "increment_seconds": 10},
    "daily": {"label": "Daily 24h", "category": "daily", "initial_seconds": 86400, "increment_seconds": 0},
}

RANKED_TIME_CONTROLS: tuple[str, ...] = (
    "bullet",
    "bullet_2_1",
    "blitz",
    "blitz_5_0",
    "rapid",
    "rapid_10_5",
    "rapid_15_10",
    "daily",
)

RATING_POOLS: tuple[str, ...] = ("bullet", "blitz", "rapid", "daily")


def rating_pool_for(time_control: str) -> str:
    spec = TIME_CONTROLS.get(time_control)
    if spec:
        return str(spec["category"])
    if time_control in RATING_POOLS:
        return time_control
    return "rapid"


RANKS: tuple[dict[str, Any], ...] = (
    {"id": "bronze", "name": "Bronze", "min_rating": 0, "max_rating": 999, "color": "#cd7f32"},
    {"id": "silver", "name": "Silver", "min_rating": 1000, "max_rating": 1199, "color": "#b8c4d0"},
    {"id": "gold", "name": "Gold", "min_rating": 1200, "max_rating": 1399, "color": "#f2c94c"},
    {"id": "platinum", "name": "Platinum", "min_rating": 1400, "max_rating": 1599, "color": "#66e0ff"},
    {"id": "diamond", "name": "Diamond", "min_rating": 1600, "max_rating": 1899, "color": "#7fb9ff"},
    {"id": "master", "name": "Master", "min_rating": 1900, "max_rating": 9999, "color": "#b99cff"},
)

RATING_CONFIG: dict[str, Any] = {
    "system": os.environ.get("RATING_SYSTEM", "glicko2").strip().lower() or "glicko2",
    "initial_rating": _env_int("RATING_INITIAL", 1200),
    "initial_rd": _env_float("RATING_INITIAL_RD", 350.0),
    "min_rd": _env_float("RATING_MIN_RD", 45.0),
    "max_rd": _env_float("RATING_MAX_RD", 350.0),
    "initial_volatility": _env_float("RATING_INITIAL_VOL", 0.06),
    "tau": _env_float("RATING_TAU", 0.5),
    "placement_games": _env_int("RATING_PLACEMENT_GAMES", 10),
    "elo_k_provisional": _env_int("RATING_ELO_K_PROVISIONAL", 40),
    "elo_k_standard": _env_int("RATING_ELO_K_STANDARD", 20),
    "min_rating": 100,
    "max_rating": 3500,
    "anti_farm_window_hours": _env_int("RATING_ANTI_FARM_WINDOW_HOURS", 24),
    "anti_farm_soft_cap": _env_int("RATING_ANTI_FARM_SOFT_CAP", 3),
    "anti_farm_hard_cap": _env_int("RATING_ANTI_FARM_HARD_CAP", 8),
    "anti_farm_decay_factor": _env_float("RATING_ANTI_FARM_DECAY", 0.5),
    "season_soft_reset_factor": _env_float("RATING_SEASON_RESET_FACTOR", 0.5),
}

AFK_CONFIG: dict[str, Any] = {
    "first_move_timeout_seconds": _env_int("AFK_FIRST_MOVE_SECONDS", 30),
    "abandonment_grace_seconds": {
        "bullet": _env_int("AFK_GRACE_BULLET_SECONDS", 20),
        "blitz": _env_int("AFK_GRACE_BLITZ_SECONDS", 35),
        "rapid": _env_int("AFK_GRACE_RAPID_SECONDS", 60),
        "daily": _env_int("AFK_GRACE_DAILY_SECONDS", 3600),
    },
    "heartbeat_stale_seconds": _env_int("AFK_HEARTBEAT_STALE_SECONDS", 15),
    "rolling_window_hours": _env_int("AFK_WINDOW_HOURS", 72),
    "decay_hours_per_point": _env_float("AFK_DECAY_HOURS", 24.0),
    "max_extra_rating_penalty": _env_int("AFK_MAX_RATING_PENALTY", 24),
    "escalation_steps": (
        {"min_score": 1.0, "action": "warning", "cooldown_seconds": 0, "penalty_points": 0, "flag_admin": False},
        {"min_score": 2.0, "action": "cooldown_5m", "cooldown_seconds": 300, "penalty_points": 0, "flag_admin": False},
        {"min_score": 3.0, "action": "cooldown_15m", "cooldown_seconds": 900, "penalty_points": 8, "flag_admin": False},
        {"min_score": 4.0, "action": "cooldown_60m", "cooldown_seconds": 3600, "penalty_points": 16, "flag_admin": False},
        {"min_score": 5.0, "action": "admin_review", "cooldown_seconds": 3600, "penalty_points": 24, "flag_admin": True},
    ),
}

MATCHMAKING_CONFIG: dict[str, Any] = {
    "heartbeat_timeout_seconds": _env_int("MM_HEARTBEAT_TIMEOUT_SECONDS", 15),
    "poll_interval_ms": _env_int("MM_POLL_INTERVAL_MS", 1500),
    "initial_window": _env_int("MM_INITIAL_WINDOW", 100),
    "widen_per_second": _env_float("MM_WIDEN_PER_SECOND", 15.0),
    "max_window": _env_int("MM_MAX_WINDOW", 800),
    "unrestricted_after_seconds": _env_int("MM_ANY_AFTER_SECONDS", 60),
    "repeat_opponent_lookback_minutes": _env_int("MM_REPEAT_LOOKBACK_MINUTES", 20),
    "repeat_opponent_avoid_seconds": _env_int("MM_REPEAT_AVOID_SECONDS", 25),
    "casual_bot_offer_seconds": _env_int("MM_CASUAL_BOT_OFFER_SECONDS", 15),
    "default_any_time_control": "rapid",
}

FEATURE_FLAG_DEFAULTS: dict[str, bool] = {
    "ranked_enabled": True,
    "matchmaking_enabled": True,
    "registrations_enabled": True,
    "maintenance_mode": False,
    "admin_cheat_mode": False,
}

TRANSPORT_CONFIG: dict[str, Any] = {
    "mode": os.environ.get("REALTIME_TRANSPORT", "auto").strip().lower() or "auto",
    "ably_api_key": os.environ.get("ABLY_API_KEY", "").strip(),
    "ably_token_ttl_seconds": _env_int("ABLY_TOKEN_TTL_SECONDS", 900),
    "ws_max_duration_seconds": _env_int("WS_MAX_DURATION_SECONDS", 240),
}


def rank_for_rating(rating: int | float) -> dict[str, Any]:
    value = int(round(float(rating)))
    for tier in RANKS:
        if int(tier["min_rating"]) <= value <= int(tier["max_rating"]):
            return dict(tier)
    return dict(RANKS[-1])


def grace_seconds_for(time_control: str) -> int:
    pool = rating_pool_for(time_control)
    table = AFK_CONFIG["abandonment_grace_seconds"]
    return int(table.get(pool, 45))


def config_reference() -> dict[str, Any]:
    return {
        "time_controls": TIME_CONTROLS,
        "ranked_time_controls": list(RANKED_TIME_CONTROLS),
        "ranks": [dict(item) for item in RANKS],
        "rating": dict(RATING_CONFIG),
        "afk": {
            **AFK_CONFIG,
            "escalation_steps": [dict(step) for step in AFK_CONFIG["escalation_steps"]],
        },
        "matchmaking": dict(MATCHMAKING_CONFIG),
        "feature_flags": dict(FEATURE_FLAG_DEFAULTS),
        "transport": {
            "mode": TRANSPORT_CONFIG["mode"],
            "ably_configured": bool(TRANSPORT_CONFIG["ably_api_key"]),
            "ably_token_ttl_seconds": TRANSPORT_CONFIG["ably_token_ttl_seconds"],
            "ws_max_duration_seconds": TRANSPORT_CONFIG["ws_max_duration_seconds"],
        },
    }


__all__ = [
    "AFK_CONFIG",
    "FEATURE_FLAG_DEFAULTS",
    "MATCHMAKING_CONFIG",
    "RANKED_TIME_CONTROLS",
    "RANKS",
    "RATING_CONFIG",
    "RATING_POOLS",
    "TIME_CONTROLS",
    "TRANSPORT_CONFIG",
    "config_reference",
    "grace_seconds_for",
    "rank_for_rating",
    "rating_pool_for",
]
