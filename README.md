# Neon Chess

Neon Chess là ứng dụng cờ vua gốc gồm engine Python bitboard, giao diện terminal
và phiên bản web. Toàn bộ nội dung, tên bot, bài học và câu đố đều được tạo riêng;
không sử dụng logo, hình ảnh hay dữ liệu của chess.com.

## Yêu cầu

- Python 3.11 trở lên (khuyến nghị 3.12+).
- Terminal: `textual`, `argon2-cffi`.
- Web: `fastapi`, `uvicorn[standard]`, `httpx`, `websockets` (và các gói trên).
- Kiểm thử: `pytest`, `python-chess` (chỉ dùng trong kiểm thử).
- Stockfish là tùy chọn. Ứng dụng vẫn chạy đầy đủ với **Mô hình gốc** nếu không có Stockfish.

```bash
python3 -m pip install -r requirements.txt
python3 -m pip install -r requirements-web.txt
python3 -m pip install -r requirements-dev.txt
```

## Chạy kiểm thử Giai đoạn 1

```bash
python3 -m pytest chess_project/tests -q
```

Bộ kiểm thử gồm Perft (độ sâu 5 mất khoảng 25 giây), luật cờ, Chess960, FEN/SAN/UCI/PGN,
tìm kiếm, phân tích, dịch vụ, LAN, terminal và adapter Stockfish bằng mock UCI.

## Chạy bản terminal

```bash
python3 -m chess_project.ui.app
```

Trong ứng dụng:

- Nhập lệnh ở thanh dưới cùng; gõ `help` để xem danh sách.
- `new bot 3 white stockfish rapid` hoặc `new bot 2 black original blitz`.
- `new practice 2`, `new friend`, `new lan-host`, `new lan-join <ip> <port>`.
- `engine stockfish|original` để xem/đổi engine (chỉ luyện tập và phân tích).
- `hint`, `undo`, `draw`, `accept`, `resign`, `analysis`, `puzzles`, `lessons`, `settings`.
- Chuột trái: chọn quân rồi chọn ô đích. Phím `H` gợi ý, `X` lật bàn, `Z` tập trung,
  `←/→` xem lại nước, `E/B` gắn cảm xúc. Phím tắt không kích hoạt khi đang nhập lệnh.

## Chạy bản web

```bash
cd chess_web
python3 run.py
```

Mở `http://localhost:8000`. Có thể đổi cổng bằng biến môi trường `PORT`:

```bash
PORT=8080 python3 run.py
```

Hoặc chạy trực tiếp bằng Uvicorn:

```bash
cd chess_web
python3 -m uvicorn backend.app:app --host 0.0.0.0 --port 8000
```

Chạy kiểm thử web:

```bash
python3 -m pytest chess_web/tests -q
```

## Cấu hình Stockfish

Adapter tìm Stockfish theo thứ tự:

1. Tệp cấu hình JSON (mặc định `chess_project/stockfish.json` hoặc
   `chess_web/stockfish.json`, hoặc truyền `config_path`).
2. Biến môi trường `STOCKFISH_PATH`.
3. `shutil.which("stockfish")` trên `PATH`.

Ví dụ tệp cấu hình (xem `stockfish.json.example`):

```json
{"stockfish_path": "/usr/local/bin/stockfish"}
```

Nếu không tìm thấy, giao diện hiển thị thông báo tiếng Việt rõ ràng, vô hiệu hóa
tùy chọn Stockfish và tự động dùng **Mô hình gốc**. Không bao giờ crash.

Stockfish được chạy ở tiến trình con qua UCI, có timeout, `stop`, khởi động lại
khi lỗi và một tiến trình riêng cho mỗi tác vụ phân tích. Trong bản web, backend
chạy engine trong tiến trình con riêng với giới hạn thời gian mỗi yêu cầu; trình
duyệt không bao giờ tự gọi Stockfish.

### Giấy phép Stockfish

Stockfish là phần mềm mã nguồn mở theo giấy phép **GPLv3**. Nếu bạn phân phối
ứng dụng kèm binary Stockfish (hoặc sản phẩm phái sinh), bạn phải tuân thủ GPLv3:
cung cấp mã nguồn tương ứng (kể cả phần mã nguồn của ứng dụng nếu bị coi là tác
phẩm phái sinh theo cách liên kết), giữ thông báo bản quyền/giấy phép và cung cấp
cách lấy mã nguồn. Nếu không muốn ràng buộc này, hãy để người dùng tự cài Stockfish
và ứng dụng chỉ gọi qua giao diện UCI, đồng thời ghi rõ yêu cầu này trong tài liệu.

## Kiến trúc hai engine

- `engine/base.py`: giao diện chung `EngineBase` (`start`, `set_position`,
  `set_strength`, `best_move`, `analyse`, `stop`, `close`) và factory `create_engine`.
- `engine/native_engine.py`: **Mô hình gốc** — engine bitboard Python.
- `engine/stockfish/adapter.py`: **Stockfish** — UCI qua `subprocess`, hỗ trợ
  MultiPV, depth/movetime, `UCI_LimitStrength`, `UCI_Elo`, `Skill Level` với
  khoảng hợp lệ đọc từ chính Stockfish.
- Mọi dịch vụ và giao diện chỉ dùng `EngineBase`/factory, không phụ thuộc engine cụ thể.
- Mỗi ván lưu engine đã dùng; Elo và thống kê được tách riêng cho từng engine.
- Có thể đổi engine giữa ván trong luyện tập/phân tích; bị khóa ở ván xếp hạng.

## Cấu trúc thư mục

```text
chess_project/          # Giai đoạn 1: engine + terminal
├── engine/             # Bàn cờ, tìm kiếm, đánh giá, Stockfish UCI
├── services/           # Tài khoản, ván đấu, câu đố, học tập, cộng đồng, LAN
├── data/               # Bài học, thuật ngữ, câu đố gốc
├── ui/                 # Ứng dụng terminal Textual
└── tests/              # Kiểm thử Giai đoạn 1

chess_web/              # Giai đoạn 2: FastAPI + WebSocket + frontend thuần
├── backend/            # API, WebSocket, bản sao engine/services/data
├── frontend/           # HTML, CSS, JavaScript phong cách terminal neon
├── tests/              # Kiểm thử web
└── run.py              # Khởi chạy máy chủ tại http://localhost:8000
```

## Triển khai lên máy chủ

1. Cài Python 3.11+, tạo virtualenv và cài các tệp yêu cầu.
2. (Tùy chọn) Cài Stockfish và đặt `STOCKFISH_PATH`, hoặc tạo `chess_web/stockfish.json`.
3. Chạy bằng Uvicorn sau reverse proxy (Nginx/Caddy) có HTTPS:

```bash
cd chess_web
python3 -m uvicorn backend.app:app --host 127.0.0.1 --port 8000 --workers 1
```

Lưu ý: cơ sở dữ liệu SQLite mặc định nằm ở `chess_web/backend/data/neon_chess.db`.
Hãy sao lưu tệp này và cấu hình quyền ghi thư mục cho tiến trình máy chủ. Nếu chạy
nhiều worker, cần chuyển sang cơ sở dữ liệu dùng chung hoặc chỉ dùng một worker.
Không công khai trực tiếp cổng Uvicorn ra Internet; hãy đặt sau reverse proxy có
giới hạn kích thước yêu cầu, HTTPS và tường lửa.

## Bảo mật và hiệu năng

- Mật khẩu băm bằng Argon2; phiên đăng nhập dùng token ngẫu nhiên, hết hạn sau 14 ngày.
- SQLite với truy vấn tham số hóa; frontend dùng `textContent`/escape để chống XSS.
- Giới hạn tần suất đăng nhập, đăng ký và các thao tác engine bằng `RateLimiter`.
- Máy chủ xác thực mọi nước đi và quản lý đồng hồ; client không bao giờ là nguồn tin cậy.
- Engine chạy ngoài vòng lặp sự kiện, trong tiến trình con có giới hạn thời gian.


## Desktop app (English)

The desktop app is built with PyQt6 and shares its rules, services and engine
adapters with the web version.

### Stockfish and engine selection

- Stockfish is the default engine for new games, hints, game review, analysis,
  puzzles and bots. The Original model remains selectable and is never
  disabled.
- If no usable Stockfish binary is found, the app falls back to the Original
  model automatically and shows one clear message explaining how to install
  Stockfish or set `STOCKFISH_PATH`.
- Discovery order: `stockfish.json` (a JSON array of `{"name", "path"}` objects),
  `STOCKFISH_PATH`, `stockfish` on `PATH`, `/opt/homebrew/bin/stockfish`,
  `/usr/local/bin/stockfish`, then `stockfish*` files in `~/Chess/engines/`
  and `~/engines/`. Each candidate must pass a UCI handshake; results are
  cached by path, mtime and size.
- Strength has three mutually exclusive modes: Elo (`UCI_LimitStrength=true`
  and `UCI_Elo`, clamped to the engine's advertised range), Skill level (0-20
  with `UCI_LimitStrength=false`) and Full strength (optional depth/movetime,
  threads and hash). The estimated Elo is shown next to every level.
- "Add Stockfish binary..." validates a file with the UCI handshake and appends
  it to `stockfish.json`. The version dropdown shows the detected engine name.

### Bot timing and animations

- Bots compute their move in the background and hold it for a human-like delay
  (`services/bot_timing.py`): personality/time-control base, log-normal noise,
  forced-move and recapture shortcuts, opening/book reductions, complexity and
  evaluation-swing increases, occasional quick replies and rare deep thinks.
  Delays are capped by the remaining clock and never flag the bot.
- Bot speed can be Instant, Fast, Human (default) or Slow; an optional seed
  makes timing reproducible. Tests and debug mode can force zero delay.
- Board animations support sliding (distance-scaled easing), knight arcs,
  capture fades/particles, castling, en passant, promotion flashes, check glow,
  checkmate shake, last-move fade-in and drag snapping. Animation speed is
  Off/Fast/Normal/Slow with a particle-effects toggle; Off moves pieces
  instantly. Sounds stay synchronized with the animation.

### Settings and tests

- Settings persist engine, strength, Stockfish version, bot speed/seed,
  animation mode, particles, board theme, pieces, sound, coordinates,
  auto-promote, kids mode and language.
- Run tests with:

```bash
.venv/bin/python -m pytest chess_project/tests -q
QT_QPA_PLATFORM=offscreen NEON_CHESS_NO_STOCKFISH_DISCOVERY=1 \
  .venv/bin/python -m pytest chess_project/desktop/tests -q
```


## Deploy on Vercel

1. Import the repository into Vercel and let it detect the Python ASGI entry point at `api/index.py`.
2. Provision a hosted PostgreSQL database (for example Neon, Supabase, or another PostgreSQL provider) and set `DATABASE_URL` in the Vercel project environment variables.
3. Set `SESSION_SECRET` to a long random value, set `ALLOWED_ORIGINS` to the public production origin, and optionally set `CRON_SECRET`. Keep `ENGINE_MODE=browser` on Vercel.
4. Optional realtime: set `ABLY_API_KEY` and `REALTIME_TRANSPORT=auto` (or `ably`) to use Ably for cross-instance events. Without Ably, the stateless API falls back to polling.
5. Run database migrations from a machine that can reach PostgreSQL:

   ```bash
   DATABASE_URL=postgresql://... .venv/bin/python -m chess_project.online.migrate
   ```

6. Create the first administrator:

   ```bash
   DATABASE_URL=postgresql://... .venv/bin/python -m chess_project.admin create-admin
   ```

7. Local development still works with SQLite and `python run_web.py`; `run_web.py` serves `chess_project.web.server:app` without requiring Vercel or PostgreSQL.
8. Browser engine: place the Stockfish WASM bundle at `chess_project/web/static/assets/engine/stockfish.js` (plus its companion WASM/assets) when server-side Stockfish is unavailable.

The Vercel configuration serves `/static/*` and `/favicon.svg` directly, rewrites API and SPA paths to `api/index.py`, and schedules `/api/cron/cleanup` daily. Vercel Cron sends the `CRON_SECRET` value as `Authorization: Bearer <secret>` when `CRON_SECRET` is configured.

### Limits and costs

| Area | Deployment notes |
| --- | --- |
| Vercel Functions | Serverless duration, memory, concurrency, and cold-start limits depend on the current Vercel plan and Fluid Compute settings. Keep requests short; `vercel.json` requests `maxDuration` 30 seconds. |
| WebSockets | Persistent server WebSockets have plan/runtime limits on serverless platforms. Use Ably for reliable cross-instance realtime delivery and keep polling fallback enabled. |
| Vercel Cron | Cron availability, minimum interval, invocation limits, and timezone behavior depend on the Vercel plan. Hobby projects have stricter cron limits than paid plans; daily cleanup is configured to stay within common Hobby constraints. |
| PostgreSQL | Free tiers from hosted providers usually have storage, compute, connection, and inactivity limits. Paid tiers add capacity and uptime guarantees. |
| Ably | The free tier has monthly message and concurrent-connection quotas; paid tiers raise limits and add support/SLA options. |

Plan terms, quotas, and pricing change over time. Verify the current Vercel, PostgreSQL, and Ably terms before production launch.

### Online configuration reference

Runtime settings live in `chess_project/online/config.py` and can be inspected through `config_reference()` or `GET /api/online/config`.

| Group | Key parameters and environment overrides |
| --- | --- |
| Time controls | `TIME_CONTROLS` defines bullet (`bullet`, `bullet_2_1`), blitz (`blitz`, `blitz_5_0`), rapid (`rapid`, `rapid_10_5`, `rapid_15_10`), and `daily`; `RANKED_TIME_CONTROLS` lists ranked options and `RATING_POOLS` defines per-category rating pools. |
| Rating | `RATING_SYSTEM` (`glicko2` or `elo`), `RATING_INITIAL`, `RATING_INITIAL_RD`, `RATING_MIN_RD`, `RATING_MAX_RD`, `RATING_INITIAL_VOL`, `RATING_TAU`, `RATING_PLACEMENT_GAMES`, `RATING_ELO_K_PROVISIONAL`, `RATING_ELO_K_STANDARD`, `RATING_ANTI_FARM_WINDOW_HOURS`, `RATING_ANTI_FARM_SOFT_CAP`, `RATING_ANTI_FARM_HARD_CAP`, `RATING_ANTI_FARM_DECAY`, and `RATING_SEASON_RESET_FACTOR`. Ratings are bounded to 100-3500 with default initial rating 1200. |
| AFK | `AFK_FIRST_MOVE_SECONDS`, `AFK_GRACE_BULLET_SECONDS`, `AFK_GRACE_BLITZ_SECONDS`, `AFK_GRACE_RAPID_SECONDS`, `AFK_GRACE_DAILY_SECONDS`, `AFK_HEARTBEAT_STALE_SECONDS`, `AFK_WINDOW_HOURS`, `AFK_DECAY_HOURS`, and `AFK_MAX_RATING_PENALTY`. Escalation steps cover warning, 5/15/60 minute cooldowns, rating penalties up to 24, and admin review at score 5. |
| Matchmaking | `MM_HEARTBEAT_TIMEOUT_SECONDS`, `MM_POLL_INTERVAL_MS`, `MM_INITIAL_WINDOW`, `MM_WIDEN_PER_SECOND`, `MM_MAX_WINDOW`, `MM_ANY_AFTER_SECONDS`, `MM_REPEAT_LOOKBACK_MINUTES`, `MM_REPEAT_AVOID_SECONDS`, and `MM_CASUAL_BOT_OFFER_SECONDS`; default time control is `rapid`. |
| Feature flags | Seeded defaults: `ranked_enabled`, `matchmaking_enabled`, `registrations_enabled`, and `maintenance_mode` (all `True` except maintenance mode, which defaults to `False`). |
| Transport | `REALTIME_TRANSPORT` (`auto`, polling, or Ably), `ABLY_API_KEY`, `ABLY_TOKEN_TTL_SECONDS`, and `WS_MAX_DURATION_SECONDS`. |
