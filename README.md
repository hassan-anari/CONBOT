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

## Tests

```bash
cd sender_service && pip install -r requirements-dev.txt && pytest -q
cd content_bot && pip install -r requirements-dev.txt && pytest -q
```

Automated tests use fake Telegram transports and disposable databases; they do **not** verify real
Telegram behavior. See [`docs/ACCEPTANCE.md`](docs/ACCEPTANCE.md) for the owner-run live gate.
