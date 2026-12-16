# CONBOT

Telegram content preparation, review and publication system made of **two independently runnable
services** that communicate only over a versioned HTTP API:

| Service | Path | Stack | Owns |
|---|---|---|---|
| Content bot | `content_bot/` (package `conbot`) | aiogram 3, SQLAlchemy + SQLite, Alembic, Redis (FSM/leases only) | admins, destinations, assignments, emoji packs, content, revisions, review, requested time, handoff outbox, tracking |
| Sender Service | `sender_service/` (package `sender`) | FastAPI, Telethon, SQLAlchemy + SQLite, Alembic, durable media spool | executable queue, scheduling, retries, FloodWait, cancellation, delivery results |

Specifications (source of truth): [`docs/PRODUCT_SPEC.md`](docs/PRODUCT_SPEC.md),
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), [`docs/SENDER_API.md`](docs/SENDER_API.md),
[`docs/UX_SPEC.md`](docs/UX_SPEC.md), [`docs/ACCEPTANCE.md`](docs/ACCEPTANCE.md).

Each service has its own `requirements.txt`, `.env.example`, database, Alembic migrations, tests,
entry point and runtime storage. Neither imports the other, and they share no database or files.

## Quick start (local, loopback)

```bash
# Sender Service
cd sender_service
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # fill in values; see docs/DEPLOYMENT.md
alembic upgrade head
python -m sender serve        # listens on 127.0.0.1:8080 by default

# Content bot (another shell)
cd content_bot
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
alembic upgrade head
python -m conbot
```

## Repository layout

```
content_bot/        aiogram bot (package conbot): admins, destinations, packs, UI pack, content, review,
                    handoff outbox, tracking. Own requirements, .env.example, Alembic, tests.
sender_service/     FastAPI + Telethon publication service (package sender). Own requirements,
                    .env.example, Alembic, tests, versioned OpenAPI (openapi/v1.json).
integration_tests/  Runs the Sender as a separate process and drives it over HTTP from CONBOT code.
docs/               Specifications + DEPLOYMENT, SESSION_REUSE, LIVE_ACCEPTANCE, IMPLEMENTATION_REPORT.
```

Operations: [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) · existing session reuse:
[`docs/SESSION_REUSE.md`](docs/SESSION_REUSE.md) · owner live checklist:
[`docs/LIVE_ACCEPTANCE.md`](docs/LIVE_ACCEPTANCE.md) · status and deviations:
[`docs/IMPLEMENTATION_REPORT.md`](docs/IMPLEMENTATION_REPORT.md).

## Tests

```bash
cd sender_service && pip install -r requirements-dev.txt && pytest -q
cd content_bot && pip install -r requirements-dev.txt && pytest -q
# integration (Sender in its own interpreter):
cd integration_tests && SENDER_PYTHON=../sender_service/.venv/bin/python python -m pytest -q
```

Automated tests use fake Telegram transports and disposable databases; they do **not** verify real
Telegram behavior. See [`docs/ACCEPTANCE.md`](docs/ACCEPTANCE.md) for the owner-run live gate.
