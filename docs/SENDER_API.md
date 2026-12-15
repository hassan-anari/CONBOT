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
