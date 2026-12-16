# Local deployment and operations (MVP)

Two independent services on one machine, talking over loopback HTTP. No domain, TLS or public
endpoint is required for the MVP. Each service has its own virtualenv, `.env`, SQLite database,
Alembic migrations and runtime directory; they share **no** files or databases.

```
Telegram Bot API  <──>  content_bot (python -m conbot)  ──HTTP──>  sender_service (python -m sender)  <──MTProto──>  Telegram
                          SQLite + Redis (FSM/leases)      127.0.0.1:8080       SQLite + media spool
```

## 1. Prerequisites
- Linux/macOS or native Windows 10/11 host with persistent local disk.
- Python **3.12** (recommended; owner-verified 3.12.10) or **3.11.9+**. CPython 3.11.0–3.11.8 cannot import
  aiogram 3.34 (`TypeError: unhashable type: 'FailFast'` inside `typing.py`; bisected: 3.11.8 fails,
  3.11.9 works with aiogram 3.34.0 / pydantic 2.14.4 / pydantic-core 2.50.5 / typing-extensions 4.16.0 /
  annotated-types 0.8.0). `python -m conbot` refuses such interpreters with an explicit message. The Sender
  itself imports on 3.11.2, but use the same supported interpreter for both. Keep one virtualenv per service.
- Redis 6+ (any RESP2 server; Redis 7 in CI, 8.x verified locally). CONBOT connects with RESP2 explicitly
  (no HELLO/RESP3 probe, so no "does not support HELLO" fallback warning); `REDIS_PROTOCOL=3` opts into RESP3.
  No Redis modules are needed. Redis listening locally (`redis-server`), used only for ephemeral FSM state, poller lease, update
  de-duplication and per-album locks/debounce (all keys expire). It is not a source of truth; losing it only
  resets in-progress dialogs and delays album assembly (components are already in SQLite).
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

## 3a. Native Windows (PowerShell / PyCharm, no Docker or WSL)
Same independent-service model; only commands and paths differ. Run each service from its own directory.

```powershell
# Python 3.12 (or 3.11.9+) from python.org; check:
py -3.12 --version

# --- Sender Service ---
cd sender_service
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1          # PyCharm: set this .venv as the project interpreter for sender_service
python -m pip install -r requirements.txt
python -m pip check
Copy-Item .env.example .env            # edit with Notepad / PyCharm
python -m sender new-client-key conbot # SENDER_CLIENTS entry -> sender .env, API key -> content_bot .env
python -m alembic upgrade head
python -m sender serve
```
`.env` paths on Windows: use absolute paths with forward slashes or escaped backslashes, e.g.
`TELEGRAM_SESSION_PATH=C:/conbot/runtime/sender/account.session`, `SPOOL_PATH=C:/conbot/runtime/sender/spool`,
`DATABASE_URL=sqlite:///C:/conbot/runtime/sender/sender.db`. Reuse the existing authorized `.session` file
(copy it, never create a new session; see SESSION_REUSE.md). Health: in a second PowerShell window
`Invoke-RestMethod http://127.0.0.1:8080/health` and
`Invoke-RestMethod http://127.0.0.1:8080/v1/account/status -Headers @{Authorization="Bearer <key>"}`
(`ready` and `premium_ready` must be true).

```powershell
# --- Content Bot (second terminal, its own venv) ---
cd content_bot
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m conbot --check               # interpreter, imports, configuration; no network
python -m alembic upgrade head
python -m conbot
```
Redis on Windows: any Redis-compatible RESP2 server reachable at `REDIS_URL` (e.g. Memurai, or Redis on another
host); CONBOT needs no modules.

Order: Redis → Sender → Content Bot; stop with Ctrl+C in reverse order (Content Bot first). Both stop
gracefully; Ctrl+C on Windows is handled without POSIX signal handlers.

Exclusive ownership on Windows: the Sender takes OS byte-range locks (`msvcrt`, byte 0) on
`<SPOOL_PATH>/sender.lock` and `<session>.session.lock`; a second Sender on the same session/spool exits with
code 3 ("another Sender process already owns this session/spool"). The lock disappears with the process (also
after a crash/kill); leftover `.lock` files are harmless and must not be deleted while a Sender runs.

Credential and session security on Windows: POSIX `chmod 600` has no effect on NTFS. Keep `.env` files, the
`.session` file and the runtime directory in a folder only your Windows account can read (Properties →
Security, remove other users/groups), outside any synced/shared folder, and never commit them.

Troubleshooting: `ModuleNotFoundError: fcntl` → you are running a pre-remediation checkout; update.
`TypeError: unhashable type: 'FailFast'` → Python older than 3.11.9; recreate the venv with 3.12.
`another Sender process already owns this session/spool` → another Sender (or PyCharm run) is still running.
`database schema is not at the latest migration` → run `python -m alembic upgrade head` in that service.

### Upgrading an existing installation (no data loss)
1. Stop the Content Bot, then the Sender. Back up both runtime directories / SQLite files.
2. Replace the source tree with the new commit (keep `.env`, databases, spool, media and the session file;
   remove local source patches such as the temporary `fcntl` workaround — the fix is now permanent).
3. In each service's venv: `python -m pip install -r requirements.txt`.
4. `python -m alembic upgrade head` in `sender_service` (no Sender schema change) and in `content_bot`
   (adds migration `0008`: builder-scoped source table; in-progress builder drafts are migrated; all
   destinations, admins, assignments, packs, UI pack, content, history, schedules and jobs are kept).
5. Start Sender, then Content Bot. In-progress dialogs may restart (FSM is temporary); send `/start`.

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

## 6. Limits and Bot API transport (documented, configurable)
- **Cloud (default)**: `BOT_API_MODE=cloud`, `BOT_API_BASE_URL=https://api.telegram.org`. Telegram's cloud
  Bot API serves bot downloads only up to 20 MB, so `MAX_MEDIA_MB` (default 20) cannot exceed 20 in cloud
  mode (startup refuses); larger media is rejected explicitly when the author sends it.
- **Local Bot API server (optional, separate, not installed or required by CONBOT)**: `BOT_API_MODE=local`,
  `BOT_API_BASE_URL=http://127.0.0.1:8081`, `MAX_MEDIA_MB` up to 2000. A local server (`--local`) reports
  absolute file paths on its own disk; CONBOT reads them only if `LOCAL_BOT_API_SERVER_DIR` (prefix reported
  by the server) and `LOCAL_BOT_API_FILES_DIR` (same directory as visible to CONBOT) are both set; resolved
  paths must stay inside that directory. Without the mapping such files are rejected explicitly. Relative
  paths are downloaded over HTTP. Media still reaches Sender only through `POST /v1/assets`; raise the Sender
  `MAX_ASSET_MB` (and quotas / `SPOOL_MAX_TOTAL_MB`) accordingly. Large-file live verification is a separate,
  non-blocking item.
- Downloads and uploads are streamed in 64 KiB / 1 MiB chunks (bounded memory) to temporary files that are
  fsynced and renamed; interrupted transfers are deleted (`.*.part` swept at startup) and never referenced.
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
- `delivery_unknown` → a send was interrupted after the request left (incl. Telegram -503 Timeout);
  check the channel manually. It is never resent automatically.
- `slow_mode` → the destination's slow mode delays only that destination; other chats continue.
- `session_unavailable` → the session was rejected during a send; nothing was sent; sending resumes when
  the session is healthy again (replace it per `SESSION_REUSE.md` if needed).
- `premium_unverified` → Premium could not be verified right before a custom-emoji send; the target is held.
- Handoff state `reconcile` (Main Admin alert) → Sender reported an idempotency conflict for the key; no
  replacement job was created; inspect it in "کارهای جاری" and cancel if needed.

## 9. New configuration (remediation)
- `REDIS_PROTOCOL` (Content Bot, optional, default `2`): `3` opts into RESP3.
CONBOT: `BOT_API_MODE`, `BOT_API_BASE_URL`, `LOCAL_BOT_API_SERVER_DIR`, `LOCAL_BOT_API_FILES_DIR`,
`MEDIA_DOWNLOAD_TIMEOUT_SECONDS`, `ALBUM_QUIET_SECONDS`, `ALBUM_LOCK_TTL_SECONDS` (all optional, safe defaults).
Sender: `SPOOL_MAX_TOTAL_MB`, `PREMIUM_RECHECK_SECONDS` (optional). Migrations: Sender `0002`, CONBOT `0006`, `0007`
(`alembic upgrade head` in each service; both refuse to start on an outdated schema).
