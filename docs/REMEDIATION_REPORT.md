# CONBOT — Consolidated MVP Remediation Report

PR #1, branch `mvp-implementation`. Audited baseline `44e1248a5bfcdb1fcba61737ef6cca965e09f1a0` (verdict NOT
ACCEPTED). One consolidated remediation pass; no new phase, no redesign, no scope expansion. **PR #1 is not
merged.**

- **Final candidate code SHA: `0e97d61d1c12c9e4654356639f52340f2bbda5b5`** (all code, tests, migrations and spec
  docs). This report is committed on top of it as a docs-only commit.
- Independent audit test patch: **found and applied** — `conbot-audit-tests-44e1248-2ff4c2fa794e.patch` (supplied
  by the owner; 3 files, 252 + 49 + 46 lines). It applied cleanly to `44e1248`; on the baseline all of its
  defect-reproduction tests passed (i.e. they reproduced the defects). Every test was converted into a
  regression test that keeps the audit's scenario and asserts the corrected behavior. It is the authoritative
  scenario source for F-01..F-11 below. (No audit findings were posted on GitHub: PR #1 has one CI comment, no
  reviews/review threads, no issues, no other branches.)

## 1. Commits (on top of 44e1248; local commits replayed 1:1 via MCP `push_files`, large ones in batches)
| Remote commit(s) | Content |
|---|---|
| `075e40b`, `ac51a00`, `6a78041` | Sender: hold/release boundary, key reconciliation lookup, destination slow mode, Telethon error classification, Premium re-check, sticker set linkage, spool limit, migration `0002`, OpenAPI |
| `41bf6fe`, `ce83256` | CONBOT: Content Admin revocation, frozen idempotent handoff with hold/release reconciliation, no handoff expiry, `reconcile` state, durable admin alerts, author-visible lifecycle, migration `0006` |
| `fd3a14e` | CONBOT: durable album assembly (SQLite + Redis lock/debounce), Cloud/Local Bot API media transport, sticker set linkage, migration `0007` |
| `bd27479` | CONBOT: grapheme-cluster emoji conversion (`regex` `\X`) |
| `3dd9818`, `6989a7c` | CONBOT tests: audit patch converted to regression tests; remediation, real-Redis album and transport tests |
| `693f58b` | Sender: always re-verify Premium before custom-emoji sends; integration: audit two-process regression + combined scenarios |
| `599d275` | integration: lint |
| `0e97d61` | docs: remediation semantics, `.env.example` (both), live checklist |

## 2. F-01..F-11 resolution matrix
| ID | Pri | Resolution | Source | Regression tests |
|---|---|---|---|---|
| F-01 Content Admin revocation | P1 | Deactivate/archive fires `author_revoked` in the same transaction: every unsent publication of the admin (pending review, revision required, awaiting new time, approved, pending/in-flight/accepted/held/scheduled/partially delivered handoffs) is silently cancelled; actor, time and reason (`author_inactive`/`author_archived`) recorded; accepted jobs get a durable full cancel; published messages untouched; reactivation restores nothing. | `content_bot/conbot/services/admins.py` (`set_status`), `services/events.py` (`author_revoked`), `services/content.py` (`silent_cancel`, `_cancel_author_content`), `services/handoff.py` (`cancel_for_content`) | `tests/test_audit_adversarial.py::test_F01_*` (3), `tests/test_remediation.py::test_F01_*` (4), `integration_tests/test_combined_scenarios.py::test_C04` |
| F-02 Revocation vs in-flight handoff | P1 | Minimal generic Sender extension: jobs are created `hold: true` (accepted, never dispatchable); CONBOT reconciles the frozen targets against current authorization and calls `POST /v1/jobs/{id}/release` with the revoked targets in `cancel_targets` (atomic at Sender). Revocation before release marks the record and is applied at release; after release it is a per-target cancel. Covers assignment removal, destination deactivation/archive, Content Admin deactivation/archive, full cancellation; restart-safe (idempotent release). | `sender_service/sender/service.py` (`create_job` hold, `release_job`), `api/app.py` (release endpoint), `content_bot/conbot/services/handoff.py` (`revoke_target`, `release_accepted`, `_freeze`) | `test_audit_adversarial.py::test_F02_*` (2), `test_remediation.py::test_F02_*` (2), `sender_service/tests/test_remediation.py::test_held_*`, `test_combined_scenarios.py::test_C03`, `::test_C05` |
| F-03 Immutable handoff + idempotency | P1 | Full request (payload with asset ids, target snapshot, ORIGINAL `due_at`, correlation id, `hold`) frozen as canonical JSON + SHA-256 fingerprint before the first POST and replayed byte-for-byte with the same key; `first_post_at` persisted before the POST; lost responses recovered only by replay; cancellation after a possible POST replays to recover the held job and cancels it; HTTP 409 => `reconcile` state + durable Main Admin alert, job found via `GET /v1/jobs?idempotency_key=` and cancellable; `asset_not_found` (proves no job exists) re-uploads and re-freezes. | `services/handoff.py` (`deliver_pending`, `_freeze`, `_post_rejected`, `build_request`), `sender_client.py` (`create_job` raw bytes, `find_job_by_key`, `release_job`), `sender/service.py` (`list_jobs` key filter) | `test_audit_adversarial.py::test_F03_*` (2), `test_remediation.py::test_F03_*` (4), `sender tests/test_remediation.py::test_lookup_job_by_idempotency_key_*`, `::test_hold_is_part_of_the_idempotent_request`, `integration_tests/test_audit_two_process.py::test_frozen_request_replay_*`, `test_combined_scenarios.py::test_C01`, `::test_C02`, `::test_C06` |
| F-04 2-minute expiry | P1/req | Removed completely (no replacement period): no `expired` transitions, `mark_awaiting_new_time` deleted. Approved content survives outages and is delivered late with its original schedule; actual publication time and delay recorded and shown in the Main Admin job detail; Main Admins can cancel unsent portions. Late approval (approved after requested time) keeps the new-time/immediate workflow. | `services/handoff.py`, `services/content.py`, `bot/handlers/jobs.py` (`detail_text`: original time, sent time, delay), `models.py` (`H_EXPIRED` legacy only) | `test_audit_adversarial.py::test_F04_*`, `test_integration_handoff.py::test_no_handoff_expiry_late_delivery_keeps_original_schedule`, `sender tests/test_remediation.py::test_replay_with_original_past_due_at_*`, `test_combined_scenarios.py::test_C07`, existing `test_content_workflow.py::test_scheduled_jalali_input_and_late_approval_requires_new_choice` |
| F-05 Silent cancellation oracle | P2 | All author-side decisions use `author_visible()`; Edit is pre-checked on the visible lifecycle; `replace_draft_payload`/`submit` no longer branch on internal cancellation (no-target check identical); neutral submit ack ("ثبت شد") never claims success. Cancelled content cannot be published via old interactions; audit retained. | `services/content.py` (`author_visible`, `can_edit`, `replace_draft_payload_in`, `submit`), `bot/handlers/content.py` (`edit_content`), `bot/texts.py` | `test_audit_adversarial.py::test_F05_*` (2), `test_remediation.py::test_F05_*` (3: no-target parity, old interactions, callback parity across ed/pk/ok/now/sub/rev/v) |
| F-06 Album assembly | P2 | In-memory 1.5 s window replaced. SQLite `album_collections` (unique chat+media_group_id) / `album_components` (unique per message id; metadata, order, download state, durable media ref, late flags); components persisted before Redis; Redis per-album lock (owner token, PX lease, owner-checked release) + debounce marker; configurable quiet period from the latest component; generation CAS in one transaction; late parts extend an unsubmitted draft as a NEW revision (old previews/confirmations stale) or are reported after submission; failed/oversized parts reported explicitly; restart sweeper re-downloads interrupted media and rebuilds from SQLite; Redis outage falls back to SQLite. Debounce is not claimed to guarantee completeness. | `content_bot/conbot/services/albums.py`, `models.py` (`AlbumCollection`, `AlbumComponent`), `alembic/versions/0007_album_assembly.py`, `bot/handlers/content.py` (`album_component`), `app.py` (`_album_loop`), `payload.py` (`album_payload`) | `test_audit_adversarial.py::test_F06_*` (2), `test_remediation.py::test_F06_*` (10: duplicates/out-of-order, 10 items, stale preview, late after submission, concurrent confirm+late, restart during collection/download, lock expiry CAS, Redis down, failed download), `tests/test_redis_live.py` (3 real-Redis album tests) |
| F-07 Unicode/emoji | P2 | Matching on extended grapheme clusters (`regex` `\X`, UAX #29) with VS15/VS16 normalization; components inside ZWJ/flag/skin-tone/keycap sequences never converted; UTF-16 offsets, existing custom emoji, code/pre and overlapping entities preserved; deterministic registered-pack mapping + builder duplicate resolution unchanged. | `content_bot/conbot/emoji.py`, `requirements.txt` (`regex`) | `test_audit_adversarial.py::test_F07_*` (2), `test_remediation.py::test_F07_grapheme_matrix` (12 cases), `::test_F07_offsets_utf16_existing_custom_and_overlapping_entities`, existing `test_emoji_conversion.py` |
| F-08 Error classification | P2 | Dispatch: `TimedOutError` (-503), server/5xx RPC, connection loss => `AmbiguousError` (`delivery_unknown`, never resent); `UnauthorizedError`/`AuthKeyError` => `SessionUnavailable` => confirmed no-send, target held, sending paused until the session is healthy; posting rights => permanent `no_post_rights`; unknown 4xx => permanent. Upload stage: all failures confirmed no-send (`upload_timeout`/`upload_failed`) with bounded retry. Attempt log records `stage`. Per-target alert codes raise Main Admin alerts. | `sender/transport/telethon_transport.py`, `sender/worker.py`, `sender/models.py` (`DeliveryAttempt.stage`), `content_bot/conbot/services/handoff.py` (`ALERT_CODES`), `integration.py` | `sender tests/test_audit_transport.py` (9), `tests/test_remediation.py::test_dispatch_timeout_*`, `::test_session_unavailable_*`, `::test_upload_stage_failure_*` |
| F-09 Slow mode | P2 | `SlowModeWait` separate from `FloodWait`; durable `destination_throttles` table (SQLite) applies to every client targeting the chat; due-candidate query skips throttled chats; other destinations/clients continue; overlapping throttles keep the longest; FloodWait remains account-wide. | `sender/transport/base.py`, `telethon_transport.py`, `worker.py`, `service.py` (`set_destination_throttle`, `due_candidates`), `models.py`, `alembic/versions/0002_hold_throttle_stage.py` | `test_audit_transport.py::test_F09_*`, `sender tests/test_remediation.py::test_slow_mode_*` (2), `::test_flood_wait_still_account_wide`, `test_combined_scenarios.py::test_C08`, `::test_C05` |
| F-10 Premium readiness | P2 | Premium re-verified right before every custom-emoji (or >1024-caption) publication (`PREMIUM_RECHECK_SECONDS`, default 0 = always); cache kept for ordinary status queries; unverifiable => held `premium_unverified` (not counted as an attempt); not Premium => `failed premium_unavailable`; never stripped/substituted; Main Admins alerted; same configured session, no login. | `sender/worker.py` (`deliver`), `sender/account.py` (`fresh`), `sender/config.py` | `sender tests/test_remediation.py::test_premium_*` (2), existing `test_delivery.py::test_premium_required_never_strips_custom_emoji`, `test_combined_scenarios.py::test_C09` |
| F-11 Cloud + Local Bot API | P2 | `BOT_API_MODE` (cloud default) / `BOT_API_BASE_URL`; cloud limit 20 MB enforced (config >20 refused; explicit `media_too_large_cloud` error); local mode up to 2000 MB, absolute server paths read only via explicit `LOCAL_BOT_API_SERVER_DIR`→`LOCAL_BOT_API_FILES_DIR` mapping with traversal/symlink validation, otherwise explicit `local_files_not_configured`; streamed bounded-memory downloads with temp+fsync+rename, interrupted transfers deleted and swept; aiogram never set `is_local`; Sender streaming spool + new `SPOOL_MAX_TOTAL_MB`; interrupted uploads never create assets. No Local Bot API server installed/required. | `content_bot/conbot/media_transport.py`, `config.py`, `runtime.py`, `payload.py` (`ingest_media`), `sender/service.py`, `sender/spool.py` (unchanged streaming) | `test_remediation.py::test_F11_*` (5), `test_runtime.py` (cloud API base), `sender tests/test_remediation.py::test_interrupted_upload_*`, `::test_spool_total_limit` |

Note on labels: the audit patch's test named "F08" covers delivery-record state on cancellation; it is
tracked here under R12 (`test_R12_cancel_detected_in_deliver_pending_closes_records`), while the audit's
Telethon transport tests map to F-08/F-09 per the remediation assignment.

## 3. R12 and P3 status
- Delivery state: cancelled handoffs close every non-terminal record (`_cancel_local_records`); terminal records
  never regress (`_apply_job`); Sender outcome stays authoritative for history accuracy (a `sent` after a local
  cancel is recorded and audited); revoked-at-release records `cancelled/revoked`. Tests:
  `test_R12_*` (2), `test_integration_handoff.py`.
- Sticker fidelity: Bot API `set_name` captured; Sender receives `sticker_set_name` + `sticker_file_id` and sends
  the original set document (resolved via the account's own `messages.getStickerSet`) to keep set linkage; falls
  back to an upload when unresolvable. Not verifiable without Telegram → live checklist item.
- Packs: deterministic first-position mapping for duplicates in registered packs, explicit builder resolution,
  mixed Adaptive/Non-Adaptive blocking, real pack creation + auto registration — unchanged; existing tests pass.
- UX retained (multiple Main Admins, closed access, Persian, restrained buttons, dynamic UI pack,
  `set-new-botui-emoji-pack`, tgmacicons fallback) — unchanged; existing tests pass.
- P3: the audit supplied no separate P3 list (the patch contains only F-01..F-08 scenarios). No other actionable
  P3 finding is known; none outstanding.

## 4. Test results (local sandbox, Python 3.12.16, real `redis-server` 8.0.2)
| Suite | Command | Passed | Failed | Skipped |
|---|---|---|---|---|
| sender_service (all) | `cd sender_service && pytest -q` | 78 | 0 | 0 |
| ↳ of which remediation/audit regressions | `tests/test_audit_transport.py tests/test_remediation.py` | 24 | 0 | 0 |
| content_bot (all, with real Redis) | `TEST_REDIS_URL=redis://127.0.0.1:6390/15 pytest -q` | 155 | 0 | 0 |
| ↳ content_bot without `TEST_REDIS_URL` | `pytest -q` | 151 | 0 | 1 module (real-Redis file; not counted as passed) |
| ↳ audit regressions | `tests/test_audit_adversarial.py` | 15 | 0 | 0 |
| ↳ remediation regressions (handler/FSM with fake Bot API) | `tests/test_remediation.py` | 41 | 0 | 0 |
| Real-Redis (CI job scope) | `tests/test_redis_live.py tests/test_foundation.py` | 31 | 0 | 0 |
| ↳ real-Redis only | `tests/test_redis_live.py` (lease/idempotency/FSM TTL + 3 album) | 4 | 0 | 0 |
| Integration (two processes over HTTP) | `cd integration_tests && SENDER_PYTHON=<sender venv> pytest -q` | 27 | 0 | 0 |
| ↳ combined failure scenarios | `test_combined_scenarios.py` (C01–C09) | 9 | 0 | 0 |
| ↳ audit two-process regression | `test_audit_two_process.py` | 2 | 0 | 0 |
| Lint | `ruff check --config ../ruff.toml .` (3 dirs) | clean | | |
| Hygiene | no tracked `.env`/`*.session`/`*.db`; no cross-service imports | clean | | |

Mandatory combined scenarios → tests:
lost response + scheduled crossing `C01`; lost response + cancellation `C02` (+ `test_F03_lost_response_then_cancellation_*`);
immediate publication + target revocation `C03` (+ `test_F02_*`); Content Admin deactivation during handoff `C04`
(+ `test_F01_revocation_during_inflight_handoff_post`); destination deactivation during partial delivery `C05`;
restart during cancellation reconciliation `C06`; Redis restart during album collection
`test_redis_live.py::test_real_redis_restart_during_collection_rebuilds_from_sqlite`; Redis lock expiry during
concurrent album processing `test_redis_live.py::test_real_redis_lock_lease_expiry_does_not_duplicate_draft`; late album
components during preview confirmation `test_remediation.py::test_F06_concurrent_confirm_and_late_arrival` and
`::test_F06_stale_preview_confirmation_after_late_component`; Sender outage then recovery `C07` (+ existing
`test_sender_outage_then_recovery`); multiple clients targeting a slow-mode destination `C08`; Premium loss before
custom-emoji publication `C09`. None produced a duplicate or unauthorized publication, orphaned job, silent content
loss or destination disclosure.

## 5. Migrations and schema
| Service | upgrade head | `alembic check` | downgrade base | re-upgrade |
|---|---|---|---|---|
| sender_service | `0001 → 0002 (head)` | No new upgrade operations detected | ok | ok, `0002 (head)` |
| content_bot | `0001 → … → 0006 → 0007 (head)` | No new upgrade operations detected | ok | ok, `0007 (head)` |
Also covered by `integration_tests/test_migrations_and_hygiene.py` (6 passed) and the CI migration steps.

## 6. CI (GitHub Actions, workflow "CI")
| Run | Event | Head | Outcome |
|---|---|---|---|
| [49693270794](https://github.com/hassan-anari/CONBOT/actions/runs/49693270794) (#38) | push | `0e97d61` | **success** — all jobs completed successfully |
| [49693279175](https://github.com/hassan-anari/CONBOT/actions/runs/49693279175) (#39) | pull_request (synchronize #1) | `0e97d61` | **success** in 2m 34s |
Jobs in each run (7): repository hygiene; sender_service (3.11, 3.12); content_bot (3.11, 3.12); content_bot with real
Redis 7 (service container); integration (two separate virtualenvs/processes over HTTP, incl. combined scenarios).
Runs #16–#37 for the intermediate batch commits were **cancelled** by the workflow's concurrency group (superseded by
the next push), not failed. Only annotations: GitHub's Node.js 20 deprecation warnings for `actions/checkout@v4` /
`actions/setup-python@v5`. The docs-only commit adding this report triggers its own runs (see the PR comment).

## 7. Updated acceptance matrix (automated, fake Telegram — not live verification)
| ID | Evidence (additions in bold) |
|---|---|
| A01 | unchanged tests + **F-05 parity tests**; concurrent review first-wins |
| A02 | unchanged; **R13 SIGBOT check: registration ACTIVE, main admins cannot be content admins (consistent)** |
| A03 | unchanged (`test_emoji_packs.py`) |
| A04 | unchanged |
| A05 | **grapheme matrix (ZWJ, flags, family, skin tones, VS, keycaps, regional indicators), UTF-16 + overlapping/existing custom emoji** |
| A06 | **durable album tests (10 content + 3 real-Redis + 2 audit)**, Cloud 20 MB explicit rejection, Local mapping |
| A07 | **F-01 at every stage, F-02 hold/release reconciliation, C03/C04/C05** |
| A08 | **no handoff expiry (F-04, C01, C07); late approval still requires a new choice** |
| A09 | **hold/release + key lookup isolation, frozen replay, slow mode across clients (C08)** |
| A10 | **-503 ambiguous, session unavailable no-send, upload-stage no-send, slow mode, Premium re-check (C09)** |
| A11 | **cancellation after possible POST recovers the held job (C02), restart during cancel sync (C06), reconcile state cancellable** |
| A12 | **original time, actual time and delay per destination; terminal states never regress; durable alerts** |
| A13 | **new env vars documented; migrations 0002/0006/0007 up/down/re-up; aiogram never local-FS mode** |

## 8. Remaining live-only items (docs/LIVE_ACCEPTANCE.md, owner-run)
Session reuse; actual Premium readiness and Premium loss; actual publication; custom emoji preview/publication
fidelity; real pack creation; Adaptive packs; button colors and custom emoji icons; UI pack replacement + fallback;
all media types; real album timing; sticker set linkage; message ID mapping incl. album members; posting-rights
changes; slow mode; Tehran-time scheduled publication; reconnect + delivery; hold/release behavior against the real
Sender + Telethon. Cloud is the default live environment; Local Bot API large-file verification is separate and
non-blocking. Nothing above has been verified against real Telegram.

## 9. Unresolved limitations (stated, not hidden)
- A Telegram request already handed to MTProto cannot be recalled; a revocation that lands after release and after
  dispatch started is reported `in_flight` (the hold/release boundary removes the avoidable window).
- Release/revocation boundary (P1 closed in the final delta acceptance, see §13): a revocation committed after
  CONBOT's release authorization read but before Sender commits the release is detected from the release response
  and subset-cancelled in the same handoff-loop iteration. The only residual interval is Sender release commit →
  that subset cancel (one HTTP round trip, no poll interval); a target dispatched by Sender's worker inside it is
  Case B (irreversible, reported via `delivery.sent_after_local_cancel`). If Sender is unreachable the revocation
  stays durably pending in `revoked_pending_json` and is applied on recovery/restart.
- Debounce cannot guarantee album completeness (no Telegram signal); late parts are handled explicitly.
- `delivery_unknown` still needs manual channel verification (no blind resend, no exactly-once claim).
- Sticker set linkage depends on Telegram resolving the set document for the Sender account; otherwise an upload
  without linkage is sent (logged).
- Real Telegram behavior is verified only by the owner's live checklist.

## 10. Deviations / judgment calls
1. Generic Sender API extension (documented in SENDER_API.md + OpenAPI): `hold`, `POST /v1/jobs/{id}/release`,
   `GET /v1/jobs?idempotency_key=`, target state `held`, attempt `stage`. Backward compatible; no CONBOT logic in Sender.
2. A late album part that arrives before submission creates a new revision number (needed so every older preview or
   confirmation is provably stale).
3. `SessionUnavailable` at dispatch is treated as confirmed no-send (Telegram refuses unauthorized requests) and holds
   the target without consuming the retry budget; Premium-unverifiable likewise holds.
4. Admin alerts are at-least-once (durable outbox; a crash between send and mark may resend an alert, never a post).
5. Neutral submit acknowledgment text changed to "محتوای شما ثبت شد." so it is never a false success claim.
6. Legacy `expired` handoff rows (pre-0006 data) are kept for history only; no code creates them.

## 11. New configuration
CONBOT (optional): `BOT_API_MODE` (cloud|local, default cloud), `BOT_API_BASE_URL` (default
https://api.telegram.org), `LOCAL_BOT_API_SERVER_DIR` + `LOCAL_BOT_API_FILES_DIR` (both or neither, local mode only),
`MEDIA_DOWNLOAD_TIMEOUT_SECONDS` (300), `ALBUM_QUIET_SECONDS` (2), `ALBUM_LOCK_TTL_SECONDS` (30); `MAX_MEDIA_MB` now
≤ 20 in cloud, ≤ 2000 in local. New dependency `regex`. Sender (optional): `SPOOL_MAX_TOTAL_MB`,
`PREMIUM_RECHECK_SECONDS` (0). Migrations: Sender `0002`, CONBOT `0006`, `0007`.

## 12. R13 — SIGBOT reconciliation
SIGBOT is private; `get_file_contents` returns no bodies. Inspected via MCP: `list_commits` (latest 30, newest
`e6c58c3`, 2026-11-24), per-file stats of the latest 20 commits, and full patches of `181f0c8` (multi Main Admin),
`38b1d53` and `4de8c79` (admin routes / destination domain). Since the previous inspection, the only changes in the
compared areas are: Main Admins as a list (`MAIN_ADMIN_TELEGRAM_IDS`, deduplicated, a Main Admin cannot be
registered as a signalist), destinations created ACTIVE, an extra admin-route callback filter and destination
report buttons. CONBOT is already consistent (equal Main Admins from `MAIN_ADMIN_TELEGRAM_IDS`, `is_main_admin`
conflict on content-admin registration, destinations registered active). SIGBOT's `PRIMARY_MAIN_ADMIN_TELEGRAM_ID`
(alerts to one admin) is not adopted: the CONBOT spec defines equal Main Admins and alerts go to all. No material
inconsistency → no code change. Limitation: current full file contents of SIGBOT (registered-user management,
pagination, Redis/FSM helpers, Persian texts) could not be read; areas whose files did not appear in the latest
commits' file lists were not re-verified beyond the earlier foundation-commit inspection. All other changes in
those commits are trading logic (out of scope).

## 13. Final delta acceptance — P1 closure (release/revocation race)
Defect (found by the independent delta acceptance of `6f53ae1`): `revoke_target` treats an accepted, unreleased
handoff as "before release" and only cancels the DeliveryRecord locally, relying on the release call. A revocation
committed after `release_accepted` read authorization but before Sender applied the release was therefore released
at Sender and never cancelled (scheduled jobs stayed eligible until due; reproduced over real HTTP).
Correction (`content_bot/conbot/services/handoff.py`, `release_accepted`): after a successful release, every
target that is locally `cancelled` but still non-terminal in the release response is added to
`revoked_pending_json` (unless a full cancel is requested) and the handoff is kept unfinalized; the existing
`sync_cancellations` subset-cancels it in the same `run_once`. No API, schema, Sender or migration change.
Effective cancellation boundary: Sender `persist_intent` (target `cancelled_at`/job `cancel_requested_at` re-checked
before every send request). A cancel that reaches Sender before that point is never published, including after the
worker claimed the target (`in_flight` is reported honestly and resolves to `cancelled`).
Regression tests: `content_bot/tests/test_release_revocation.py` (9), `sender_service/tests/test_release_revocation.py`
(3), `integration_tests/test_release_revocation_http.py` (2, separate Sender process, fake MTProto send log).

## 14. Final live-acceptance remediation (24 items, starting commit `8e853b0`)
Owner live testing on native Windows found the items below; all are implemented on `mvp-implementation`
(PR #1 unmerged). Tests: Sender 99, Content Bot 242 (real Redis; 237 + 5 skipped without it), integration 29;
total 370, 0 failed.

- F01–F03 root cause (source + reproduction at the Telethon network boundary): Sender spool objects are named
  `secrets.token_hex(16)` without extension; `upload_file(path)` therefore produced an InputFile name with no
  extension, and Telegram refuses `InputMediaUploadedPhoto` with an extension-less name (PHOTO_EXT_INVALID).
  Single photo: SendMedia → mapped to `rpc_error` (owner #15). Album: UploadMedia in prepare → `upload_failed`
  + retry-wait (owner #20). Mixed albums fail on their photo items. Documents never needed an extension, which is
  why "as file" worked. Fix: `upload_name()` names photo uploads from the bytes' signature (JPEG/PNG/WebP, else
  .jpg; no conversion) and documents by their original name; photo refusals → `media_invalid` (permanent);
  stage-tagged safe diagnostics. Tests: `sender_service/tests/test_telethon_media.py` (12; 10 fail on the old
  adapter). The exact live RPC error is inferred from Telethon's documented rule and the reproduced symptoms;
  it must be confirmed by the owner's live run.
- S01 root cause: content messages outside `Compose.waiting_content` (home state after a submission, pack
  choice, preview, time steps) and album parts outside the workflow matched no handler and were dropped silently;
  in addition, old compose callbacks (pack/preview/time) had no workflow check and could pull a user out of a newer
  workflow, and a built album could set `choosing_pack` over a user who had already left. Fixes: fallback
  handler answers every authorized message; `owns()` guard on compose callbacks; album FSM adoption only into the
  collecting workflow; `reset_workflow()` single cleanup. Exact live trigger sequence not reproducible without the
  owner's session; the three mechanisms are reproduced in `tests/test_live_delta.py`.
- S02–S05, U01–U10, F04, E01–E05: see `docs/UX_SPEC.md`, `docs/PRODUCT_SPEC.md` (final revisions),
  `docs/ARCHITECTURE.md`, `docs/DEPLOYMENT.md` §1/§3a, migration `0008`, and `docs/LIVE_DELTA_CHECKLIST.md`.
- E02: bisected aiogram 3.34.0 import with the owner's exact dependency versions: CPython 3.11.2–3.11.8 fail
  (`unhashable type: 'FailFast'`), 3.11.9/3.11.10/3.11.11/3.11.13/3.11.18 and 3.12 pass. Minimum 3.11.9 enforced.
- E05: new `windows` CI job (Python 3.11/3.12, independent venvs, imports, full Sender and Content Bot suites
  incl. cross-process locks and real Sender process startup with the fake transport, migrations).

## 15. Final owner acceptance polish (on top of owner commit `442a141`)
Owner synchronization kept as-is (neutral filters in the shared helper and the pack list, icon fallback choices,
mode button wording, status label, default UI pack NewsEmoji); the complete semantic icon set (label, type, id,
info, user, warning, link) is present. Incomplete sync corrected: the UI-pack prompt still advertised tgmacicons
(now reads `DEFAULT_UI_EMOJI_PACK`) and one test still assumed tgmacicons as the default.
- DELTA-01: a template test checks every `{i_*}` placeholder in every system template; the real builder → create →
  PACK_VIEW path is rendered with a full custom UI pack; a rendering failure after creation now falls back to a
  plain confirmation, and a repeated tap never creates again (build row stays `created`).
- DELTA-02: one `filter_row` helper for all ordinary list filters (destinations, content admins, pack registry);
  review/current/history pages have no filter rows; assignment and emoji selection keep their selected styles.
- DELTA-03: destination preview fully icon-driven with one status icon per right; system notices
  (errors, confirmations, success, warnings, prompts, empty states) use `notice()`/`empty()`; toasts stay plain.
- DELTA-04: `DestReg.waiting_label`; per-registration token in callbacks (stale/repeated/abandoned confirmations
  answer as stale); shared `clean_label` rule; no migration.
Tests: `content_bot/tests/test_owner_polish.py`.

## Status
No unresolved P0/P1. All P2 findings fixed with regression evidence. Status: **READY-FOR-FINAL-LIVE-DELTA-ACCEPTANCE**
(subject to the owner-run live checklist; PR #1 not merged).
