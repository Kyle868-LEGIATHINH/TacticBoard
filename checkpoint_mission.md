# Mission Checkpoint

## User constraints

- English only in documentation, comments, plans, and new code.
- Workspace: `/Users/giathinh/Chess`.
- Target the new graphical web UI folder `chess_project/web/` (matching the desktop UI and sharing `chess_project/engine` and `chess_project/services`).
- Do NOT touch or import from the legacy `chess_web/` directory.
- Keep local mode working: `run_web.py` (`chess_project.web.server:app`, SQLite, in-process game manager) must continue working seamlessly alongside the stateless online multiplayer mode.
- Do not delete existing engine code. Preserve existing tests.
- Keep user-facing text in i18n files through `t("key")` for desktop.
- User is low on funds: run only essential, targeted tests.
- Do not commit or create branches.
- Full web plan is in `PLAN.md` and `WEB_PLAN.md`, updated to target `chess_project/web/`.

## Completed

### Desktop bug fixes (`bug.md`)

- All desktop engine fallback, `"auto"` preference preservation, Stockfish controls, human-like bot timing, settings persistence/i18n, and 8 regression tests in `chess_project/desktop/tests/test_desktop_fixes.py` are complete and passing.

### Plan update for new UI target

- Updated `PLAN.md` and `WEB_PLAN.md` so Phase 2 targets `chess_project/web/` + `chess_project/online/` + `chess_project/admin/`, leaving `chess_web/` untouched as legacy.

### Online backend in `chess_project/online/` and `chess_project/services/`

- `chess_project/online/config.py`: single config reference (`TIME_CONTROLS`, `RANKED_TIME_CONTROLS`, `RANKS`, `RATING_CONFIG`, `AFK_CONFIG`, `MATCHMAKING_CONFIG`, `FEATURE_FLAG_DEFAULTS`, `TRANSPORT_CONFIG`, `rank_for_rating`, `grace_seconds_for`, `config_reference`) with env overrides.
- `chess_project/online/storage/`: `Storage` and `Transaction` interface, thread-safe `SQLiteStorage`, `PostgresStorage` (`?` -> `%s`, `INSERT OR IGNORE/REPLACE` translation, `RETURNING id`, `FOR UPDATE SKIP LOCKED`), and `storage_from_env()` / `create_storage()` defaulting local SQLite to `chess_project/web/data/neon_chess.db`.
- `chess_project/online/migrations/` and `chess_project/online/migrate.py`: portable `SCHEMA_V1` + `to_postgres()`, `apply_migrations()`, feature-flag & Season 1 seeding, and idempotent legacy SQLite upgrade (`_upgrade_legacy_sqlite` + `_normalize_legacy_games`) that migrates old `sessions` hashes and marks legacy/bot games as `is_bot=1` / `status='finished'` so old bot games never collide with live online games.
- `chess_project/services/database.py`, `rate_limit.py`, `analysis_service.py`, `accounts.py`:
  - `Database` now runs `apply_migrations(self)` and implements `.transaction()`, `.executescript()`, `.table_exists()` (`Storage`-compatible).
  - `RateLimiter` supports both `db.transaction()` and legacy `db.connection()`.
  - `AccountService` uses `SessionService` (hashed tokens) and `LoginThrottle`, supports Remember Me, TOTP 2FA verification, persistent Guest creation and in-place Guest -> Full Account upgrade, single-use password resets, and safe public serialization without exposing password hashes or TOTP secrets.
- `chess_project/online/sessions.py`: hashed tokens (`HMAC-SHA256` with `SESSION_SECRET` or `SHA-256`), 30-day sliding Remember Me + 24h token rotation, CSRF verification, active device session list (no raw IP), per-session revocation, password reset tokens, and brute-force login throttle.
- `chess_project/online/settings_service.py`: schema-versioned per-user settings JSON with validation, partial updates, per-key timestamps, newer-timestamp-wins `merge_with_local`, and `reset`.
- `chess_project/online/ratings.py`: Glicko-2 and classic Elo modes, placement games, pre-game expected deltas, atomic & idempotent `apply_game_result` (symmetric deltas, anti-farming repeat-pair decay & cap, AFK extra penalty on loser only while winner gets full credit), `reverse_game_result`, admin `adjust_rating` / reset, paginated global & friends leaderboards, and seasons with soft reset.
- `chess_project/online/afk.py`: rolling-window AFK / abandonment / no-show tracking with linear time decay and configurable escalation (`warning` -> `5m` / `15m` / `60m` cooldowns -> extra rating penalty -> admin flag).
- `chess_project/online/stateless_games.py`: database-persisted human-vs-human games using `chess_project.engine.board.Board`, optimistic concurrency on `expected_move_number`, timestamp-derived clocks, idempotent `finalize_if_expired` (first-move no-show abort without rating loss, clock timeout, abandonment grace, both-players-away handling), draw offer/accept/decline/claim, resign, pre-move abort, heartbeat/reconnect state recovery, and manual-review fair-play flagging.
- `chess_project/online/realtime.py`: versioned `RealtimeTransport` (`InProcessTransport`, `PollingTransport`, `AblyTransport` REST publish + signed short-lived token requests).
- `chess_project/online/matchmaking.py`: transactional queue join/poll/cancel/cleanup with row locking (`FOR UPDATE SKIP LOCKED` on PostgreSQL, `BEGIN IMMEDIATE` on SQLite), ranked/casual separation, `"any"` time control support, widening rating windows, repeat-opponent avoidance, color-history balancing, cooldown/ban/active-game checks, and casual-only bot offers.

### Admin backend & CLI

- `chess_project/online/admin_service.py`: server-side RBAC (`user`, `moderator`, `admin`), moderator-cannot-act-on-admin rules, password re-auth with lockout for dangerous actions (`delete_account`, `change_role`, `reset_rating`, `reverse_game_result`), append-only `audit_log`, user moderation, rating adjust/reset, live game cancellation, result reversal (restoring ratings), AFK/report/fair-play management, announcements, system stats, and feature flags.
- `chess_project/admin/__main__.py`: `python -m chess_project.admin create-admin` interactive bootstrap CLI with strong password check, Argon2 hashing, optional TOTP 2FA enrollment, and `DATABASE_URL` / SQLite support.

### FastAPI routes & Graphical Web Frontend (`chess_project/web/`)

- Wired `chess_project/web/api/auth.py`, `online.py`, `admin.py`, `deps.py`, `analysis.py` (blocking hints/analysis during live human games), `state.py`, and `server.py` (CSRF & Origin checks, Secure/HttpOnly/SameSite cookies, maintenance mode guard, `DATABASE_URL` auto-selection, `/admin` SPA route, `/api/cron/cleanup`). Verified with `TestClient` smoke test.
- Added frontend modules in `chess_project/web/static/`:
  - `js/theme-boot.js` (synchronous pre-paint theme/board/pieces/coords bootstrapper, zero flash)
  - `js/browser_engine.js` (Stockfish WASM Web Worker loader from `/static/assets/engine/stockfish.js`)
  - `js/api.js` (CSRF header propagation + `put`), `js/core.js`, `js/state.js` (server settings sync & merge)
  - `js/pages_account.js` (Home with Quick Auto-Match & live game rejoin, Login/Register/Guest/2FA/Reset, Profile with rank badges & rating progression graph & guest upgrade, Leaderboards with Global/Friends & Seasons, Settings with Reset & Active Device Sessions)
  - `js/admin.js` (full `/admin` panel: Overview & Feature Flags, Users & Moderation, Live Games & Result Reversals, Queue/AFK/Reports, Announcements & Audit Log)
  - `js/play.js` (Auto-Match bar, Ranked/Casual toggle, queue modal with casual bot offer, Match Found splash, stateless live game play with WS reconnect + HTTP recovery, first-move timer, "Opponent seems away" + "Claim Win" banner, ranked restrictions, and animated `+12 / -9` rating delta on game-over)
  - `js/main.js` (SPA router supporting `#/*` and `/admin`)
  - All 14 JS modules verified with `node --input-type=module --check`.

## Final delivery status

- Task 1 complete: `api/index.py`, `vercel.json`, lean `requirements-web.txt`, `.env.example`, and English README deployment/limits/configuration sections.
- Task 2 complete: `chess_project/web/tests/test_online_web.py` covers migrations/legacy upgrade, sessions/CSRF/settings, matchmaking, stateless games/clocks/AFK/ratings, reconnect recovery, and admin RBAC/reauth/audit/reversal.
- Verification: `NEON_CHESS_NO_STOCKFISH_DISCOVERY=1 .venv/bin/python -m pytest chess_project/web/tests/test_online_web.py chess_project/desktop/tests/test_desktop_fixes.py -q` -> `16 passed, 1 warning`.
- No remaining implementation tasks.

### Original remaining checklist (completed)

1. **Vercel config and documentation**:
   - Create Vercel ASGI entrypoint (`api/index.py` exporting `app` from `chess_project.web.server`), minimal `vercel.json` (rewrites to `/api/index.py`, static caching headers for `/static/assets/*`, optional `/api/cron/cleanup` schedule), lean `requirements-web.txt` (excluding `PyQt6` and `textual`, adding `argon2-cffi` and `psycopg[binary]`), and `.env.example`.
   - Update `README.md` with English sections: **Deploy on Vercel** (step-by-step setup, env vars, hosted PostgreSQL, migrations via `python -m chess_project.online.migrate`, admin creation via `python -m chess_project.admin create-admin`, Ably optional keys), **Limits and costs** table, and a unified **Configuration reference** for all rating, AFK, and matchmaking parameters.
2. **Essential automated tests (`chess_project/web/tests/`)**:
   - Write compact, high-value tests covering:
     - Storage & migrations (including legacy SQLite upgrade & bot-game normalization)
     - Sessions (login, remember me, expiry, revoke, logout all, CSRF 403) & settings (validation, timestamp merge, reset)
     - Stateless game flow with two simulated clients, optimistic `expected_move_number` conflict, timestamp-derived clock timeout, no-show abort (unchanged rating + `afk_records`), abandonment grace & claim win, reconnect recovery
     - Ranked ratings (idempotent exactly-once update, symmetric deltas, anti-farming decay/cap, AFK extra penalty escalation)
     - Matchmaking (pairing, ranked vs casual separation, rating window widening, color balance, cooldown block, heartbeat expiry, instant cancel)
     - Admin (403 for non-admins, moderator-cannot-act-on-admin, audit log written, password re-auth required for dangerous actions, result reversal restoring ratings)
   - Run only targeted tests (`chess_project/web/tests`, plus essential core/desktop checks) to conserve tokens.
