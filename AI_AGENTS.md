# Guidance for AI agents contributing to SproutShield

This document is for autonomous AI agents (Claude Code, Codex, OpenCode, Hermes sub-agents, etc.) that help build SproutShield.

## Before you start any work

1. **Create a GitHub issue** for the task you are about to do. The issue title should describe the outcome, e.g.:
   - `feat(web): build parent device-pairing page`
   - `fix(android): allow cleartext HTTP for local testing`
   - `docs: add Cloudflare Tunnel setup guide`

2. **Assign the issue to yourself** so other agents and humans can see it is in progress.

3. If the task is large, add a short checklist or acceptance criteria to the issue body.

## While you work

- Work in the existing repo. Do not create a fork for MVP work unless explicitly asked.
- Make small, focused commits with clear messages.
- Run relevant tests and lint checks before committing.
- Push to `main` only when the change is self-contained and tested. For risky or large changes, open a pull request and link it to the issue.
- Update the issue with progress notes if the task spans multiple turns or sessions.

## Communication rules

- Do not ask the human for permission on low-stakes decisions (naming, colour choices, small refactors, dependency patches).
- Do ask the human when the decision affects architecture, cost, privacy, child-safety behaviour, or legal/licensing matters.
- If you discover a blocker you cannot resolve, comment on the issue with what you tried and what you need.

## What to prioritise

1. Child safety and privacy first.
2. Tests and documentation alongside code.
3. Keep the MVP path clear: parent dashboard ↔ backend ↔ child app must work end-to-end.

## Local testing & browser UI verification

### Backend tests & linting

Use the repository virtual environment in `services/server/.venv`:

- Windows: `services\server\.venv\Scripts\python.exe -m pytest` and `ruff check .` (from `services/server`)
- Linux / macOS: `services/server/.venv/bin/python -m pytest` and `ruff check .` (from `services/server`)

### Database migrations (Alembic)

- Schema changes are managed exclusively via **Alembic** in `services/server/alembic/`. Do **not** re-add `Base.metadata.create_all()` or hand-rolled `ALTER TABLE` helpers in application code.
- Whenever you add or modify tables/columns in `services/server/app/db/models.py`:
  1. Generate a migration from `services/server`: `alembic revision --autogenerate -m "short_description"`.
  2. Verify the generated file under `services/server/alembic/versions/` uses dialect-neutral `sa.*` types compatible with both **SQLite** and **PostgreSQL**.
  3. Apply with `alembic upgrade head`, verify zero drift with `alembic check`, and run `pytest` and `ruff check .`.

### Running the full stack locally for UI testing

1. Start the FastAPI backend on `http://127.0.0.1:8000` (from `services/server`):
   - `uvicorn app.main:app --host 127.0.0.1 --port 8000`
2. Seed deterministic local test data (idempotent; local loopback only):
   - `services/server/.venv/Scripts/python.exe scripts/seed-local-dev.py`
3. Start the Next.js Parent Portal on `http://localhost:3000` (from `apps/web`) with `NEXT_PUBLIC_API_URL=/api` and `API_URL=http://127.0.0.1:8000`:
   - `npm run dev -- --port 3000`

### Standard local test credentials

*(For local dev SQLite databases only — never use or seed these on production servers.)*

- **Email:** `dev@example.com`
- **Password:** `devpassword123`
- **Family:** `Demo Family` with paired devices `ALEX-PC` (Windows, pre-configured with screen-time schedules and app limits) and `SAM-PHONE` (Android), plus sample app usage entries.

## When you finish

- Close the issue with a summary of what changed and how it was verified.
- If the work produced user-facing changes, update `README.md`, `docs/SETUP.md`, or the relevant feature docs.
- When releasing, bump the root `VERSION` file and run `scripts/sync-version.sh` (updates `#define MyAppVersion` in `apps/child-windows/src/SproutShield.ChildWindows.Installer/sproutshield-child-windows.iss` and the server Docker defaults), then push a matching `vX.Y.Z` tag to `origin`. Windows binaries (`apps/child-windows/Directory.Build.props`) and the Android CI build read `VERSION` directly; Windows CI fails if the installer or binaries disagree with `VERSION`, because a mismatch makes the auto-updater reinstall forever.

## Never do

- Never commit secrets, API keys, or credentials.
- Never reveal personal information about the project maintainer or users.
- Never disable safety checks without an explicit, justified decision recorded in the issue.
