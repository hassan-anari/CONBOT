# Sender API v1
Generic REST JSON API, multipart media upload, Bearer API key identifies client. Scope every asset/job to authenticated client; foreign IDs return not found. No secrets in logs. Loopback HTTP now, HTTPS for remote later. Versioned OpenAPI; polling only in MVP.
- GET /health: non-sensitive health/readiness.
- GET /v1/account/status: connection and Premium readiness.
- POST /v1/destinations/inspect: canonical chat ID, title/type, sender admin/post rights or typed error.
- POST /v1/assets: multipart bytes and metadata; durable scoped asset ID/checksum, enforce quotas.
- POST /v1/jobs: required Idempotency-Key, immutable payload, targets, optional due_at UTC, correlation ID. Ordered items, text/caption, UTF-16 entities/custom emoji IDs, asset references and type attributes. Validate combinations. Durable acceptance before response; same key/payload returns same job, changed payload conflict.
- GET /v1/jobs: paginated client-owned jobs.
- GET /v1/jobs/{id}: aggregate/per-target state, attempts, timestamps, actual Telegram chat/message IDs including album members, safe errors/retry info.
- POST /v1/jobs/{id}/cancel: idempotent cancel unsent portions, optional target subset for revocation; report in-flight/already sent, never delete Telegram messages.
States queued, scheduled, sending, retry_wait, sent, failed, cancelled, delivery_unknown; aggregate partial/mixed outcomes. Persist intent before send and result after; stable MTProto random IDs where supported, conservative reconciliation. No exactly-once claim. Retry confirmed no-send transient failures with bounded backoff; honor FloodWait; no blind retry ambiguous sends. Recheck rights/Premium, never strip emoji. Fair multi-client scheduling, bounded concurrency. Document error envelope, status codes, limits and examples in OpenAPI. No CONBOT business logic or webhooks in MVP.

## v1 additions (remediation, backward compatible)
- POST /v1/jobs optional `hold: true` (part of the idempotent request): targets are created `held` and are never dispatched until released. A `due_at` in the past is accepted and delivered as soon as possible (late delivery, never dropped).
- Target error codes (final remediation): `media_invalid` (Telegram refused the media itself, e.g. a photo; permanent, not retried), `upload_failed`/`upload_timeout` (confirmed no-send, retried), `rpc_error` (other permanent refusal). `error_message` may carry a safe stage + RPC class detail such as `(dispatch:PhotoExtInvalidError)`; never content or credentials.
- POST /v1/jobs/{id}/release `{"cancel_targets": [...]}`: authorization boundary; atomically cancels the listed targets and makes the remaining held targets dispatchable (scheduled/queued by due_at). Idempotent; a repeated call only applies further cancellations. Response `{job, cancelled, released, not_cancellable}`.
- GET /v1/jobs?idempotency_key=K: authenticated reconciliation; returns the client's job created with that key regardless of body (empty if none).
- State `held` added; cancel accepts held targets. Attempt log entries carry `stage` (`prepare` = upload, nothing published; `dispatch` = request that may publish).
- Classification: RPC -503 Timeout / server errors / connection loss at dispatch => `delivery_unknown` (never resent); Unauthorized/AuthKey => confirmed no-send, target held (`session_unavailable`) and sending pauses until the session is healthy; upload-stage failures => confirmed no-send bounded retry; posting-rights loss => `failed no_post_rights`. FloodWait => account-wide wait; SLOWMODE_WAIT => destination-specific durable throttle (`slow_mode`), other destinations and clients continue.
- Premium is re-verified before every custom-emoji publication (PREMIUM_RECHECK_SECONDS, default 0): unverifiable => `retry_wait premium_unverified` (held, not counted as an attempt), not Premium => `failed premium_unavailable`; never stripped.
- Sticker attributes `sticker_set_name` + `sticker_file_id` (Bot API file id, used only to identify the document) let Sender send the original set document to preserve set linkage; falls back to an upload when it cannot be resolved (live-verified only).
- Limits: SPOOL_MAX_TOTAL_MB optional global spool cap (413 quota_exceeded); interrupted uploads never create an asset.
