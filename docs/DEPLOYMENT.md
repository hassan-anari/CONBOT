# Local deployment and operations (MVP)

Two independent services on one machine, talking over loopback HTTP. No domain, TLS or public
endpoint is required for the MVP. Each service has its own virtualenv, `.env`, SQLite database,
Alembic migrations and runtime directory; they share **no** files or databases.

```
Telegram Bot API  <──>  content_bot (python -m conbot)  ──HTTP──>  sender_service (python -m sender)  <──MTProto──>  Telegram
                          SQLite + Redis (FSM/leases)      127.0.0.1:8080       SQLite + media spool
```

## 1. Prerequisites
- Linux/macOS host with persistent local disk, Python 3.11 or 3.12.
- Redis 6+ listening locally (`redis-server`), used only for ephemeral FSM state, poller lease and
  update de-duplication. It is not a source of truth; losing it only resets in-progress dialogs.
- A **new** bot created with @BotFather by the Premium account (custom emoji in bot messages and
  pack creation need a Premium-owned bot), and that Premium account must have pressed /start in it.
- `TELEGRAM_API_ID` / `TELEGRAM_API_HASH` from https://my.telegram.org and an **existing, already
  authorized** Telethon session file for the Premium publishing account (see `SESSION_REUSE.md`).

## 2. Sender Service
```bash
cd sender_service
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env && chmod 600 .env
python -m sender new-client-key conbot     # prints an API key + the SENDER_CLIENTS entry
#   put the printed "conbot:<sha256>" into SENDER_CLIENTS in sender_service/.env
#   put the printed API key into SENDER_API_KEY in content_bot/.env (never into the Sender .env)
alembic upgrade head
python -m sender serve                       # 127.0.0.1:8080 unless HOST/PORT are changed
```
Checks: `curl -s http://127.0.0.1:8080/health` and
`curl -s -H "Authorization: Bearer $KEY" http://127.0.0.1:8080/v1/account/status` must report
`"ready": true` and `"premium_ready": true`. OpenAPI: `http://127.0.0.1:8080/docs`
(the committed, versioned document is `sender_service/openapi/v1.json`).

Several clients: add more `client_id:sha256[:quota_mb[:max_active_jobs]]` entries separated by `;`.
Each client sees only its own assets and jobs; all clients share one account rate limit and are
scheduled round-robin.

## 3. Content bot
```bash
cd content_bot
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env && chmod 600 .env       # token, Main Admin IDs, owner ID, Sender URL/key
alembic upgrade head
python -m conbot
```
Both entry points refuse to start if the database is not at the latest migration. The bot refuses
to start if another process holds its Redis poller lease (one poller per token).

Start order: Redis → Sender → content bot. Stopping order: content bot → Sender. Both handle
SIGTERM gracefully (in-flight sends finish; nothing is lost because intent and results are in SQLite).

## 4. Example systemd units (loopback only)
```ini
# /etc/systemd/system/conbot-sender.service
[Service]
User=conbot
WorkingDirectory=/opt/conbot/sender_service
ExecStart=/opt/conbot/sender_service/.venv/bin/python -m sender serve
Restart=on-failure
UMask=0077
[Install]
WantedBy=multi-user.target
```
```ini
# /etc/systemd/system/conbot-bot.service
[Unit]
After=redis.service conbot-sender.service
[Service]
User=conbot
WorkingDirectory=/opt/conbot/content_bot
ExecStart=/opt/conbot/content_bot/.venv/bin/python -m conbot
Restart=on-failure
UMask=0077
[Install]
WantedBy=multi-user.target
```

## 5. Storage, permissions and backups
- Runtime data lives under each service's `runtime/` directory by default (ignored by Git).
  Media files are created `0600`, directories `0700`; the session file is forced to `0600`.
- SQLite runs in WAL mode with foreign keys on. Back up online with
  `sqlite3 runtime/sender.db ".backup runtime/sender-$(date +%F).db"` (same for `conbot.db`), and
  copy the Sender `runtime/spool/` and CONBOT `runtime/media/` directories. Never commit backups.
- Sender deletes spooled assets only when no unfinished job references them and they are older
  than `ASSET_RETENTION_HOURS`. CONBOT keeps original media for tracking.

## 6. Limits (documented, configurable)
- Bot API downloads are limited to 20 MB per file (`MAX_MEDIA_MB`, default 20); larger media is
  rejected explicitly when the author sends it.
- Sender: `MAX_ASSET_MB` (default 50), per-client storage quota and active-job quota, max 100
  targets per job, max 10 messages per job, albums of 2–10 items (photo+video, documents only,
  or audio only), text ≤ 4096 and caption ≤ 2048 UTF-16 units (captions > 1024 need Premium).
- Custom emoji sets: ≤ 200 emoji; creation sends the first 50 and adds the rest one by one.

## 7. Remote Sender later (no code change)
Keep Sender on `127.0.0.1` and put an HTTPS reverse proxy (nginx/Caddy) in front of it on the
remote host, then set `SENDER_API_URL=https://sender.example.org` in the content bot. Never expose
the plain HTTP port publicly. API keys travel only in the `Authorization` header.

## 8. Logs and troubleshooting
Logs go to stderr with token/API-key/API-hash redaction; message contents are not logged.
- `account_not_ready` / `session_unauthorized` → the session file is not authorized; replace it
  (see `SESSION_REUSE.md`). Sender never prompts for a login.
- `wrong_account` → `EXPECTED_SENDER_TELEGRAM_ID` does not match the session's account.
- `premium_unavailable` on targets → Premium expired; nothing is downgraded or stripped.
- `delivery_unknown` → a send was interrupted after the request left; check the channel manually.
  It is never resent automatically.
