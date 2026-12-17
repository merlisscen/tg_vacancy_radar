# AGENTS.md

## Project

Windows-first desktop app (Tkinter + Telethon/MTProto) that downloads Telegram channels/chats into a local JSON cache, filters/ranks vacancies, and exports selections for LLM analysis. Entrypoint: `main.py`. No package config or build step.

## Commands

```powershell
python -m pip install -r requirements-dev.txt   # telethon + ruff; runtime-only is requirements.txt
python main.py                                   # GUI; needs .env and an authorized session
python -m unittest discover -s tests -v          # full suite (10 fast, offline tests)
python -m unittest tests.test_radar.TestTgVacancyRadar.test_parse_channel_entry_formats -v
python -m ruff check .                           # no ruff config; defaults apply
```

- CI (`.github/workflows/tests.yml`) runs ruff and unittest on `windows-latest` / Python 3.12, installing `requirements-dev.txt`. Keep syntax compatible with 3.12.
- Tests never hit Telegram or need a session/network. There is no pytest setup; use stdlib unittest.

## Architecture

- `app/config.py`: constants, built-in filter profiles, all `data/` paths, and a hand-rolled `.env` parser (no python-dotenv). Environment variables override `.env`; missing/invalid credentials silently fall back to hardcoded demo defaults.
- `app/parser_utils.py`: pure URL/username parsing, hidden-link extraction, text fingerprint, post UID.
- `app/filtering.py`: pure filtering/antispam/dedup/scoring and the main tested seam. Returns copies with `_key`, `_score`, `matched` added. Scoring is tuned for Junior/remote/Python/AI.
- `app/tg_service.py`: async Telethon fetch/discovery, FloodWait handling, sequential sources. Connects only to an existing authorized `data/*.session`; there is no interactive login flow.
- `app/gui.py`: all Tkinter UI, app state, JSON persistence, exports. Telethon jobs run in a daemon thread with a fresh event loop; results go through `ui_queue` and are applied by `_poll_queue` every 120 ms.

## Gotchas

- Only the Tk main thread may touch widgets. Background code must enqueue `(kind, payload)` on `ui_queue`.
- `data/` is gitignored user state: source lists, settings, cache, AI prompt, `.session`. Never commit, rewrite, or delete it; `data/_patch_backup_*` is a local backup. Preserve compatibility with existing user files.
- `.env` (present locally) and `*.session` contain secrets; never print or commit them.
- Posts are keyed by `post_uid` = message URL, falling back to text fingerprint. `fingerprint_text` deliberately cuts everything after the `[Вшитые ссылки]:` marker, so keep that exact marker when changing hidden-link extraction or dedup breaks.
- Dates are stored as naive UTC strings `YYYY-MM-DD HH:MM`; sorting uses lexicographic order.
- Экспорт `.txt`/`.csv` пишется без диалога в `exports/` (gitignored), имя `tg_vacancies_YYYY-MM-DD_HH-MM-SS`, при совпадении — суффикс `_2`, `_3`.
- Treeview row `iid` is the index into `filtered_posts`; handlers convert the selection to `int(iid)`, so displayed rows and `filtered_posts` must stay in sync.
- `data/radar_settings.json` autosaves from many UI actions, including `apply_filters`; update load and save together when changing persisted fields. The full HH query list (built-in and custom, editable/deletable) is stored as `hh_queries`; legacy `hh_custom_queries` is still read for migration.
- User-facing text, logs, prompts, and README are Russian; preserve Russian strings and style.
