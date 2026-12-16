# CONBOT MVP — Implementation report

> The consolidated remediation of the audited baseline `44e1248` is reported in
> [`REMEDIATION_REPORT.md`](REMEDIATION_REPORT.md); it supersedes deviations 4, 5, 8, 10 and the album/20 MB limitations below.

Branch `mvp-implementation`, pull request "CONBOT MVP implementation". Specs in `docs/` were the
source of truth; no roles, features or workflows outside them were added.

## Status per phase
| Phase | Scope | Status |
|---|---|---|
| 01 Foundation | two service skeletons, config/.env.example, SQLite (WAL, FK) + Alembic, redaction, Redis lease/idempotency, Jalali/Tehran, Persian/RTL helpers, closed access, CI | Done |
| 02 Sender Service | API v1 (health, account status, destination inspect, assets, jobs, list, detail, cancel), per-client Bearer auth/isolation/quotas, existing-session Telethon transport (no login), Premium/account health, durable spool, persistent queue, scheduler, fair bounded worker, retries/backoff, FloodWait, ambiguous → `delivery_unknown`, idempotency, restart recovery, OpenAPI `openapi/v1.json` | Done |
| 03 Admin management | equal Main Admins from ENV, content admin register/active/inactive/archive, Review Required / Fast Forward, destination registration by ID/@username with bot+Sender rights inspection, preview/confirm, duplicates/private chats rejected, labels, statuses, pagination, many-to-many assignments with confirmed removal, audit log | Done |
| 04 Emoji & UX | real pack registry (validated `custom_emoji` sets, Adaptive/Non-Adaptive), samples, rename/activate/deactivate/remove/default, builder (homogeneous sources, numbered toggles, paging, explicit duplicate resolution, real set creation under Premium owner, verification, safe retry), UTF-16 conversion, UI pack command with preview/confirm/reset/fallback (tgmacicons → Unicode), restrained button styles, `icon_custom_emoji_id` with graceful fallback | Done |
| 05 Content workflow | media ingestion (SHA-256, 0600), exact Bot API preview, pack/no conversion, edit/change pack/abandon, immediate or Jalali+Tehran schedule, review cards to all Main Admins, atomic first decision, reject reason + revision cycle, stale callbacks, late approval re-choice, Fast Forward, immutable submitted revisions, frozen targets | Done |
| 06 Integration | transactional outbox with stable Idempotency-Key, asset upload by bytes, auto destination resolution, revocation/deactivation stops unsent targets (subset cancel), silent cancellation incl. cancel-before-handoff and in-flight POST race, polling reconciliation, partial delivery, per-target message IDs incl. album members, Main Admin current jobs/history views, restart-safe | Done |
| 07 Acceptance | integration suite with Sender as separate process, multi-client isolation, crash/restart, FloodWait, Premium loss, migrations for both services, hygiene checks, docs (DEPLOYMENT, SESSION_REUSE, LIVE_ACCEPTANCE, this report), CI jobs | Done (live gate pending owner) |

## Test results (local, sandbox, Python 3.12.16)
| Suite | Command | Result |
|---|---|---|
| sender_service | `cd sender_service && pytest -q` | **54 passed** |
| content_bot | `cd content_bot && pytest -q` | **95 passed, 1 skipped** (real-Redis test runs only with `TEST_REDIS_URL`, i.e. in CI) |
| integration | `cd integration_tests && SENDER_PYTHON=<sender venv python> pytest -q` | **16 passed** |
| lint | `ruff check --config ../ruff.toml .` in each service and `integration_tests` | clean |
| migrations | fresh SQLite: sender `upgrade head` → `0001 (head)`, content bot `upgrade head` → `0005 (head)`; `alembic check` "No new upgrade operations detected" for both; full downgrade to base and re-upgrade succeed | pass |

CI (`.github/workflows/ci.yml`): repo hygiene, sender_service (3.11/3.12), content_bot (3.11/3.12),
content_bot with real Redis 7, integration (two separate virtualenvs). CI results are reported in
the PR; MCP cannot read Actions runs, so CI is considered **unverified** unless stated in the PR.

## Acceptance coverage (automated, mocked Telegram — not live verification)
| ID | Automated evidence |
|---|---|
| A01 | `content_bot/tests/test_foundation.py` (closed access, forged callbacks), `test_admin_management.py` (lifecycle, role isolation), `test_content_workflow.py::test_concurrent_decisions_exactly_one_wins`, `::test_review_cards_to_all_admins_and_first_decision_wins` |
| A02 | `test_admin_management.py` (canonical IDs, preview/confirm, duplicates, insufficient bot/Sender rights, private chat, many-to-many, no leakage) |
| A03 | `test_emoji_packs.py` (registration, mixed/regular rejected, builder flow, conflicts, owner, verification mismatch, safe retry, >50 emoji) |
| A04 | `test_emoji_packs.py::test_ui_pack_*`, icon fallback middleware, styles |
| A05 | `test_emoji_conversion.py`, `test_content_workflow.py::test_fast_forward_text_flow_with_conversion_and_exact_preview`, `sender_service/tests/test_delivery.py::test_text_with_entities_roundtrip_exact`, `integration_tests::test_exact_text_entities_reach_telegram_transport` |
| A06 | `test_media_matrix.py`, `test_content_workflow.py` (photo ingestion, album collection, unsupported types), `sender_service/tests/test_delivery.py::test_media_types_and_album_ids`, `integration_tests::test_end_to_end_media_delivery_without_shared_filesystem` |
| A07 | `test_content_workflow.py` (mode snapshot, Fast Forward, rejection/revision, stale approval, no eligible target), `test_integration_handoff.py::test_revocation_before_and_after_handoff` |
| A08 | `test_foundation.py` (Jalali leap/invalid, Tehran↔UTC, past), `test_content_workflow.py::test_scheduled_jalali_input_and_late_approval_requires_new_choice`, `integration_tests::test_restart_across_due_time_delivers_once` |
| A09 | `sender_service/tests/test_api.py` (isolation, idempotency, quotas), `test_delivery.py::test_fair_scheduling_across_clients`, `integration_tests::test_two_clients_isolated_and_idempotency_over_http` |
| A10 | `test_delivery.py` (FloodWait, no-send retry, ambiguous, restart recovery, Premium), `integration_tests::test_crash_after_send_is_never_resent`, `::test_flood_wait_and_partial_delivery`, `::test_premium_loss_never_downgrades`, `::test_sender_outage_then_recovery` |
| A11 | `test_integration_handoff.py` (cancel before/after handoff, POST race, privacy), `test_delivery.py::test_cancel_*`, `integration_tests::test_silent_cancel_of_scheduled_job_and_revocation_subset` |
| A12 | `test_integration_handoff.py::test_reconcile_partial_delivery_and_album_ids`, `::test_archive_preserves_delivery_history`, revision/source/preview/review IDs persisted (`test_content_workflow.py`) |
| A13 | `integration_tests/test_migrations_and_hygiene.py`, `sender_service/tests/test_telethon_transport.py` (no login, missing/unauthorized/wrong account), config tests (loopback default, configurable/HTTPS URL), log redaction tests |

## Unverified live behaviors (require `docs/LIVE_ACCEPTANCE.md`)
Everything that touches real Telegram is mocked in tests and **not verified**:
Telethon session reuse against real servers; raw MTProto sends (`SendMessage/SendMedia/SendMultiMedia`
with persisted `random_id`, `UpdateMessageID` mapping); upload attributes for video notes, voice,
animations and stickers; FloodWait/slow-mode error mapping; rights detection via
`get_permissions`; `me.premium`; Bot API custom emoji in bot previews/review copies (requires a
Premium-owned bot); `createNewStickerSet`/`addStickerToSet` with file_ids taken from other sets and
the resulting custom emoji IDs; `InlineKeyboardButton.style` and `icon_custom_emoji_id` rendering;
`getChat`/`getChatMember` rights; album collection timing; actual publication at Tehran time.

## Known limitations
- Cloud Bot API file downloads are limited to 20 MB (explicit rejection); an optional Local Bot API server
  is configurable (`BOT_API_MODE=local`, see DEPLOYMENT.md §6) — superseded by the remediation (F-11).
- One content item = one message or one album (the Sender API itself accepts up to 10 messages).
- Rejected explicitly as not reproducible through the Sender API: polls, locations/venues, contacts,
  dice, games, invoices, stories, paid media, giveaways, checklists, `text_mention` entities and
  "caption above media".
- `delivery_unknown` targets require manual verification in the channel; there is no automatic
  MTProto history reconciliation (by design: no blind resend, no exactly-once claim).
- ~~Album parts are collected in memory for 1.5 s~~ — replaced by durable album assembly (SQLite components,
  Redis lock/debounce, restart recovery; remediation F-06). FSM dialogs live in Redis.
- The bot uses synchronous SQLAlchemy with short local SQLite transactions inside the async process.
- The integration suite runs the Sender as a separate process; the Telegram-facing bot process is
  not started (it needs real Telegram) — its outbox/HTTP client code runs in the test process.
- Real-Redis tests now also run locally against a real `redis-server` 8.0.2 (see REMEDIATION_REPORT.md).

## Deviations and judgment calls
1. **Command name**: `set-new-botui-emoji-pack` contains hyphens, which BotFather command menus do
   not allow; it is matched as the exact text `/set-new-botui-emoji-pack` (also without the slash),
   only from Main Admins in private chat, and is not listed in the command menu.
2. Packs whose stickers mix Adaptive and Non-Adaptive are rejected at registration (needed to
   "block mixing at every stage").
3. Duplicate Unicode inside a *registered* pack maps deterministically to the first position; the
   explicit resolution UI applies to the builder (where the author of the pack chooses).
4. ~~2-minute handoff expiry~~ — REMOVED by the remediation (F-04): approved content is delivered late
   after an outage, keeping its original time; no replacement expiry.
5. ~~Deactivating a content admin does not cancel approved jobs~~ — REMOVED (F-01): deactivation/archival
   silently cancels all unsent publications of that admin at every stage.
6. Archived content admins and destinations are terminal (history kept); removed packs can be
   registered again.
7. Inactive/archived content admins receive the same neutral closed-access reply as unknown users.
8. Author actions are decided on the author-visible lifecycle only, identically for silently cancelled
   content (remediation F-05); cancelled content never progresses to publication.
9. Sender aggregate job state adds `in_progress`, `partial` and `mixed` to the per-target states.
10. Sender rights are re-checked by the send itself (a lost right yields `no_post_rights`) rather than
    an extra pre-send inspection per target, to avoid extra rate-limited calls; Premium is re-verified
    right before every custom-emoji publication (remediation F-10).
11. Client credentials are configured as SHA-256 digests in `SENDER_CLIENTS`; plaintext keys live only
    in the client's `.env`.
12. SIGBOT is private; `mcpcall get_file_contents` returned only a status line (no body), so SIGBOT was
    inspected through `get_commit` full patches of its foundation commits (CI, Redis runtime, access
    control, destinations, pagination, bidi formatting, SQLite setup); later SIGBOT commits were not
    read in full. CONBOT (public) files were read via raw.githubusercontent.com; all writes used MCP.
