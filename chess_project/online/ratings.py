"""Glicko-2 / Elo rating engine, atomic updates, reversals, leaderboards and seasons."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any

from .config import AFK_CONFIG, RANKS, RATING_CONFIG, RATING_POOLS, rank_for_rating, rating_pool_for

_GLICKO_SCALE = 173.7178
_LEGACY_COLUMN = {
    "bullet": "bullets",
    "blitz": "blitz",
    "rapid": "rapid",
    "daily": "daily",
}

# Account rating stability presets matching Chess.com-style Elo swing tiers.
# Each preset sets Glicko-2 RD (Rating Deviation) and provisional flag.
RATING_STATUS_PRESETS: dict[str, dict[str, Any]] = {
    "new": {
        "label": "Tài khoản mới",
        "rd": 350.0,
        "provisional": True,
        "win_range": "+40 đến +140",
        "draw_range": "Có thể ±20–60",
        "loss_range": "-40 đến -140",
    },
    "unstable": {
        "label": "Rating chưa ổn định",
        "rd": 210.0,
        "provisional": True,
        "win_range": "+20 đến +70",
        "draw_range": "Có thể ±10–30",
        "loss_range": "-20 đến -70",
    },
    "moderate": {
        "label": "Đã chơi tương đối nhiều",
        "rd": 100.0,
        "provisional": False,
        "win_range": "+8 đến +25",
        "draw_range": "Khoảng -5 đến +5",
        "loss_range": "-8 đến -25",
    },
    "stable": {
        "label": "Rating ổn định",
        "rd": 60.0,
        "provisional": False,
        "win_range": "+5 đến +15",
        "draw_range": "Khoảng -3 đến +3",
        "loss_range": "-5 đến -15",
    },
    "returning": {
        "label": "Lâu ngày quay lại",
        "rd": 280.0,
        "provisional": True,
        "win_range": "Có thể tăng mạnh",
        "draw_range": "Có thể biến động",
        "loss_range": "Có thể giảm mạnh",
    },
}


def rating_status_for_rd(rd: float) -> str:
    val = float(rd)
    if val >= 320.0:
        return "new"
    if val >= 250.0:
        return "returning"
    if val >= 155.0:
        return "unstable"
    if val >= 80.0:
        return "moderate"
    return "stable"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clamp_rating(value: float) -> float:
    return max(float(RATING_CONFIG["min_rating"]), min(float(RATING_CONFIG["max_rating"]), value))


def glicko2_update(
    rating: float,
    rd: float,
    vol: float,
    opp_rating: float,
    opp_rd: float,
    score: float,
    *,
    tau: float | None = None,
    clamp: bool = True,
) -> tuple[float, float, float]:
    """Compute a single-game Glicko-2 update (Mark Glickman's reference algorithm)."""
    tau_val = float(tau if tau is not None else RATING_CONFIG["tau"])
    mu = (rating - 1500.0) / _GLICKO_SCALE
    phi = rd / _GLICKO_SCALE
    mu_j = (opp_rating - 1500.0) / _GLICKO_SCALE
    phi_j = opp_rd / _GLICKO_SCALE

    g_phi = 1.0 / math.sqrt(1.0 + 3.0 * (phi_j**2) / (math.pi**2))
    expected = 1.0 / (1.0 + math.exp(-g_phi * (mu - mu_j)))
    v_inv = (g_phi**2) * expected * (1.0 - expected)
    v = 1.0 / max(1e-9, v_inv)
    delta = v * g_phi * (score - expected)

    a = math.log(max(1e-9, vol**2))
    eps = 1e-6

    def f(x: float) -> float:
        ex = math.exp(x)
        num = ex * (delta**2 - phi**2 - v - ex)
        den = 2.0 * ((phi**2 + v + ex) ** 2)
        return (num / den) - ((x - a) / max(1e-9, tau_val**2))

    upper_a = a
    if delta**2 > phi**2 + v:
        upper_b = math.log(delta**2 - phi**2 - v)
    else:
        k = 1
        while f(a - k * tau_val) < 0 and k < 50:
            k += 1
        upper_b = a - k * tau_val

    fa = f(upper_a)
    fb = f(upper_b)
    steps = 0
    while abs(upper_b - upper_a) > eps and steps < 64:
        steps += 1
        c = upper_a + (upper_a - upper_b) * fa / (fb - fa if abs(fb - fa) > 1e-12 else 1e-12)
        fc = f(c)
        if fc * fb <= 0:
            upper_a = upper_b
            fa = fb
        else:
            fa /= 2.0
        upper_b = c
        fb = fc

    new_vol = math.exp(upper_a / 2.0)
    phi_star = math.sqrt(phi**2 + new_vol**2)
    new_phi = 1.0 / math.sqrt((1.0 / (phi_star**2)) + (1.0 / v))
    new_mu = mu + (new_phi**2) * g_phi * (score - expected)

    raw_new_rating = 1500.0 + _GLICKO_SCALE * new_mu
    new_rating = _clamp_rating(raw_new_rating) if clamp else raw_new_rating
    new_rd = max(float(RATING_CONFIG["min_rd"]), min(float(RATING_CONFIG["max_rd"]), _GLICKO_SCALE * new_phi))
    new_vol = max(0.01, min(0.2, new_vol))
    return new_rating, new_rd, new_vol


def elo_update(
    rating: float,
    games_played: int,
    opp_rating: float,
    score: float,
) -> float:
    provisional = games_played < int(RATING_CONFIG["placement_games"])
    k_factor = float(
        RATING_CONFIG["elo_k_provisional"] if provisional else RATING_CONFIG["elo_k_standard"]
    )
    expected = 1.0 / (1.0 + 10.0 ** ((opp_rating - rating) / 400.0))
    return _clamp_rating(rating + k_factor * (score - expected))


class RatingService:
    """Manage ranked ratings, placement status, leaderboards, seasons and reversals."""

    def __init__(self, db: Any) -> None:
        self.db = db

    def active_season_id(self, tx: Any | None = None) -> int | None:
        conn = tx if tx is not None else self.db
        row = conn.fetch_one("SELECT id FROM seasons WHERE active = 1 ORDER BY id DESC LIMIT 1")
        return int(row["id"]) if row else None

    def get_rating(self, user_id: int, time_control: str, *, tx: Any | None = None) -> dict[str, Any]:
        pool = rating_pool_for(time_control)
        conn = tx if tx is not None else self.db
        row = conn.fetch_one(
            "SELECT * FROM ratings WHERE user_id = ? AND time_control = ?",
            (int(user_id), pool),
        )
        if row is None:
            init_rating = float(RATING_CONFIG["initial_rating"])
            user_row = conn.fetch_one("SELECT * FROM users WHERE id = ?", (int(user_id),))
            if user_row is not None:
                col = _LEGACY_COLUMN.get(pool, "rapid")
                legacy_val = int(user_row[col] or 0)
                if legacy_val >= int(RATING_CONFIG["min_rating"]):
                    init_rating = float(legacy_val)
            tier = rank_for_rating(init_rating)
            return {
                "user_id": int(user_id),
                "time_control": pool,
                "rating": int(round(init_rating)),
                "rating_exact": init_rating,
                "rd": float(RATING_CONFIG["initial_rd"]),
                "volatility": float(RATING_CONFIG["initial_volatility"]),
                "games_played": 0,
                "wins": 0,
                "losses": 0,
                "draws": 0,
                "provisional": True,
                "peak_rating": int(round(init_rating)),
                "rank": tier,
            }
        exact = float(row["rating"])
        rounded = int(round(exact))
        return {
            "user_id": int(user_id),
            "time_control": pool,
            "rating": rounded,
            "rating_exact": exact,
            "rd": float(row["rd"]),
            "volatility": float(row["volatility"]),
            "games_played": int(row["games_played"]),
            "wins": int(row["wins"]),
            "losses": int(row["losses"]),
            "draws": int(row["draws"]),
            "provisional": bool(int(row["provisional"])),
            "peak_rating": int(round(float(row["peak_rating"]))),
            "rank": rank_for_rating(rounded),
        }

    def all_ratings(self, user_id: int) -> dict[str, dict[str, Any]]:
        return {pool: self.get_rating(user_id, pool) for pool in RATING_POOLS}

    def _raw_delta(
        self,
        player: dict[str, Any],
        opponent: dict[str, Any],
        score: float,
    ) -> tuple[float, float, float]:
        system = str(RATING_CONFIG.get("system", "glicko2")).lower()
        if system == "elo":
            new_r = elo_update(
                player["rating_exact"],
                player["games_played"],
                opponent["rating_exact"],
                score,
            )
            return new_r - player["rating_exact"], player["rd"], player["volatility"]
        new_r, new_rd, new_vol = glicko2_update(
            player["rating_exact"],
            player["rd"],
            player["volatility"],
            opponent["rating_exact"],
            opponent["rd"],
            score,
            clamp=False,
        )
        return new_r - player["rating_exact"], new_rd, new_vol

    def _symmetric_delta(
        self,
        white: dict[str, Any],
        black: dict[str, Any],
        score_white: float,
        multiplier: float = 1.0,
    ) -> tuple[int, tuple[float, float], tuple[float, float]]:
        d_white, rd_w, vol_w = self._raw_delta(white, black, score_white)
        d_black, rd_b, vol_b = self._raw_delta(black, white, 1.0 - score_white)
        if multiplier <= 0.0:
            return 0, (white["rd"], white["volatility"]), (black["rd"], black["volatility"])
        magnitude = ((abs(d_white) + abs(d_black)) / 2.0) * multiplier
        if score_white > 0.5:
            signed = max(1, int(round(magnitude)))
        elif score_white < 0.5:
            signed = -max(1, int(round(magnitude)))
        else:
            raw_avg = ((d_white - d_black) / 2.0) * multiplier
            signed = int(round(raw_avg))
        return signed, (rd_w, vol_w), (rd_b, vol_b)

    def _pair_multiplier(self, conn: Any, white_id: int, black_id: int, pool: str) -> tuple[float, int]:
        hours = int(RATING_CONFIG["anti_farm_window_hours"])
        since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        row = conn.fetch_one(
            "SELECT COUNT(*) AS cnt FROM rating_history "
            "WHERE user_id = ? AND opponent_id = ? AND time_control = ? AND kind = 'game' AND created_at >= ?",
            (int(white_id), int(black_id), pool, since),
        )
        prior_games = int(row["cnt"] or 0) if row else 0
        hard_cap = int(RATING_CONFIG["anti_farm_hard_cap"])
        soft_cap = int(RATING_CONFIG["anti_farm_soft_cap"])
        if prior_games >= hard_cap:
            return 0.0, prior_games
        if prior_games >= soft_cap:
            decay = float(RATING_CONFIG["anti_farm_decay_factor"])
            return max(0.1, decay ** (prior_games - soft_cap + 1)), prior_games
        return 1.0, prior_games

    def pre_game_expectation(self, white_id: int, black_id: int, time_control: str) -> dict[str, Any]:
        pool = rating_pool_for(time_control)
        white = self.get_rating(white_id, pool)
        black = self.get_rating(black_id, pool)
        mult, prior = self._pair_multiplier(self.db, white_id, black_id, pool)
        win_w, _, _ = self._symmetric_delta(white, black, 1.0, mult)
        draw_w, _, _ = self._symmetric_delta(white, black, 0.5, mult)
        loss_w, _, _ = self._symmetric_delta(white, black, 0.0, mult)
        return {
            "time_control": pool,
            "anti_farm_multiplier": round(mult, 3),
            "recent_pair_games": prior,
            "white": {
                "rating": white["rating"],
                "rank": white["rank"],
                "provisional": white["provisional"],
                "win": win_w,
                "draw": draw_w,
                "loss": loss_w,
            },
            "black": {
                "rating": black["rating"],
                "rank": black["rank"],
                "provisional": black["provisional"],
                "win": -loss_w,
                "draw": -draw_w,
                "loss": -win_w,
            },
        }

    def apply_game_result(
        self,
        tx: Any,
        *,
        game_id: int,
        white_id: int | None,
        black_id: int | None,
        time_control: str,
        result: str,
        reason: str,
        afk_penalty_user_id: int | None = None,
        afk_penalty_points: int = 0,
    ) -> dict[str, Any] | None:
        """Apply rating updates inside an open transaction; idempotent per game_id."""
        if white_id is None or black_id is None or int(white_id) == int(black_id):
            return None
        if result not in {"1-0", "0-1", "1/2-1/2"}:
            return None
        existing = tx.fetch_one(
            "SELECT id FROM rating_history WHERE game_id = ? AND kind = 'game' LIMIT 1",
            (int(game_id),),
        )
        if existing is not None:
            return None

        pool = rating_pool_for(time_control)
        season_id = self.active_season_id(tx)
        white = self.get_rating(int(white_id), pool, tx=tx)
        black = self.get_rating(int(black_id), pool, tx=tx)
        score_white = 1.0 if result == "1-0" else (0.0 if result == "0-1" else 0.5)
        mult, prior_pair_games = self._pair_multiplier(tx, int(white_id), int(black_id), pool)
        delta_white, (rd_w, vol_w), (rd_b, vol_b) = self._symmetric_delta(white, black, score_white, mult)
        delta_black = -delta_white

        extra_cap = int(AFK_CONFIG["max_extra_rating_penalty"])
        extra = max(0, min(extra_cap, int(afk_penalty_points)))
        white_penalty = 0
        black_penalty = 0
        if extra > 0 and afk_penalty_user_id is not None:
            if int(afk_penalty_user_id) == int(white_id) and result == "0-1":
                delta_white -= extra
                white_penalty = extra
            elif int(afk_penalty_user_id) == int(black_id) and result == "1-0":
                delta_black -= extra
                black_penalty = extra

        new_white = _clamp_rating(white["rating"] + delta_white)
        new_black = _clamp_rating(black["rating"] + delta_black)
        actual_dw = int(round(new_white)) - white["rating"]
        actual_db = int(round(new_black)) - black["rating"]

        self._upsert_player_rating(
            tx,
            user_id=int(white_id),
            opponent_id=int(black_id),
            game_id=int(game_id),
            pool=pool,
            season_id=season_id,
            before=white,
            new_rating=new_white,
            new_rd=rd_w,
            new_vol=vol_w,
            delta=actual_dw,
            score=score_white,
            reason=reason,
        )
        self._upsert_player_rating(
            tx,
            user_id=int(black_id),
            opponent_id=int(white_id),
            game_id=int(game_id),
            pool=pool,
            season_id=season_id,
            before=black,
            new_rating=new_black,
            new_rd=rd_b,
            new_vol=vol_b,
            delta=actual_db,
            score=1.0 - score_white,
            reason=reason,
        )

        return {
            "time_control": pool,
            "anti_farm_multiplier": round(mult, 3),
            "recent_pair_games": prior_pair_games,
            "white": {
                "user_id": int(white_id),
                "old_rating": white["rating"],
                "new_rating": int(round(new_white)),
                "delta": actual_dw,
                "afk_penalty": white_penalty,
                "rank": rank_for_rating(new_white),
            },
            "black": {
                "user_id": int(black_id),
                "old_rating": black["rating"],
                "new_rating": int(round(new_black)),
                "delta": actual_db,
                "afk_penalty": black_penalty,
                "rank": rank_for_rating(new_black),
            },
        }

    def _upsert_player_rating(
        self,
        tx: Any,
        *,
        user_id: int,
        opponent_id: int,
        game_id: int,
        pool: str,
        season_id: int | None,
        before: dict[str, Any],
        new_rating: float,
        new_rd: float,
        new_vol: float,
        delta: int,
        score: float,
        reason: str,
    ) -> None:
        games_played = int(before["games_played"]) + 1
        wins = int(before["wins"]) + (1 if score > 0.5 else 0)
        losses = int(before["losses"]) + (1 if score < 0.5 else 0)
        draws = int(before["draws"]) + (1 if score == 0.5 else 0)
        provisional = 1 if games_played < int(RATING_CONFIG["placement_games"]) else 0
        peak = max(float(before["peak_rating"]), new_rating)
        now_iso = _now_iso()

        existing = tx.fetch_one(
            "SELECT user_id FROM ratings WHERE user_id = ? AND time_control = ?",
            (user_id, pool),
        )
        if existing is None:
            tx.execute(
                "INSERT INTO ratings "
                "(user_id, time_control, rating, rd, volatility, games_played, wins, losses, draws, "
                "provisional, peak_rating, season_id, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    user_id,
                    pool,
                    float(round(new_rating)),
                    new_rd,
                    new_vol,
                    games_played,
                    wins,
                    losses,
                    draws,
                    provisional,
                    peak,
                    season_id,
                    now_iso,
                ),
            )
        else:
            tx.execute(
                "UPDATE ratings SET rating = ?, rd = ?, volatility = ?, games_played = ?, "
                "wins = ?, losses = ?, draws = ?, provisional = ?, peak_rating = ?, season_id = ?, updated_at = ? "
                "WHERE user_id = ? AND time_control = ?",
                (
                    float(round(new_rating)),
                    new_rd,
                    new_vol,
                    games_played,
                    wins,
                    losses,
                    draws,
                    provisional,
                    peak,
                    season_id,
                    now_iso,
                    user_id,
                    pool,
                ),
            )

        col = _LEGACY_COLUMN.get(pool, "rapid")
        rounded = int(round(new_rating))
        if pool == "rapid":
            tx.execute(
                f"UPDATE users SET {col} = ?, elo = ?, updated_at = ? WHERE id = ?",
                (rounded, rounded, now_iso, user_id),
            )
        else:
            tx.execute(
                f"UPDATE users SET {col} = ?, updated_at = ? WHERE id = ?",
                (rounded, now_iso, user_id),
            )

        tx.execute(
            "INSERT INTO rating_history "
            "(game_id, user_id, opponent_id, time_control, season_id, old_rating, new_rating, "
            "old_rd, new_rd, old_vol, new_vol, delta, kind, reason, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'game', ?, ?)",
            (
                game_id,
                user_id,
                opponent_id,
                pool,
                season_id,
                float(before["rating"]),
                float(rounded),
                float(before["rd"]),
                new_rd,
                float(before["volatility"]),
                new_vol,
                delta,
                reason,
                now_iso,
            ),
        )

    def reverse_game_result(self, tx: Any, game_id: int, *, reason: str = "admin_reversal") -> list[dict[str, Any]]:
        """Reverse rating updates for a game idempotently inside an open transaction."""
        already = tx.fetch_one(
            "SELECT id FROM rating_history WHERE game_id = ? AND kind = 'reversal' LIMIT 1",
            (int(game_id),),
        )
        if already is not None:
            return []
        entries = tx.fetch_all(
            "SELECT * FROM rating_history WHERE game_id = ? AND kind = 'game'",
            (int(game_id),),
        )
        if not entries:
            return []
        now_iso = _now_iso()
        restored: list[dict[str, Any]] = []
        for entry in entries:
            uid = int(entry["user_id"])
            pool = str(entry["time_control"])
            delta_applied = int(entry["delta"])
            current = self.get_rating(uid, pool, tx=tx)
            target_rating = _clamp_rating(current["rating"] - delta_applied)
            rounded = int(round(target_rating))
            games_played = max(0, int(current["games_played"]) - 1)
            provisional = 1 if games_played < int(RATING_CONFIG["placement_games"]) else 0
            tx.execute(
                "UPDATE ratings SET rating = ?, rd = ?, volatility = ?, games_played = ?, "
                "provisional = ?, updated_at = ? WHERE user_id = ? AND time_control = ?",
                (
                    float(rounded),
                    float(entry["old_rd"]),
                    float(entry["old_vol"]),
                    games_played,
                    provisional,
                    now_iso,
                    uid,
                    pool,
                ),
            )
            col = _LEGACY_COLUMN.get(pool, "rapid")
            if pool == "rapid":
                tx.execute(
                    f"UPDATE users SET {col} = ?, elo = ?, updated_at = ? WHERE id = ?",
                    (rounded, rounded, now_iso, uid),
                )
            else:
                tx.execute(f"UPDATE users SET {col} = ?, updated_at = ? WHERE id = ?", (rounded, now_iso, uid))
            tx.execute(
                "INSERT INTO rating_history "
                "(game_id, user_id, opponent_id, time_control, season_id, old_rating, new_rating, "
                "old_rd, new_rd, old_vol, new_vol, delta, kind, reason, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'reversal', ?, ?)",
                (
                    int(game_id),
                    uid,
                    entry["opponent_id"],
                    pool,
                    entry["season_id"],
                    float(current["rating"]),
                    float(rounded),
                    float(current["rd"]),
                    float(entry["old_rd"]),
                    float(current["volatility"]),
                    float(entry["old_vol"]),
                    rounded - current["rating"],
                    reason,
                    now_iso,
                ),
            )
            restored.append(
                {
                    "user_id": uid,
                    "time_control": pool,
                    "old_rating": current["rating"],
                    "new_rating": rounded,
                    "delta": rounded - current["rating"],
                }
            )
        return restored

    def adjust_rating(
        self,
        tx: Any,
        *,
        user_id: int,
        time_control: str,
        new_rating: int,
        reason: str,
        reset: bool = False,
        provisional: bool | None = None,
        rd: float | None = None,
    ) -> dict[str, Any]:
        pool = rating_pool_for(time_control)
        current = self.get_rating(int(user_id), pool, tx=tx)
        clamped = int(round(_clamp_rating(float(new_rating))))
        now_iso = _now_iso()
        if reset:
            next_rd = float(RATING_CONFIG["initial_rd"])
        elif rd is not None:
            next_rd = max(float(RATING_CONFIG["min_rd"]), min(float(RATING_CONFIG["max_rd"]), float(rd)))
        else:
            next_rd = float(current["rd"])
        vol = float(RATING_CONFIG["initial_volatility"]) if reset else float(current["volatility"])
        games_played = 0 if reset else int(current["games_played"])
        wins = 0 if reset else int(current["wins"])
        losses = 0 if reset else int(current["losses"])
        draws = 0 if reset else int(current["draws"])
        if provisional is None:
            provisional_val = 1 if (reset or games_played < int(RATING_CONFIG["placement_games"])) else 0
        else:
            provisional_val = 1 if bool(provisional) else 0
        peak = float(clamped) if reset else max(float(current["peak_rating"]), float(clamped))
        season_id = self.active_season_id(tx)

        existing = tx.fetch_one(
            "SELECT user_id FROM ratings WHERE user_id = ? AND time_control = ?",
            (int(user_id), pool),
        )
        if existing is None:
            tx.execute(
                "INSERT INTO ratings "
                "(user_id, time_control, rating, rd, volatility, games_played, wins, losses, draws, "
                "provisional, peak_rating, season_id, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (int(user_id), pool, float(clamped), next_rd, vol, games_played, wins, losses, draws, provisional_val, peak, season_id, now_iso),
            )
        else:
            tx.execute(
                "UPDATE ratings SET rating = ?, rd = ?, volatility = ?, games_played = ?, wins = ?, losses = ?, "
                "draws = ?, provisional = ?, peak_rating = ?, updated_at = ? WHERE user_id = ? AND time_control = ?",
                (float(clamped), next_rd, vol, games_played, wins, losses, draws, provisional_val, peak, now_iso, int(user_id), pool),
            )
        col = _LEGACY_COLUMN.get(pool, "rapid")
        if pool == "rapid":
            tx.execute(f"UPDATE users SET {col} = ?, elo = ?, updated_at = ? WHERE id = ?", (clamped, clamped, now_iso, int(user_id)))
        else:
            tx.execute(f"UPDATE users SET {col} = ?, updated_at = ? WHERE id = ?", (clamped, now_iso, int(user_id)))
        delta = clamped - int(current["rating"])
        tx.execute(
            "INSERT INTO rating_history "
            "(game_id, user_id, opponent_id, time_control, season_id, old_rating, new_rating, "
            "old_rd, new_rd, old_vol, new_vol, delta, kind, reason, created_at) "
            "VALUES (NULL, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(user_id),
                pool,
                season_id,
                float(current["rating"]),
                float(clamped),
                float(current["rd"]),
                next_rd,
                float(current["volatility"]),
                vol,
                delta,
                "admin_reset" if reset else "admin_adjust",
                reason,
                now_iso,
            ),
        )
        return self.get_rating(int(user_id), pool, tx=tx)

    def rating_history(self, user_id: int, time_control: str | None = None, *, limit: int = 50) -> list[dict[str, Any]]:
        safe_limit = max(1, min(200, int(limit)))
        if time_control:
            pool = rating_pool_for(time_control)
            rows = self.db.fetch_all(
                "SELECT * FROM rating_history WHERE user_id = ? AND time_control = ? "
                "ORDER BY id DESC LIMIT ?",
                (int(user_id), pool, safe_limit),
            )
        else:
            rows = self.db.fetch_all(
                "SELECT * FROM rating_history WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                (int(user_id), safe_limit),
            )
        return [
            {
                "id": int(row["id"]),
                "game_id": row["game_id"],
                "time_control": str(row["time_control"]),
                "old_rating": int(round(float(row["old_rating"]))),
                "new_rating": int(round(float(row["new_rating"]))),
                "delta": int(row["delta"]),
                "kind": str(row["kind"]),
                "reason": str(row["reason"]),
                "created_at": str(row["created_at"]),
            }
            for row in rows
        ]

    def leaderboard(
        self,
        time_control: str = "rapid",
        *,
        scope: str = "global",
        viewer_id: int | None = None,
        page: int = 1,
        page_size: int = 25,
    ) -> dict[str, Any]:
        pool = rating_pool_for(time_control)
        safe_page = max(1, int(page))
        safe_size = max(1, min(100, int(page_size)))
        offset = (safe_page - 1) * safe_size

        params: list[Any] = [pool]
        where = "r.time_control = ? AND u.is_guest = 0 AND u.banned_until IS NULL"
        if scope == "friends" and viewer_id is not None:
            where += (
                " AND (u.id = ? OR u.id IN ("
                "SELECT friend_id FROM friendships WHERE user_id = ? AND status = 'accepted' "
                "UNION SELECT user_id FROM friendships WHERE friend_id = ? AND status = 'accepted'"
                "))"
            )
            params.extend([int(viewer_id), int(viewer_id), int(viewer_id)])

        count_row = self.db.fetch_one(
            f"SELECT COUNT(*) AS cnt FROM ratings r JOIN users u ON u.id = r.user_id WHERE {where}",
            tuple(params),
        )
        total = int(count_row["cnt"] or 0) if count_row else 0
        rows = self.db.fetch_all(
            f"SELECT r.*, u.username, u.display_name FROM ratings r "
            f"JOIN users u ON u.id = r.user_id WHERE {where} "
            f"ORDER BY r.rating DESC, r.games_played DESC, u.username ASC LIMIT ? OFFSET ?",
            tuple([*params, safe_size, offset]),
        )
        entries: list[dict[str, Any]] = []
        for idx, row in enumerate(rows, start=offset + 1):
            rounded = int(round(float(row["rating"])))
            entries.append(
                {
                    "position": idx,
                    "user_id": int(row["user_id"]),
                    "username": str(row["username"]),
                    "display_name": str(row["display_name"]),
                    "rating": rounded,
                    "games_played": int(row["games_played"]),
                    "wins": int(row["wins"]),
                    "losses": int(row["losses"]),
                    "draws": int(row["draws"]),
                    "provisional": bool(int(row["provisional"])),
                    "rank": rank_for_rating(rounded),
                }
            )
        return {
            "time_control": pool,
            "scope": scope,
            "page": safe_page,
            "page_size": safe_size,
            "total": total,
            "entries": entries,
            "ranks": [dict(t) for t in RANKS],
        }

    def list_seasons(self) -> list[dict[str, Any]]:
        rows = self.db.fetch_all("SELECT * FROM seasons ORDER BY id DESC")
        return [
            {
                "id": int(row["id"]),
                "name": str(row["name"]),
                "starts_at": str(row["starts_at"]),
                "ends_at": str(row["ends_at"]),
                "active": bool(int(row["active"])),
                "soft_reset_factor": float(row["soft_reset_factor"]),
            }
            for row in rows
        ]

    def create_season(self, name: str, ends_at: str, *, soft_reset_factor: float | None = None) -> dict[str, Any]:
        factor = (
            float(soft_reset_factor)
            if soft_reset_factor is not None
            else float(RATING_CONFIG["season_soft_reset_factor"])
        )
        factor = max(0.0, min(1.0, factor))
        base = float(RATING_CONFIG["initial_rating"])
        now_iso = _now_iso()
        with self.db.transaction() as tx:
            tx.execute("UPDATE seasons SET active = 0, ends_at = ? WHERE active = 1", (now_iso,))
            season_id = tx.execute(
                "INSERT INTO seasons (name, starts_at, ends_at, active, soft_reset_factor) "
                "VALUES (?, ?, ?, 1, ?)",
                (name.strip() or "New Season", now_iso, ends_at, factor),
            )
            rows = tx.fetch_all("SELECT user_id, time_control, rating, rd FROM ratings")
            for row in rows:
                old_r = float(row["rating"])
                new_r = round(base + (old_r - base) * (1.0 - factor))
                new_rd = min(float(RATING_CONFIG["max_rd"]), float(row["rd"]) + 50.0)
                tx.execute(
                    "UPDATE ratings SET rating = ?, rd = ?, season_id = ?, updated_at = ? "
                    "WHERE user_id = ? AND time_control = ?",
                    (new_r, new_rd, season_id, now_iso, int(row["user_id"]), str(row["time_control"])),
                )
        seasons = self.list_seasons()
        return seasons[0] if seasons else {"id": season_id, "name": name, "active": True}


__all__ = ["RatingService", "elo_update", "glicko2_update"]
