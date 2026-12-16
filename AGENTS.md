# Agent Instructions

## Source of truth
Approved requirements live in `docs/`: `PRODUCT_SPEC.md`, `ARCHITECTURE.md`, `SENDER_API.md`,
`UX_SPEC.md`, `ACCEPTANCE.md`. Read all five before changing behavior. Do not add features, roles,
workflows or states that are not defined there. Report ambiguities; record any unavoidable judgment
call as a deviation in `docs/IMPLEMENTATION_REPORT.md`.

## Structure
- `content_bot/` (package `conbot`): aiogram bot, SQLAlchemy/SQLite, Alembic, Redis FSM/leases.
- `sender_service/` (package `sender`): FastAPI + Telethon publication service, own SQLite and spool.
- `integration_tests/`: runs both services as separate processes over HTTP.

## Hard rules
- No cross-service imports, shared database or shared filesystem. HTTP API (`docs/SENDER_API.md`) only.
- Never commit `.env`, `*.session`, databases or runtime storage. Never log tokens, API keys,
  API hashes or Telegram payload contents.
- Sender never performs an interactive Telegram login; it reuses an existing authorized session.
- No network calls inside database transactions. UTC internally; Jalali/Asia/Tehran in the UI.
- Content admins never see destination names, IDs, links, counts, assignments, per-target errors or
  cancellation.
- Mocks are not live verification. Never claim real Telegram behavior was verified by CI.

## Workflow
- Add or update tests for every behavioral change; run each service's tests, migrations
  (`alembic upgrade head && alembic check`) and `ruff check --config ../ruff.toml .` before reporting.
- Report commands executed, results, changed files and remaining risks.
