# DeepSeek Handover (Low-Token Resume)

## Hard Rules (Read First)
1. **English / ASCII only**: Never write Vietnamese. Your proxy blocks Vietnamese text.
2. **Masked file reader**: `README.md` and some `chess_project/` files contain Vietnamese strings. NEVER open them raw. If you must inspect a file that may contain Vietnamese, mask non-ASCII:
   `python3 -c "import sys,re;print(re.sub(r'[^\x00-\x7f]','?',open(sys.argv[1],encoding='utf8').read()))" <file> | tail -120`
3. **Target folder**: `chess_project/web/` + `chess_project/online/` + `chess_project/admin/` (all pure ASCII). **NEVER touch or import `chess_web/`** (legacy, abandoned).
4. **Do NOT re-explore**: Steps 1-6 are 100% finished and verified. Do NOT read existing modules unless a test fails. Keep `run_web.py` (`chess_project.web.server:app`) working. No git commits/branches.
5. **Minimal token budget**: Run ONLY the single targeted pytest command listed at the bottom. Never run full test suites or Perft.

## Already Completed (Do Not Redo)
- Desktop fixes (`bug.md`) + `PLAN.md` + `WEB_PLAN.md` updated to target `chess_project/web/`.
- `chess_project/online/`:
  - `config.py`: `TIME_CONTROLS`, `RANKED_TIME_CONTROLS`, `RANKS`, `RATING_CONFIG`, `AFK_CONFIG`, `MATCHMAKING_CONFIG`, `FEATURE_FLAG_DEFAULTS`, `TRANSPORT_CONFIG`, `config_reference()`.
  - `storage/` (`Storage`, `SQLiteStorage`, `PostgresStorage`, `create_storage`, `storage_from_env`) + `migrations/` (`SCHEMA_V1`, `to_postgres`, `apply_migrations`, `current_version`, legacy SQLite upgrade & bot-game normalization) + `migrate.py` (`python -m chess_project.online.migrate`).
  - `sessions.py` (`SessionService` hashed tokens, 30d sliding remember-me + 24h rotation, CSRF `verify_csrf`, device list, password reset, `LoginThrottle`).
  - `settings_service.py` (`SettingsService`: `get`, `update`, `merge_with_local`, `reset`).
  - `ratings.py` (`RatingService`: Glicko-2/Elo, `apply_game_result`, `reverse_game_result`, `adjust_rating`, `pre_game_expectation`, `leaderboard`, `create_season`).
  - `afk.py` (`AfkService`: rolling decay, cooldowns, rating penalties, `clear_records`).
  - `stateless_games.py` (`StatelessGameService`: `create_game`, `submit_move` with `expected_move_number`, derived clocks, `finalize_if_expired`, `heartbeat`, `claim_timeout`, `offer_or_respond_draw`, `resign`, `abort_game`).
  - `realtime.py` (`InProcessTransport`, `PollingTransport`, `AblyTransport`, `create_transport`).
  - `matchmaking.py` (`MatchmakingService`: `join`, `poll`, `cancel`, `cleanup_stale`).
  - `admin_service.py` (`AdminService`: RBAC 403, moderator-vs-admin guard, password re-auth for `delete_account`/`change_role`/`reset_rating`/`reverse_game_result`, append-only `audit_log`, announcements, stats, feature flags).
- `chess_project/admin/__main__.py`: `python -m chess_project.admin create-admin`.
- `chess_project/web/`:
  - `server.py`: `create_app(db_path=..., config_path=..., storage=...)` and `app = create_app()`. Enforces `X-CSRF-Token` on cookie-authenticated `POST/PUT/PATCH/DELETE` (exempt: `/api/auth/login`, `/api/auth/register`, `/api/auth/guest`, `/api/auth/password-reset/*`, `/api/cron/cleanup`), Origin check, maintenance mode (503).
  - Routes wired in `api/auth.py`, `api/online.py`, `api/admin.py`, `api/analysis.py`.
  - Complete SPA frontend in `chess_project/web/static/` (`theme-boot.js`, `browser_engine.js`, `api.js`, `state.js`, `pages_account.js`, `admin.js`, `play.js`, `main.js`) -- all 14 JS files syntax-checked.

## Remaining Work (Only 2 Tasks Left)

### Task 1: Vercel Config & Docs
1. **`api/index.py`**: Export ASGI `app` from `chess_project.web.server` (`from chess_project.web.server import app`).
2. **`vercel.json`**: Minimal Vercel config routing `/static/(.*)` and `/favicon.svg` to `chess_project/web/static/...` (with long cache headers on `/static/assets/(.*)`) and rewriting API/SPA paths to `/api/index.py`, plus optional daily/periodic cron for `/api/cron/cleanup` (note Hobby plan cron limits in docs).
3. **`requirements-web.txt`**: Make it lean for Vercel serverless bundle size -- REMOVE `-r requirements.txt` (which pulls `PyQt6` and `textual`!). Include only: `fastapi>=0.110`, `uvicorn[standard]>=0.29`, `httpx>=0.27`, `websockets>=12.0`, `argon2-cffi>=23.1`, `psycopg[binary]>=3.1`.
4. **`.env.example`**: Document `DATABASE_URL`, `SESSION_SECRET`, `ALLOWED_ORIGINS`, `ENGINE_MODE=browser`, `REALTIME_TRANSPORT=auto`, `ABLY_API_KEY`, `CRON_SECRET`, plus optional rating/AFK/matchmaking overrides. Never include real secrets or admin passwords.
5. **`README.md`**: Append (using Python append so you never read raw Vietnamese lines at top of `README.md`!) English sections:
   - `## Deploy on Vercel` (project setup, env vars, hosted PostgreSQL, optional Ably keys, running `python -m chess_project.online.migrate`, creating first admin via `python -m chess_project.admin create-admin`, `run_web.py` local mode note, Stockfish WASM bundle note at `chess_project/web/static/assets/engine/stockfish.js`).
   - `### Limits and costs` markdown table (Vercel Function duration/WebSocket limits, cron availability, Postgres & Ably free/paid tiers, reminder to verify current plan terms).
   - `### Online configuration reference` summarizing parameters in `chess_project/online/config.py`.

### Task 2: Essential Tests (`chess_project/web/tests/test_online_web.py`)
Create ONE compact test file `chess_project/web/tests/test_online_web.py` using `create_app(db_path=":memory:")` + `fastapi.testclient.TestClient` and direct service calls with injected `now: float` timestamps (no `time.sleep`!):
1. **Migrations & legacy upgrade**: fresh SQLite reaches version 2 with seeded `feature_flags` and `seasons`; legacy SQLite DB with old `sessions(token,...)` and `games(mode='bot')` upgrades cleanly with 0 active online games.
2. **Sessions, CSRF & Settings**: register/login (`remember=True`), cookie mutation without `X-CSRF-Token` -> 403, with `X-CSRF-Token` -> 200, session list/revoke, logout-all, `PUT /api/settings` validation (400 on bad enum), timestamp `merge_with_local` (newer wins), reset.
3. **Stateless Game, Clocks, AFK & Ratings**:
   - Two players pair via `MatchmakingService` (ranked vs casual separated; cancel & heartbeat expiry & cooldown block tested).
   - Optimistic `expected_move_number` conflict -> 409 (`MoveConflict`); out-of-turn / illegal move -> 400.
   - First-move no-show (`now + 35`) -> `status == "aborted"`, `result_reason == "no_show"`, ratings unchanged (1200), `afk_records` recorded.
   - Clock timeout & abandonment after grace -> lazy `finalize_if_expired` updates ratings **exactly once** (second call is idempotent), symmetric delta (except repeat-offender AFK penalty on loser only while winner gets full win credit), anti-farming decay/cap.
   - Reconnect (`GET /api/online/games/{id}` + `heartbeat(connected=True)`) recovers full state and clears disconnect timestamp.
4. **Admin RBAC, Re-auth, Audit & Result Reversal**:
   - Non-admin `GET /api/admin/stats` -> 403.
   - Moderator acting on admin -> 403.
   - Admin dangerous actions (`change_role`, `reset_rating`, `reverse_game_result`, `delete_account`) reject wrong/missing `admin_password` (403), succeed with valid password, write `audit_log`, and `reverse_game_result` restores both players' ratings to 1200.

### Final Verification Command (Run Only This)
```bash
NEON_CHESS_NO_STOCKFISH_DISCOVERY=1 .venv/bin/python -m pytest chess_project/web/tests/test_online_web.py chess_project/desktop/tests/test_desktop_fixes.py -q
```
(Note: if `TestClient` emits a Starlette/httpx warning or sandbox blocks TCP sockets, `TestClient` works in-process without sockets. Update `checkpoint_mission.md` once green.)
