# Threads Scraper

A local CLI that drives a real installed browser (Brave by default, Chrome as fallback) on this laptop to collect public threads.com data (primarily topic tag search pages such as `search?q=foodthreads&serp_type=tags`; profiles and posts with replies optional) slowly and safely, storing it in SQLite. Full design and phases: [PLAN.md](PLAN.md) (Indonesian).

## Stack

- **Language / Runtime**: Python 3.12 (managed by uv; the system Python 3.9 is too old)
- **Framework**: Playwright for Python driving the browser named by `browser:` in `config/settings.yaml`: `brave` (default, via `executable_path`, not officially supported by Playwright) or `chrome` (`channel="chrome"`); persistent profile separate from the personal one, headed
- **Key dependencies**: Playwright, PyYAML, stdlib `sqlite3` and `logging`; launchd for scheduling
- **Package manager**: uv (`pyproject.toml`)

## Build approach

Phased build, one phase at a time, following [PLAN.md](PLAN.md) section 6 (Fase 1 to 9): environment setup, manual exploration, one time login, single profile MVP, parser and SQLite, safety layer, multi target config, launchd scheduling, maintenance. A phase is done only when its "Selesai bila" criterion is met and lint, typecheck, and tests pass.

## Commands

```bash
uv sync                              # Install
uv run python -m scraper check       # Open one page in the configured browser (no login), print its title
uv run python -m scraper login       # One time manual login (you type, never the script), then Enter
uv run python -m scraper check --session   # Reopen browser_profile/ and report logged in or not
uv run python -m scraper run --tag foodthreads [--limit 20] [--sort recent|top]   # Scrape one tag (refused during cooldown, outside 08-22, or over daily quota)
uv run python -m scraper run --tag foodthreads --full     # Ignore incremental stop
uv run python -m scraper import-raw [data/raw/<run>...]   # Re-parse saved raw pages into data/threads.db (no browser)
uv run python -m scraper export [--format csv|json] [--tag X]   # Database -> data/exports/ (no browser)
uv run python -m scraper run --tag foodthreads --export json|none   # Override settings `auto_export` (CSV per tag after an ok run)
uv run python -m scraper run [--limit 10]   # All active targets in config/targets.yaml: shuffled, max 5, one browser session, one quota slot
uv run python -m scraper run --tag foodthreads --since 2026-11-01   # Stop once a full page is older than the date
uv run python -m scraper export --format csv                 # Export to data/exports/
uv run python -m scraper status [--runs 5]   # No browser: can `run` start now (same gate), last runs, posts per target, warnings (docs/specs/0006)
uv run pytest                        # Test
uv run pytest --cov=scraper          # Test with coverage
uv run ruff check . && uv run ruff format .   # Lint + format
uv run pyright                       # Typecheck (basic mode)
```

## Specs

Stored in `docs/specs/`. Format: `docs/specs/NNNN-title.md`.

## Rules

- Functional core, imperative shell: `parser`, `guard` decisions, `status` report text, and quota math are pure functions; browser, SQLite, files, sleeps, and notifications live at the edges (`browser.py`, `login.py`, `human.py`, `collector.py`, `storage.py`, `notify.py`, `runner.py`, `main.py`). `guard.py` only returns a verdict; `runner.py`/`main.py` act on it (screenshot, cooldown state via `storage.py`, alert via `notify.py`).
- Data is immutable: `@dataclass(frozen=True)` for `Post`, targets, and settings; tuples over lists in returned data; module level names are constants only, no shared mutable state.
- Prefer plain functions and composition over classes; use a class only where a library needs one.
- Type hints on every function and dataclass; pyright in basic mode must pass. Use `X | None` explicitly, never an implicit `None`.
- Error handling: expected outcomes are returned as values (e.g. a guard verdict, parsed posts plus skipped count). Real failures raise project exceptions defined in `scraper/errors.py` (e.g. `GuardTripped`, `ParseError`, `ConfigError`); never bare `except`, never swallow an error silently.
- A guard stop (login wall, checkpoint, CAPTCHA, HTTP 401/403/429, `max_consecutive_errors` responses in a row unreadable or empty, no search data at all) halts the run: log it, save a screenshot, notify, set the 24 to 48 hour cooldown in the `runs` table. Never retry or work around it.
- `run` must pass `guard.gate_reason` first (cooldown, then active hours, then daily quota; docs/specs/0003). Every started run is recorded in `runs` before the browser opens. Never add a flag that skips the gate. Active hours and the daily quota can be switched off only in `settings.yaml` (`false`, the user's choice for manual runs since 2026-12-02); cooldown and guard stops can never be switched off.
- Targets come from `config/targets.yaml` via `targets.py` (pure, docs/specs/0004). Only `type: tag` exists; `profile`/`post` stay rejected until a human explores their GraphQL responses (like Fase 2). One `run` is one quota slot however many targets it holds; reuse one browser session across targets, never one per target.
- Never add evasion tricks: no proxy rotation, fingerprint spoofing, headless stealth, or CAPTCHA bypass. Stay slow, random, and within the `settings.yaml` limits.
- Login state is judged only by the presence of the `sessionid` cookie on threads.com; print or log cookie names only, never cookie values.
- Never store or type passwords. `browser_profile/` (login cookies), `data/`, and `logs/` stay in `.gitignore` and are never shared.
- Database rules (docs/specs/0002): `post_id` is the only identity; upsert updates counts and `last_scraped_at`, never `first_scraped_at`/`source_target`. Schema changes bump `PRAGMA user_version` and need a migration (append to `storage.MIGRATIONS`) plus a spec update. Keep raw pages so `import-raw` can rebuild the database.
- Read data from captured GraphQL JSON responses, not HTML selectors. Match responses by friendly name (`parser.SEARCH_QUERY_NAMES`) and filter tag results by `variables.recent` (Threads loads Top before Recent; see docs/specs/0001).
- Never save request form fields other than `variables` (minus `__relay_internal__*` flags): the rest (`fb_dtsg`, `lsd`, `jazoest`, ...) are session tokens.
- Keep live test runs few and small (`--limit`), a handful per day at most; the scraper account is the user's real secondary account.
- Never hardcode the browser: always go through `settings.browser` and `browser.launch_options`. If Brave breaks after an update, the fix is switching to `chrome` in settings, not browser specific hacks.
- Tests use pytest with saved JSON in `tests/fixtures/`; no test ever touches live threads.com.
- Coverage target is 100% for the pure modules only (`parser.py`, `guard.py`, `targets.py`, `settings.py`, `status.py`, quota math). Do not chase 100% on browser edge modules (`browser.py`, `login.py`, `human.py`, `collector.py`) by mocking Playwright deeply; keep them thin instead.
- Never open live threads.com with the `playwright-cli` skill or any tool other than the scraper itself: it bypasses the quotas, random delays, and guard stop. Use `playwright-cli` only on local files or other sites. Exploring threads.com (PLAN.md Fase 2) is done by the human in their own Brave.
- Create `.gitignore` (`browser_profile/`, `data/`, `logs/`, `.venv/`) before anything creates `browser_profile/`.
- Folder layout follows PLAN.md section 3: one flat `scraper/` package, one module per responsibility, specs in `docs/specs/`. Update PLAN.md section 3 when the layout changes.

## Tooling

- Lint + format: Ruff, configured in `pyproject.toml`
- Typecheck: pyright, basic mode
- Tests: pytest (unit, fixture based)
- Pre-commit hooks: none (run checks by hand)
- CI: none yet (local tool, no remote)

## Git

- Git repo with a GitHub remote (`origin`); `main` plus feature branches (e.g. `feat/keyword-search`). No CI. Commit or push only when the user asks; never commit `browser_profile/`, `data/`, or `logs/`.

## Agent skills

- [uv](.agents/skills/uv/): `astral-sh/agent-plugins`, uv project, dependency, and Python version management
- [ruff](.agents/skills/ruff/): `astral-sh/agent-plugins`, Ruff lint and format rules and config
- [playwright-cli](.agents/skills/playwright-cli/): `microsoft/playwright-cli`, driving and inspecting Playwright browsers. Node based, separate from the Python Playwright the scraper uses; never point it at live threads.com (see Rules)
- [pytest-coverage](.agents/skills/pytest-coverage/): `github/awesome-copilot`, pytest and coverage habits. Its "100% of all lines" goal applies here to pure modules only (see Rules)

## Context files

<!-- Nested AGENTS.md files are listed here as they are created -->

- [HANDOFF.md](HANDOFF.md): current project status, what is done and what is next (read first in a new session; keep it updated after each phase)

_Drafted by /audit from the repo, worth a quick human pass. Edit freely: once a line stops matching this draft, later runs treat it as curated and will flag rather than overwrite it._
