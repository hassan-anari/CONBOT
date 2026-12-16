# CONBOT — Product Specification
Approved MVP baseline. No scope expansion without owner approval.

## Roles
Multiple equal Main Admins configured by MAIN_ADMIN_TELEGRAM_IDS. They manage packs, destinations, content admins, review and current jobs; never compose or schedule new content. Content admins are registered by Telegram ID/name following SIGBOT active/inactive/archived lifecycle. Closed access: no public registration or functional menus for unknown users. Authorize every operation and callback. Audit administrative actions. Content admins never see destination names, IDs, links, counts, assignments or per-target errors.

## Administration
Register destinations in bot UI: normalize chat ID, inspect title/type/avatar if available, verify both bot and Sender admin/posting rights, preview and confirm. Reject duplicates and private user chats. Internal labels, active/inactive/archive, pagination, many-to-many assignments. No hardcoded destinations or test sends. Each content admin has one mode REVIEW_REQUIRED or FAST_FORWARD, frozen at draft creation. Changes affect new content only. Freeze all active assigned targets at final submission; no manual destination selection by author or reviewer. New assignments never expand old jobs; revocation/deactivation stops unsent deliveries. No eligible target: neutral feedback and admin alert.

## Packs
Register multiple actual Telegram custom emoji packs by link; validate, preview, list, rename internal label, activate/deactivate/remove registry entries, configure default. Preserve history. Builder selects multiple source packs, pages actual emoji samples with numbered toggle controls, preserves selection, resolves duplicate Unicode mappings explicitly, previews and confirms name/title. Block mixing Adaptive and Non-Adaptive at every stage. Create real Telegram pack through Bot API under configured Premium account owner ID; verify result and register link automatically. Respect Telegram limits and artwork permissions. Safe retry, no silent substitution.

## Content
Support text, photos, videos, documents, audio, voice, animations, stickers, video notes, albums and other reproducible Telegram message types. Explicitly reject non-reproducible types; never silently degrade. Preserve media order, captions, formatting and UTF-16 entities. Persist original and final payload/media. Author selects pack with samples or no conversion; preserve unmatched emoji and existing custom emoji. Exact preview, edit/change pack/abandon, then immediate or scheduled (Jalali date, Tehran time, validated UTC conversion). No destination selection.
Review mode sends exact revision, author and schedule to all Main Admins. First atomic valid decision wins. Reject requires reason; return to author and repeat revision cycle. Stale callbacks cannot approve. Fast Forward automatically bypasses review, not scheduling. Late approval after due time requires author to choose new time or immediate; never auto-send expired schedule. Hand off approved/bypassed immutable payload and targets to Sender. Neutral acceptance acknowledgment, not delivery guarantee.
Main Admin views current/review/scheduled jobs and outcomes, can silently cancel unsent portions including pending review. No notification or cancellation disclosure to author; no deletion of already published messages. Internal audit remains.

## Tracking
Persist content/revision IDs, original/final text/entities/media, author, pack, mode, target snapshot, reviewer/reason, timestamps, source/preview/review chat and message IDs, Sender job ID, actual destination chat/message IDs including every album member, attempts/errors/outcomes. Separate content and delivery records. Restart-safe handoff, retry confirmed unsent targets only; no blind retry ambiguous delivery. No ordinary emoji fallback if Premium unavailable.

## Exclusions
AI, analytics dashboards/metric collection, public access, web/Mini App, editing/deleting/republishing published messages, multiple sender accounts, remote domain/TLS deployment, trading logic. Tracking infrastructure only.

## Remediation clarifications
Deactivating or archiving a Content Admin silently cancels all of their unsent publications at every stage (before approval, after approval, before/during handoff, after Sender acceptance, scheduled, partially delivered); reactivation does not restore them. Infrastructure outages never expire approved content: it is delivered late with its original schedule recorded, unless cancelled/revoked; Main Admins see delayed publications and can cancel unsent portions. Late approval (approved after the requested time) still requires the author's new choice. Album parts arriving late extend an unsubmitted draft (new preview required) or are reported to the author after submission. Author-facing behavior depends only on the author-visible lifecycle; silent cancellation is never observable.
