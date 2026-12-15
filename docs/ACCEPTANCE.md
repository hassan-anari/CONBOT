# Acceptance
Automated CI without real credentials; separate owner-run live E2E. Report exact commit, commands, results, failures and untested cases. Mocks are not live verification.
A01 Multi Main Admin, closed access, active/inactive/archive, forged/stale callbacks denied, concurrent review first valid decision wins.
A02 Destination UI registration, canonical ID, preview/confirm, duplicate/insufficient bot or Sender rights rejected, many-to-many assignment, no author destination leakage.
A03 Real pack registration, homogeneous selection, mixed blocked, mapping conflicts, actual pack under configured owner, verified link/mappings, safe retry.
A04 UI pack command restricted, preview/confirm, invalid preserves old, fallback/reset/restart, no content pack impact, button styles.
A05 Exact text/entity roundtrip UTF-16/surrogate pairs, formatting, existing custom emoji, unmatched emoji, no conversion, preview equals publication.
A06 Media matrix: text/photo/video/document/audio/voice/animation/sticker/video note/albums/other supported types; caption/entities/order/semantics, explicit unsupported rejection; document real limits.
A07 Mode snapshot, Fast Forward, rejection/revision, stale approval, target snapshot, no eligible target, new assignments do not expand old jobs, revocation stops unsent.
A08 Jalali leap/invalid/past date, Tehran UTC, due time, late approval new choice, restart across due time.
A09 Independent services, two clients, isolation, idempotency replay/conflict, media upload without shared filesystem, durable queue/results, fairness.
A10 Crash at handoff/send boundaries, FloodWait, partial delivery, confirmed no-send retry, ambiguous no blind resend, Premium expiry/lost rights, no downgrade.
A11 Silent cancellation pending review/scheduled/queued/partial, concurrent send/cancel, no deletion or author disclosure, audit.
A12 Tracking original/final revisions, actor/time, source/preview/review IDs, all destination IDs/outcomes, archive preserves history.
A13 ENV examples, migrations, no secrets/session in repo/logs/artifacts, reuse valid session without login, invalid fails safely, loopback and configurable remote URL.
Live gate: owner configures new Premium-owned bot token, API ID/hash, existing session path and admin/owner IDs locally. Register destinations via UI. Verify actual pack creation, premium preview/publication, media matrix, review/rejection, scheduling, cancellation and restart. No domain required. No production readiness claim until gates pass.
