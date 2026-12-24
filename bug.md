# Desktop Remaining Bugs and Gaps

Scope: desktop app only. Do not modify `chess_web/` or continue the web plan.
Do not delete existing engine code. Keep `find_stockfish_binary()` existence
semantics because `test_binary_lookup_order_config_env_path` depends on it.

## Current test status

- Core tests: 54 passed, 1 skipped
- Desktop tests: 57 passed

## 1. Engine fallback hardening

File: `chess_project/engine/base.py`

- `_resolve_stockfish()` calls `find_stockfish_binary()` (existence only)
  instead of `find_usable_stockfish_binary()`, so an invalid or non-Stockfish
  executable can be selected.
- Explicit `binary` arguments in `select_engine()` and `create_engine()` are
  not validated. A stale or invalid path is used directly instead of falling
  back safely.
- `"auto"` is normalized to Original by `normalize_engine_name("auto")` in the
  selection/factory helpers. Treat `"auto"` as Stockfish in
  `select_engine()` and `create_engine()`.
- Keep `available_engines()` discovery consistent with usable-binary checks.

## 2. `"auto"` preference is lost

Files: `chess_project/desktop/app/context.py`,
`chess_project/services/accounts.py`

- `AppContext.login()` normalizes `user["analysis_engine"]`, converting
  `"auto"` to Original.
- `AccountService.update_profile()` does the same through its
  `analysis_engine` normalizer.
- Both must preserve `"auto"` so the default engine can still follow Stockfish
  availability.

## 3. Fallback message not surfaced for new games

Files: `chess_project/services/game_service.py`,
`chess_project/desktop/pages/play_page.py`

- `GameService.create_game()` discards `_fallback_message`.
- `GameSession` has no `fallback_message` field and `to_dict()` does not expose
  one.
- `PlayPage._begin_new_game()` does not notify the fallback once.
- `GameService.set_engine()` raises a hardcoded non-i18n error.
- `GameSession.engine_version` exists but is never populated.
- `PlayPage._persist_new_game_choices()` only persists Original when Stockfish
  is available; persist the selected engine consistently.

## 4. Stockfish controls and settings polish

Files: `chess_project/desktop/widgets/stockfish_controls.py`,
`chess_project/desktop/pages/settings_page.py`,
`chess_project/desktop/widgets/dialogs.py`

- `StockfishVersionWidget.current_name()` returns combo text even when
  `current_path()` is empty; it must return `""` when no binary is selected.
- `SettingsPage` has a redundant `animation_check`. `animation_combo` should be
  the single source of truth and `settings.animation = mode != "off"`.
- Settings page still contains hardcoded labels, section titles, storage notes,
  preview captions, and status text.
- `_refresh_engine_status()` uses `label_vi` and hardcoded source text; use
  `context.engine_label(...)` and i18n.
- `_add_stockfish_binary()` does not persist the added binary path/version or
  save preferences and refresh bounds consistently.
- `_reset_defaults()` must handle engine, strength, version, bot speed/seed,
  animation mode, and particles cleanly.
- `NewGameDialog` must use the empty-safe `current_name()` for
  `stockfish_version`, confirm Elo bounds come from the selected binary
  metadata, and migrate changed strings to i18n.

## 5. Stockfish example config

File: `stockfish.json.example`

- Still uses the old `{"stockfish_path": "..."}` dict format.
- Update to the list format: a JSON array of `{name, path}` objects.

## 6. Bot, puzzle, analysis, and main-window fallback/i18n

Files: `chess_project/services/bots.py`,
`chess_project/services/puzzles.py`,
`chess_project/desktop/pages/puzzles_page.py`,
`chess_project/services/analysis_service.py`,
`chess_project/desktop/pages/analysis_page.py`,
`chess_project/desktop/app/main_window.py`,
`chess_project/services/bot_timing.py`

- `BotPlayer` does not accept or propagate `config_path`; `_stockfish_move()`
  calls `select_engine` and `create_engine` without a config path.
- `PuzzleService.verify_puzzle()` returns `engine_message`, but
  `PuzzlesPage._on_verify_result()` does not surface it. Reseed fallback is also
  not tracked.
- `AnalysisService.review_game()` and `analyze_position()` hardcode engine
  labels. `review_saved_game()` does not accept `config_path`.
- `MainWindow._refresh_engine_badges()` hardcodes the unavailable suffix, and
  `_on_settings_changed()` uses a hardcoded notification.
- `services/bot_timing.py` "deep think" branch triggers randomly in any
  non-opening position. Tighten it to critical/complex positions.

## 7. i18n, README, and missing tests

- Add all new i18n keys to both `en` and `vi` in `chess_project/i18n.py`.
  Preserve `_language = "vi"` and existing `vi` translations.
- Update `README.md` in English for: Stockfish default and fallback,
  install/`STOCKFISH_PATH`, discovery order, list-format `stockfish.json`,
  strength/version controls, bot timing/speed/seed, animations/particles,
  settings persistence, and test commands.
- Add or update tests for:
  - Settings roundtrip/persistence: animation mode/particles, bot speed/seed,
    Stockfish binary/version, and strength fields.
  - Stockfish widget Elo/skill clamping, mode exclusivity, and estimated Elo.
  - Empty-version guard and valid list output from `add_stockfish_binary()`.
  - Invalid or unavailable Stockfish binary fallback with a clear message.
  - `GameService.create_game()` fallback message and `PlayPage` surfacing it
    once.
  - `AppContext.login()` and `AccountService.update_profile()` preserving
    `"auto"`.
  - Stockfish crash recovery reapplying strength.

## Validation commands

```bash
.venv/bin/python -m pytest chess_project/tests -q
QT_QPA_PLATFORM=offscreen NEON_CHESS_NO_STOCKFISH_DISCOVERY=1 .venv/bin/python -m pytest chess_project/desktop/tests -q
```
