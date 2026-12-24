"""Essential integration tests for the stateless online web stack."""

from __future__ import annotations

import sqlite3
import time
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from chess_project.online.config import FEATURE_FLAG_DEFAULTS, RATING_CONFIG
from chess_project.online.matchmaking import MatchmakingCooldownError
from chess_project.online.migrations.runner import apply_migrations, current_version
from chess_project.online.storage.sqlite import SQLiteStorage
from chess_project.web.server import create_app

PASSWORD = "Passw0rd!123"
ADMIN_PASSWORD = "AdminPass!123"


@pytest.fixture
def app():
    application = create_app(db_path=":memory:")
    yield application
    application.state.chess.db.close()


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def _register(state, username: str, *, role: str = "user", password: str = PASSWORD) -> dict:
    user = state.accounts.register(username, f"{username}@example.com", password, username.title())
    if role != "user":
        state.db.execute("UPDATE users SET role = ? WHERE id = ?", (role, int(user["id"])))
        user = state.accounts.get_user(int(user["id"]))
    return user


def _bearer(state, user_id: int) -> dict[str, str]:
    tokens = state.accounts.create_session_full(int(user_id), remember=True)
    return {"Authorization": f"Bearer {tokens.token}"}


def _users(state, *names: str) -> list[dict]:
    return [_register(state, name) for name in names]


def _bullets(state, white_id: int, black_id: int, now: float):
    game = state.online_games.create_game(
        white_id=int(white_id), black_id=int(black_id), time_control="bullet", rated=True, now=now
    )
    gid = int(game["id"])
    state.online_games.submit_move(gid, int(white_id), "e2e4", expected_move_number=0, now=now)
    state.online_games.submit_move(gid, int(black_id), "e7e5", expected_move_number=1, now=now)
    return gid


def test_migrations_seed_and_legacy_upgrade(tmp_path):
    fresh = SQLiteStorage(tmp_path / "fresh.db")
    assert apply_migrations(fresh) == 2
    assert current_version(fresh) == 2
    flags = {row["name"]: int(row["enabled"]) for row in fresh.fetch_all("SELECT name, enabled FROM feature_flags")}
    assert flags == {name: int(enabled) for name, enabled in FEATURE_FLAG_DEFAULTS.items()}
    season = fresh.fetch_one("SELECT id FROM seasons WHERE active = 1")
    assert season is not None
    fresh.close()

    legacy_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(legacy_path)
    conn.executescript(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        INSERT INTO users (id, username) VALUES (1, 'legacy');
        CREATE TABLE sessions (
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        );
        INSERT INTO sessions VALUES ('raw-token', 1, '2026-01-01T00:00:00+00:00', '2099-01-01T00:00:00+00:00');
        CREATE TABLE games (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            white_id INTEGER,
            black_id INTEGER,
            white_name TEXT NOT NULL,
            black_name TEXT NOT NULL,
            mode TEXT NOT NULL DEFAULT 'bot',
            result TEXT NOT NULL DEFAULT '*',
            final_fen TEXT NOT NULL DEFAULT '',
            bot_level INTEGER,
            started_at DOUBLE PRECISION,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        INSERT INTO games (white_id, black_name, white_name, mode, result, started_at)
        VALUES (1, 'Bot', 'Legacy', 'bot', '*', 1700000000.0);
        """
    )
    conn.commit()
    conn.close()

    legacy = SQLiteStorage(legacy_path)
    assert apply_migrations(legacy) == 2
    session = legacy.fetch_one("SELECT token_hash, remember FROM sessions")
    assert session is not None and session["token_hash"] != "raw-token" and int(session["remember"]) == 1
    game = legacy.fetch_one("SELECT status, finalized, is_bot FROM games")
    assert game is not None and game["status"] == "finished"
    assert int(game["finalized"]) == 1 and int(game["is_bot"]) == 1
    active = legacy.fetch_one(
        "SELECT COUNT(*) AS n FROM games WHERE mode = 'online' AND is_bot = 0 AND status = 'active'"
    )
    assert int(active["n"]) == 0
    legacy.close()


def test_sessions_csrf_and_settings(app, client):
    state = app.state.chess
    registered = client.post(
        "/api/auth/register",
        json={
            "username": "alice",
            "email": "alice@example.com",
            "password": PASSWORD,
            "remember": True,
        },
    )
    assert registered.status_code == 200
    user_id = int(registered.json()["user"]["id"])
    login = client.post(
        "/api/auth/login",
        json={"identifier": "alice", "password": PASSWORD, "remember": True},
    )
    assert login.status_code == 200 and login.json()["remember"] is True
    csrf = login.json()["csrf_token"]
    csrf_headers = {"X-CSRF-Token": csrf}

    assert client.post("/api/settings/reset").status_code == 403
    assert client.post("/api/settings/reset", headers=csrf_headers).status_code == 200
    bad = client.put("/api/settings", json={"settings": {"theme": "invalid"}}, headers=csrf_headers)
    assert bad.status_code == 400
    good = client.put("/api/settings", json={"settings": {"boardTheme": "neon"}}, headers=csrf_headers)
    assert good.status_code == 200 and good.json()["settings"]["boardTheme"] == "neon"

    sessions = client.get("/api/auth/sessions").json()["sessions"]
    assert len(sessions) >= 2 and any(item["current"] for item in sessions)
    other = next(item for item in sessions if not item["current"])
    revoked = client.delete(f"/api/auth/sessions/{other['id']}", headers=csrf_headers)
    assert revoked.status_code == 200
    assert len(client.get("/api/auth/sessions").json()["sessions"]) == len(sessions) - 1

    state.settings.reset(user_id)
    newer = time.time() + 1000.0
    state.settings.merge_with_local(user_id, {"theme": "dark"}, {"theme": newer})
    older = state.settings.merge_with_local(user_id, {"theme": "light"}, {"theme": newer - 10.0})
    assert older["settings"]["theme"] == "dark"
    latest = state.settings.merge_with_local(user_id, {"theme": "light"}, {"theme": newer + 10.0})
    assert latest["settings"]["theme"] == "light"
    reset = state.settings.reset(user_id)
    assert reset["settings"]["theme"] == "dark" and reset["settings"]["boardTheme"] == "ocean"

    logout_all = client.post("/api/auth/logout-all", headers=csrf_headers)
    assert logout_all.status_code == 200 and logout_all.json()["revoked"] >= 1
    assert client.get("/api/auth/me").json()["user"] is None


def test_matchmaking_separation_heartbeat_cancel_and_cooldown(app):
    state = app.state.chess
    now = 1_700_000_000.0
    p1, p2, p3, p4 = _users(state, "mm1", "mm2", "mm3", "mm4")
    assert state.matchmaking.join(int(p1["id"]), time_control="rapid", ranked=True, now=now)["status"] == "searching"
    assert state.matchmaking.join(int(p2["id"]), time_control="rapid", ranked=False, now=now)["status"] == "searching"
    assert state.matchmaking.poll(int(p1["id"]), now=now + 1)["status"] == "searching"
    assert state.matchmaking.poll(int(p2["id"]), now=now + 1)["status"] == "searching"
    assert state.matchmaking.cancel(int(p2["id"]))["cancelled"] is True

    paired = state.matchmaking.join(int(p3["id"]), time_control="rapid", ranked=True, now=now + 2)
    assert paired["status"] == "matched" and paired["game"]["rated"] is True
    assert state.matchmaking.poll(int(p1["id"]), now=now + 3)["game_id"] == paired["game_id"]

    state.matchmaking.join(int(p4["id"]), time_control="rapid", ranked=False, now=now + 4)
    assert state.matchmaking.cleanup_stale(now=now + 4 + 16) == 1
    assert state.matchmaking.poll(int(p4["id"]), now=now + 4 + 16)["status"] == "idle"
    for _ in range(2):
        with state.db.transaction() as tx:
            state.afk.apply_escalation(tx, user_id=int(p4["id"]), game_id=None, kind="timeout", now=now + 20)
    with pytest.raises(MatchmakingCooldownError):
        state.matchmaking.join(int(p4["id"]), time_control="rapid", ranked=False, now=now + 21)


def test_move_errors_and_reconnect(app):
    state = app.state.chess
    now = time.time()
    white, black = _users(state, "movewhite", "moveblack")
    game = state.online_games.create_game(
        white_id=int(white["id"]), black_id=int(black["id"]), time_control="rapid", rated=True, now=now
    )
    gid = int(game["id"])
    white_headers = _bearer(state, int(white["id"]))
    black_headers = _bearer(state, int(black["id"]))
    with TestClient(app) as client:
        out_of_turn = client.post(
            f"/api/online/games/{gid}/move",
            json={"uci": "e7e5", "expected_move_number": 0},
            headers=black_headers,
        )
        assert out_of_turn.status_code == 400
        illegal = client.post(
            f"/api/online/games/{gid}/move",
            json={"uci": "e2e5", "expected_move_number": 0},
            headers=white_headers,
        )
        assert illegal.status_code == 400
        moved = client.post(
            f"/api/online/games/{gid}/move",
            json={"uci": "e2e4", "expected_move_number": 0},
            headers=white_headers,
        )
        assert moved.status_code == 200 and moved.json()["game"]["move_number"] == 1
        conflict = client.post(
            f"/api/online/games/{gid}/move",
            json={"uci": "e7e5", "expected_move_number": 0},
            headers=black_headers,
        )
        assert conflict.status_code == 409 and "Move version conflict" in conflict.json()["detail"]

        state.online_games.heartbeat(gid, int(black["id"]), connected=False, now=time.time())
        disconnected = state.db.fetch_one("SELECT black_disconnected_at FROM games WHERE id = ?", (gid,))
        assert disconnected["black_disconnected_at"] is not None
        recovered = client.get(f"/api/online/games/{gid}", headers=black_headers)
        assert recovered.status_code == 200
        payload = recovered.json()["game"]
        assert payload["fen"] and payload["history_uci"] == ["e2e4"] and payload["legal_moves"]
        reconnected = client.post(
            f"/api/online/games/{gid}/heartbeat", json={"connected": True}, headers=black_headers
        )
        assert reconnected.status_code == 200
        cleared = state.db.fetch_one("SELECT black_disconnected_at FROM games WHERE id = ?", (gid,))
        assert cleared["black_disconnected_at"] is None


def test_no_show_aborts_without_rating_change(app):
    state = app.state.chess
    now = 1_700_000_000.0
    white, black = _users(state, "nowhite", "noblack")
    game = state.online_games.create_game(
        white_id=int(white["id"]), black_id=int(black["id"]), time_control="rapid", rated=True, now=now
    )
    gid = int(game["id"])
    final = state.online_games.finalize_if_expired(gid, now=now + 35)
    assert final["status"] == "aborted" and final["result_reason"] == "no_show"
    assert state.ratings.get_rating(int(white["id"]), "rapid")["rating"] == 1200
    assert state.ratings.get_rating(int(black["id"]), "rapid")["rating"] == 1200
    records = state.afk.list_records(int(white["id"]))
    assert any(record["kind"] == "no_show" for record in records)


def test_timeout_and_abandonment_are_idempotent_and_symmetric(app):
    state = app.state.chess
    now = 1_700_000_000.0
    w1, b1, w2, b2 = _users(state, "timew", "timeb", "awayw", "awayb")
    timeout_id = _bullets(state, int(w1["id"]), int(b1["id"]), now)

    before = state.online_games.get_game(timeout_id, now=now + 30)
    assert before["status"] == "active"
    final = state.online_games.finalize_if_expired(timeout_id, now=now + 61)
    assert final["status"] == "finished" and final["result_reason"] == "timeout" and final["result"] == "0-1"
    white_rating = state.ratings.get_rating(int(w1["id"]), "bullet")["rating"]
    black_rating = state.ratings.get_rating(int(b1["id"]), "bullet")["rating"]
    assert white_rating < 1200 < black_rating and (1200 - white_rating) == (black_rating - 1200)
    game_history = state.db.fetch_all(
        "SELECT id FROM rating_history WHERE game_id = ? AND kind = 'game'", (timeout_id,)
    )
    assert len(game_history) == 2
    again = state.online_games.finalize_if_expired(timeout_id, now=now + 62)
    assert again["rating_changes"] == final["rating_changes"]
    assert state.ratings.get_rating(int(w1["id"]), "bullet")["rating"] == white_rating
    assert len(state.db.fetch_all("SELECT id FROM rating_history WHERE game_id = ? AND kind = 'game'", (timeout_id,))) == 2

    abandon_game = state.online_games.create_game(
        white_id=int(w2["id"]), black_id=int(b2["id"]), time_control="rapid", rated=True, now=now
    )
    abandon_id = int(abandon_game["id"])
    state.online_games.submit_move(abandon_id, int(w2["id"]), "e2e4", expected_move_number=0, now=now)
    state.online_games.submit_move(abandon_id, int(b2["id"]), "e7e5", expected_move_number=1, now=now)
    state.online_games.heartbeat(abandon_id, int(b2["id"]), connected=False, now=now + 1)
    still_active = state.online_games.finalize_if_expired(abandon_id, now=now + 60)
    assert still_active["status"] == "active"
    abandoned = state.online_games.finalize_if_expired(abandon_id, now=now + 62)
    assert abandoned["status"] == "finished" and abandoned["result_reason"] == "abandonment"
    assert abandoned["result"] == "1-0"
    assert state.ratings.get_rating(int(w2["id"]), "rapid")["rating"] > 1200
    assert state.ratings.get_rating(int(b2["id"]), "rapid")["rating"] < 1200


def test_repeat_afk_penalty_and_anti_farm_cap(app):
    state = app.state.chess
    now = 1_700_000_000.0
    white, black = _users(state, "repeatw", "repeatb")
    for _ in range(3):
        with state.db.transaction() as tx:
            state.afk.apply_escalation(tx, user_id=int(white["id"]), game_id=None, kind="timeout", now=now)
    gid = _bullets(state, int(white["id"]), int(black["id"]), now)
    final = state.online_games.finalize_if_expired(gid, now=now + 61)
    changes = final["rating_changes"]
    white_change = changes[str(white["id"])]
    black_change = changes[str(black["id"])]
    assert black_change["delta"] > 0
    assert white_change["delta"] == -black_change["delta"] - 8
    afk_record = state.db.fetch_one(
        "SELECT penalty_points FROM afk_records WHERE game_id = ? AND user_id = ?",
        (gid, int(white["id"])),
    )
    assert afk_record is not None and int(afk_record["penalty_points"]) == 8

    farm_white, farm_black = _users(state, "farmw", "farmb")
    now_iso = datetime.now(timezone.utc).isoformat()
    for _ in range(int(RATING_CONFIG["anti_farm_soft_cap"])):
        state.db.execute(
            "INSERT INTO rating_history "
            "(game_id, user_id, opponent_id, time_control, old_rating, new_rating, delta, kind, reason, created_at) "
            "VALUES (NULL, ?, ?, 'rapid', 1200, 1200, 0, 'game', 'test', ?)",
            (int(farm_white["id"]), int(farm_black["id"]), now_iso),
        )
    softened = state.ratings.pre_game_expectation(int(farm_white["id"]), int(farm_black["id"]), "rapid")
    expected_soft = max(0.1, float(RATING_CONFIG["anti_farm_decay_factor"]))
    assert softened["anti_farm_multiplier"] == round(expected_soft, 3)
    for _ in range(int(RATING_CONFIG["anti_farm_hard_cap"]) - int(RATING_CONFIG["anti_farm_soft_cap"])):
        state.db.execute(
            "INSERT INTO rating_history "
            "(game_id, user_id, opponent_id, time_control, old_rating, new_rating, delta, kind, reason, created_at) "
            "VALUES (NULL, ?, ?, 'rapid', 1200, 1200, 0, 'game', 'test', ?)",
            (int(farm_white["id"]), int(farm_black["id"]), now_iso),
        )
    capped = state.ratings.pre_game_expectation(int(farm_white["id"]), int(farm_black["id"]), "rapid")
    assert capped["anti_farm_multiplier"] == 0.0 and capped["white"]["win"] == 0


def test_admin_rbac_reauth_audit_and_reversal(app, client):
    state = app.state.chess
    admin = _register(state, "admin1", role="admin", password=ADMIN_PASSWORD)
    moderator = _register(state, "mod1", role="moderator")
    plain = _register(state, "plain1")
    role_target = _register(state, "roletarget")
    reset_target = _register(state, "resettarget")
    delete_target = _register(state, "deletetarget")
    game_white, game_black = _users(state, "reversew", "reverseb")

    assert client.get("/api/admin/stats", headers=_bearer(state, int(plain["id"]))).status_code == 403
    mod_headers = _bearer(state, int(moderator["id"]))
    forbidden = client.post(
        f"/api/admin/users/{admin['id']}/moderate",
        json={"kind": "mute", "reason": "test moderator guard", "duration_hours": 1},
        headers=mod_headers,
    )
    assert forbidden.status_code == 403

    with state.db.transaction() as tx:
        state.ratings.adjust_rating(
            tx,
            user_id=int(reset_target["id"]),
            time_control="rapid",
            new_rating=1500,
            reason="test setup",
        )
    now = 1_700_000_000.0
    gid = _bullets(state, int(game_white["id"]), int(game_black["id"]), now)
    finished = state.online_games.finalize_if_expired(gid, now=now + 61)
    assert finished["status"] == "finished"
    assert state.ratings.get_rating(int(game_white["id"]), "bullet")["rating"] != 1200

    admin_headers = _bearer(state, int(admin["id"]))
    actions = [
        (
            f"/api/admin/users/{role_target['id']}/role",
            {"role": "moderator", "reason": "test role change"},
            "user.change_role",
        ),
        (
            f"/api/admin/users/{reset_target['id']}/rating/reset",
            {"time_control": "rapid", "reason": "test rating reset"},
            "rating.reset",
        ),
        (
            f"/api/admin/games/{gid}/reverse",
            {"reason": "test result reversal"},
            "game.reverse_result",
        ),
        (
            f"/api/admin/users/{delete_target['id']}/delete",
            {"reason": "test account deletion"},
            "user.delete",
        ),
    ]
    wrote_actions: set[str] = set()
    for path, payload, expected_action in actions:
        assert client.post(path, json=payload, headers=admin_headers).status_code == 403
        wrong = client.post(path, json={**payload, "admin_password": "wrong-password"}, headers=admin_headers)
        assert wrong.status_code == 403
        ok = client.post(path, json={**payload, "admin_password": ADMIN_PASSWORD}, headers=admin_headers)
        assert ok.status_code == 200, ok.text
        wrote_actions.add(expected_action)

    assert state.accounts.get_user(int(role_target["id"]))["role"] == "moderator"
    assert state.ratings.get_rating(int(reset_target["id"]), "rapid")["rating"] == 1200
    assert state.ratings.get_rating(int(game_white["id"]), "bullet")["rating"] == 1200
    assert state.ratings.get_rating(int(game_black["id"]), "bullet")["rating"] == 1200
    assert state.accounts.get_user(int(delete_target["id"])) is None
    audit_actions = {row["action"] for row in state.db.fetch_all("SELECT action FROM audit_log")}
    assert wrote_actions <= audit_actions


def test_stateless_room_create_join_and_move(app, client):
    state = app.state.chess
    host = _register(state, "room_host")
    guest = _register(state, "room_guest")
    host_headers = _bearer(state, int(host["id"]))
    guest_headers = _bearer(state, int(guest["id"]))

    created = client.post(
        "/api/rooms",
        json={"color": "white", "time_control": "rapid", "rated": False},
        headers=host_headers,
    )
    assert created.status_code == 200, created.text
    body = created.json()
    code = body["room"]["code"]
    gid = body["game"]["id"]
    assert code and body["game"]["stateless"] is True
    assert body["game"]["status"] == "waiting"
    assert body["game"]["waiting"] is True
    assert body["game"]["legal_moves"] == []

    info = client.get(f"/api/rooms/{code}", headers=guest_headers)
    assert info.status_code == 200
    assert info.json()["room"]["status"] == "waiting"

    # Unauthenticated join is rejected cleanly.
    assert client.post(f"/api/rooms/{code}/join", json={}).status_code == 401

    joined = client.post(f"/api/rooms/{code}/join", json={}, headers=guest_headers)
    assert joined.status_code == 200, joined.text
    jgame = joined.json()["game"]
    assert jgame["id"] == gid
    assert jgame["status"] == "active"
    assert jgame["waiting"] is False
    assert jgame["white_id"] == int(host["id"])
    assert jgame["black_id"] == int(guest["id"])

    # A third user cannot join a full room.
    third = _register(state, "room_third")
    assert client.post(f"/api/rooms/{code}/join", json={}, headers=_bearer(state, int(third["id"]))).status_code == 400

    # Host can now make the first move through the stateless online API.
    mv = client.post(
        f"/api/online/games/{gid}/move",
        json={"uci": "e2e4", "expected_move_number": 0},
        headers=host_headers,
    )
    assert mv.status_code == 200, mv.text
    assert mv.json()["game"]["move_number"] == 1
    assert mv.json()["game"]["turn"] == "black"

    # In-game chat: players can send/read incrementally, outsiders cannot post.
    assert client.post(f"/api/online/games/{gid}/chat", json={"body": "hi"}, headers=_bearer(state, int(third["id"]))).status_code == 403
    assert client.post(f"/api/online/games/{gid}/chat", json={"body": "   "}, headers=host_headers).status_code == 400
    sent1 = client.post(f"/api/online/games/{gid}/chat", json={"body": "glhf!"}, headers=host_headers)
    assert sent1.status_code == 200, sent1.text
    m1_id = sent1.json()["message"]["id"]
    sent2 = client.post(f"/api/online/games/{gid}/chat", json={"body": "you too!"}, headers=guest_headers)
    assert sent2.status_code == 200, sent2.text
    all_msgs = client.get(f"/api/online/games/{gid}/chat", headers=guest_headers).json()["messages"]
    assert [m["body"] for m in all_msgs] == ["glhf!", "you too!"]
    after_msgs = client.get(f"/api/online/games/{gid}/chat?after_id={m1_id}", headers=host_headers).json()["messages"]
    assert [m["body"] for m in after_msgs] == ["you too!"]
