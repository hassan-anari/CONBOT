# Reusing an existing Telethon session (Sender Service)

The Sender Service publishes through ONE Telegram user account (the Premium account) using an
existing, already-authorized Telethon session file. It **never** performs an interactive login:
it does not call `start()`, never asks for a phone number, code or 2FA password, and never creates
a new session file.

## Requirements
- The session file was produced earlier by Telethon (`<name>.session`, SQLite format) for the same
  `TELEGRAM_API_ID`/`TELEGRAM_API_HASH` pair, and is still authorized.
- The account is Premium (custom emoji and long captions require it).
- No other process uses the session at the same time. **Stop any old test script or bot that
  uses this session before starting Sender.** Sender takes an exclusive lock
  (`<session>.lock`) and refuses to start if another Sender owns it; it cannot detect foreign
  non-Sender processes, and two MTProto clients on one session can corrupt it or trigger
  AUTH_KEY_DUPLICATED.

## Steps
1. Stop the process that currently uses the session; copy the file to a private location, e.g.
   `/opt/conbot/secrets/sender.session`, owned by the service user, mode `0600`
   (Sender also tightens permissions to `0600` on start).
2. In `sender_service/.env` set
   ```
   TELEGRAM_API_ID=<id>
   TELEGRAM_API_HASH=<hash>
   TELEGRAM_SESSION_PATH=/opt/conbot/secrets/sender.session
   EXPECTED_SENDER_TELEGRAM_ID=<numeric user id of that account>
   ```
3. `alembic upgrade head && python -m sender serve`
4. Verify: `GET /v1/account/status` → `ready: true`, `account_matches: true`, `premium: true`.

## Failure behavior (safe by design)
| Situation | Result |
|---|---|
| File missing | `session_missing`; no file is created; nothing is sent |
| File present but not authorized / revoked | `session_unauthorized`; client disconnects; nothing is sent |
| Authorized for a different account | `wrong_account`; nothing is sent |
| Premium missing/expired | `premium_unavailable` for payloads that need it; never downgraded |

The API keeps serving `/health` and `/v1/account/status` so the problem is visible; queued jobs
wait and start once a valid session is configured and the service restarted.

## Never
- Never commit the session file, `.env`, or copies of them (they are ignored by `.gitignore`;
  CI fails if one is tracked). Never paste them into logs, issues or CI secrets.
- Never run CI against the real session; automated tests use a fake transport only.
