# Neon Chess Project Plan

## Phase 1 - Pure Python desktop application (complete)

The `chess_project/` package uses Python 3.11+ and only the standard library for
the chess engine.

```text
chess_project/
  engine/                 # Bitboard board, rules, search, evaluation, analysis
    base.py               # EngineBase interface + engine factory
    native_engine.py      # "Original model" (negamax alpha-beta)
    stockfish/            # UCI adapter running Stockfish in a separate process
    board.py              # FEN, SAN, UCI, Chess960, draw rules
    search.py             # Iterative deepening, TT, quiescence, MultiPV
    evaluation.py         # Material, PST, structure, king safety, mobility
    analysis.py           # Move classification, accuracy, hints
    perft.py              # Move-generator validation
  services/               # Accounts, games, puzzles, learning, community, LAN
  data/                   # Original lessons and puzzle content
  ui/                     # Terminal Textual UI (themes)
  desktop/                # PyQt6 desktop UI
  tests/                  # Perft, rules, engine, services, terminal, mock UCI
```

Completed milestones:

1. Bitboard engine and all chess rules, Chess960, FEN/PGN/SAN/UCI.
2. Perft matches the start position (depth 1-5) and Kiwipete (depth 1-3).
3. Negamax alpha-beta search, iterative deepening, quiescence, Zobrist TT,
   move ordering, null-move, LMR, time management and MultiPV.
4. Two selectable engines: Original model and Stockfish over UCI with safe
   fallback.
5. Account service with Argon2, SQLite, Elo and engine-specific stats, puzzles,
   lessons, analysis, community, spectating, vote chess and LAN.
6. Textual terminal UI: mouse, shortcuts, command bar, themes, engine selector.
7. PyQt6 desktop UI with Stockfish default, strength/version controls, bot
   timing, piece animations, settings and i18n.

## Phase 2 - Web application and Vercel target (in progress)

The graphical web application lives in `chess_project/web/` (matching the
desktop UI and sharing `chess_project/engine` and `chess_project/services`).
The older `chess_web/` folder is legacy and left untouched. Local mode
(`run_web.py`, `chess_project.web.server:app`, SQLite, in-process game manager)
remains supported alongside the stateless online API (`chess_project/online/`),
which never relies on process memory or local files in production.

### Vercel target, ranked mode, automatic rating, AFK handling, automatic matchmaking, sessions and admin

#### Vercel assumptions

Live Vercel documentation was not fetched while writing this plan, so the
implementation keeps Vercel-specific configuration minimal and records these
working assumptions:

- Vercel Functions are stateless and a request may land on a different instance
  than the previous request or WebSocket reconnect.
- The local filesystem is ephemeral and read-only in production; SQLite and
  local files must never be the production source of truth.
- Function execution has a maximum duration, and WebSocket connections are
  closed when that limit is reached.
- Static assets in `chess_project/web/static/` are served by Vercel (or
  FastAPI in local mode) with cache headers.
- Production persistence uses a hosted PostgreSQL database reached through
  `DATABASE_URL`; local development uses SQLite through the same storage
  interface.
- `vercel.json` is kept minimal (build, static output, function entrypoint,
  optional cron). Exact plan limits, cron availability and terms must be
  verified against the user's current Vercel plan before deployment.

#### Architecture

- **Frontend**: static files in `chess_project/web/static/`, matching the
  desktop UI and supporting the light/dark/system theme switch.
- **Browser engine**: Stockfish WASM runs in a Web Worker for bots, hints,
  analysis, review and puzzles. `ENGINE_MODE=browser` is the only supported
  mode on Vercel. The server never trusts browser engine output for ratings or
  leaderboards.
- **API**: FastAPI (ASGI) exported as a Vercel Function for auth, sessions,
  settings, profiles, puzzles, lessons, history, leaderboards, matchmaking,
  game moves and admin. Keep the function bundle small by using a lean
  `requirements-web.txt` without desktop dependencies.
- **Storage**: a storage interface with two implementations:
  - SQLite for local mode.
  - PostgreSQL for production (`DATABASE_URL`).
  - Versioned SQL migrations plus a script to apply them.
- **Required tables**: `users`, `sessions`, `user_settings`, `games`, `moves`,
  `ratings`, `rating_history`, `matchmaking_queue`, `afk_records`, `seasons`,
  `reports`, `bans`, `audit_log`, `announcements`, `feature_flags`, plus the
  existing content tables (puzzles, lessons, communities, etc.).

#### Stateless multiplayer (human vs human)

- Game state lives in the database: position/FEN, move list, move number
  (version), players, clock settings, remaining time per player, timestamp of
  the last move, status, rated flag, result and result reason (checkmate,
  resign, timeout, abandonment, afk, draw types, abort).
- Every move is a request: validate legality with `engine/core`, check the
  expected move number (reject duplicates and out-of-turn moves), update the
  state in one atomic transaction with optimistic concurrency, then publish the
  new state to the opponent and spectators.
- Clocks are derived from stored timestamps; no background ticking. Clients
  show a local countdown and re-sync on every message. Timeout, abandonment
  and draw agreements are verified by the server. Any client may call
  "claim timeout"; the server checks the clocks itself and also checks lazily
  on every request for that game.
- One idempotent `finalize_if_expired(game)` ends a game when its clock,
  abandonment grace or first-move timer has run out and applies the rating
  update exactly once. It is called on every read or write of the game, on
  every matchmaking poll, on profile and leaderboard reads that involve
  unfinished games, on `claim timeout`, and from an optional Vercel Cron
  cleanup job. Correctness never depends on the cron job.
- Reconnect: the client fetches the full state from the API, then resubscribes.
  The disconnect grace period is computed from timestamps.

#### Realtime transport behind an interface

- `RealtimeTransport` interface with implementations:
  1. In-process WebSocket for local mode.
  2. Vercel native WebSocket when it fits within the duration limit, with
     automatic reconnect and fallback to polling or Server-Sent Events.
  3. Hosted pub/sub (Ably as the reference implementation) selected by
     environment variables, with short-lived API-issued channel tokens.
- The browser reconnects with backoff and always recovers state from the API,
  so a missed message never corrupts a game. The protocol is versioned and
  documented. Game logic stays independent of transport so the game server can
  move to a separate VPS later without rewriting rules.

#### Login sessions that are remembered

- Server-side sessions in the database storing only a hash of the session
  token, sent as `Secure`, `HttpOnly`, `SameSite` cookies. No in-memory
  sessions.
- "Remember me": a long-lived session (30 days) with sliding expiration and
  token rotation; without it, a browser-session cookie. Guest sessions persist
  and can be upgraded to full accounts without losing history.
- Account pages: active session list (device and last-seen time, no raw IP),
  log out this device, log out all devices, change password (revoking other
  sessions), password reset with expiring single-use tokens. Brute-force
  protection and rate limits on login.
- CSRF protection for state-changing routes, Argon2/bcrypt, input validation
  everywhere.

#### Per-user settings that follow the account

- Settings stored server-side per user as JSON with a schema version and
  validation: theme (System/Light/Dark), board colors, piece set, sounds and
  volume, animation level, particle effects, bot speed, premove, auto-queen,
  move confirmation, coordinates, language, default engine strength mode and
  values, last-used New Game options, notification preferences and auto-match
  preferences (default time control, ranked or casual).
- `GET`/`PUT /settings` with partial updates and per-key timestamps. On login,
  merge with local browser settings: the newer per-key timestamp wins.
  Logged-out users keep settings in `localStorage`. Apply the theme before
  first paint from a cached value to avoid a flash.
- Settings sync across devices and sessions; a "Reset to defaults" button.

#### Ranked mode and automatic rating updates

- A Ranked toggle in Quick Play and challenges. Ranked games are human vs
  human only, require a full account (no guests), and support bullet, blitz
  and rapid (daily optional). Bot and engine games are never ranked and keep
  separate stats.
- Ratings use Glicko-2 per time control (selectable by config: classic Elo with
  provisional K-factors), with placement games for new players. Initial rating
  and parameters come from config.
- Automatic update: when a ranked game ends for any reason (checkmate,
  resignation, timeout, abandonment, AFK, draw, stalemate, repetition,
  insufficient material), the server computes both players' new ratings, saves
  them and writes `rating_history` (game id, user id, time control, old
  rating, new rating, delta, reason). The update happens exactly once,
  atomically and idempotently, in the same transaction that sets the game
  result. The server then sends the result and rating changes to both players
  (clients show an animated `+12 / -9` and the new rating, also on the
  game-over dialog and profile).
- Before a ranked game starts, show the expected rating change for a win, draw
  and loss.
- Rating applies symmetrically to the winner and loser, except for the AFK
  penalty. Aborted games never change ratings.
- Anti-farming rules: limits on rated games against the same opponent in a
  time window, and smaller rating changes when the same pair plays repeatedly.
- Ranked restrictions: no takeback, hints, analysis, eval bar or engine
  selector during the game; game review unlocks after the game ends.
- Ranks and seasons: rank tiers derived from rating (Bronze to Master,
  thresholds in config) shown as badges, a profile rating graph, leaderboards
  per time control (global and friends) with pagination, and seasons with a
  soft rating reset and an archive of past seasons.
- Fair-play flagging for manual review only (never automatic bans): repeated
  near-engine accuracy with uniform move timing, and rating-farming patterns.
  Flags appear in the admin panel.

#### AFK, abandonment and no-shows

- **No-show before the game starts**: if a player makes no first move within a
  configurable time (e.g. 30 seconds for white, then 30 seconds for black),
  the game is ABORTED with no rating change and no loss for either side, but
  the no-show is counted in `afk_records`.
- **AFK during the game**: the player does not move until their clock runs out;
  they lose on time and the normal win/loss rating update applies.
- **Abandonment**: the player disconnects and does not return within the grace
  period computed from timestamps; they lose by abandonment and the normal
  rating update applies. The opponent can claim the win at once after the
  grace period, and the server also finalizes lazily.
- **Repeat offenders**: track AFK and abandonment counts in a rolling window in
  `afk_records`. Escalate from config: warning, temporary matchmaking cooldown
  (e.g. 5, 15, 60 minutes), extra rating penalty on top of the normal loss (a
  small configurable number of points, capped), then a flag for admin review.
  Counters decay over time. Players see status and cooldown clearly in the UI.
- The opponent of an AFK player always receives full normal win rating credit.
  Draw offers and resignations clear the AFK state.
- When both players disappear, the game is finalized lazily on the next read
  or by cleanup, with the loss assigned to the player whose clock ran out first
  (or a draw if both are out of time).
- UI: "Opponent seems away" banner with countdown and a "Claim win" button
  once the claim is possible.
- Admins can reverse a result caused by a verified server or network outage
  (audited), which also restores the ratings.

#### Automatic matchmaking

- An "Auto match" button (and Quick Play) finds an opponent automatically: the
  player picks a time control (or "any") and ranked or casual, then enters a
  queue. The default comes from settings.
- Queue stored in `matchmaking_queue`: user, time control, ranked flag, rating
  at entry, color history, heartbeat timestamp. The client polls the
  matchmaking status endpoint every 1 to 2 seconds (or receives realtime
  pushes) and sends a heartbeat; entries without a heartbeat for about 10 to
  15 seconds are dropped.
- Pairing runs inside a transaction on every join and poll, using row locking
  (`SELECT ... FOR UPDATE SKIP LOCKED` on PostgreSQL; a safe equivalent on
  SQLite) so two instances can never pair the same player twice. Pairing
  rules: same time control and same ranked flag; rating window that starts
  narrow and widens over time (from config) up to a cap or "any"; avoid
  repeated opponents; balance colors using color history; never pair a player
  in cooldown, banned, or already in an active game of that type; never pair a
  user with themselves or a second session of the same account.
- When a match is found, both clients receive the game id and enter the game
  automatically ("Match found" screen with opponent name, rating and color
  assignment). The first-move timer protects against no-shows.
- Queue UI: elapsed time, estimated wait, number of players searching, Cancel
  button, and if the wait is long in casual mode an offer to play a bot while
  waiting (never in ranked). Searching again after cancelling must be instant
  and safe.
- Rate limits on queue joins, one queue entry per user, cleanup of stale
  entries.

#### Admin accounts and panel

- Roles: `user`, `moderator`, `admin`. Role checks are enforced on the server
  for every admin route (non-admins get 403); the UI only hides what the
  server already blocks.
- Secure bootstrap: no default credentials and no admin password in
  environment variables or in the repo. CLI `python -m chess_project.admin
  create-admin` prompts for username, email and a strong password, hashes it,
  and works against any `DATABASE_URL`. Optional TOTP two-factor
  authentication for admins (recommended and documented).
- Admin panel at `/admin` (separate UI, same design): user search and list,
  limited profile data (never password hashes; email visible to admins only),
  suspend, ban, mute, change roles (admin only), adjust or reset a rating with
  a mandatory reason, delete an account, view and cancel live games, reverse a
  game result, view AFK/abandonment records and clear them, review reports and
  fair-play flags, view the matchmaking queue, post announcements, system
  statistics, and feature flags (disable ranked, disable matchmaking, disable
  registrations, maintenance mode).
- Audit log: every admin or moderator action is recorded (who, what, target,
  reason, timestamp) in an append-only table, with a viewer. Dangerous actions
  (delete account, change roles, reset rating, reverse a result) require
  re-entering the admin password. Rate limit and lock out repeated failed
  admin logins. Moderators cannot act on admins.

#### Security, config and docs

- All secrets through environment variables (`.env.example`, nothing
  committed): `DATABASE_URL`, session secret, transport keys, allowed origins.
- Hints and analysis are blocked in games against humans, and the server never
  trusts engine results from the browser for ratings or leaderboards.
- README section "Deploy on Vercel": create the project, set environment
  variables, provision hosted PostgreSQL, add optional pub/sub keys, run
  migrations, create the first admin with the CLI, deploy and test. Include a
  "Limits and costs" table and a reminder to verify current plan limits and
  terms of use. Document every rating, AFK and matchmaking parameter in one
  config reference.

#### Implementation order and tests

1. Storage layer and versioned migrations.
2. Auth, sessions and per-user settings.
3. Stateless game API, clocks and `finalize_if_expired`.
4. Realtime transport behind the interface.
5. Rating engine and automatic updates.
6. AFK, abandonment and no-show rules.
7. Automatic matchmaking.
8. Admin accounts and panel.
9. Vercel config and docs.
10. Polish.

Tests cover sessions (login, remember me, expiry, revoke, logout all),
settings (validation, merge, sync), ranked (rating updated exactly once for
win/loss/draw/timeout/abandonment/AFK, idempotency, symmetric deltas,
anti-farming, aborted games unchanged, AFK penalty escalation, lazy
finalization without cron), matchmaking (no double pairing, window widening,
color balance, cooldown, heartbeat expiry, cancel, ranked vs casual
separation), admin (403 for non-admins, audit log written, re-auth for
dangerous actions, result reversal restores ratings), the stateless game flow
with two simulated clients, clock-derived timeouts, reconnect recovery, and
storage tests on SQLite and PostgreSQL when available.

#### Known risks / gaps

- Stockfish WASM/Web Worker assets are not present in the repository. The
  browser engine layer is structured to load them from
  `chess_project/web/static/assets/engine/`; the actual binary bundle must be
  added before shipping browser-engine play on Vercel.
- PostgreSQL is not available in this environment; PostgreSQL code paths are
  written against the standard driver API and tested on SQLite.
- Vercel native WebSocket duration limits must be confirmed against current
  documentation and the account plan; polling/SSE fallback is always
  available.
