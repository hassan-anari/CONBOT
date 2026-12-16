> Final live delta acceptance for the latest remediation: see **docs/LIVE_DELTA_CHECKLIST.md** (only changed behavior).

# Owner-operated live Telegram acceptance checklist

Automated CI uses fake Telegram transports only; **none of the items below has been verified
against real Telegram by the implementation.** Run this checklist locally with real credentials
before any production-readiness claim. Record commit SHA, date, operator and result per item.

Record: commit `__________` · date `__________` · operator `__________`

## 0. Setup (live gate prerequisites)
- [ ] New bot created by the Premium account; Premium account pressed /start in the bot.
- [ ] `content_bot/.env`: token, `MAIN_ADMIN_TELEGRAM_IDS` (≥ 2 people), `PREMIUM_PACK_OWNER_TELEGRAM_ID`,
      `SENDER_API_URL=http://127.0.0.1:8080`, `SENDER_API_KEY`.
- [ ] `sender_service/.env`: API ID/hash, existing session path, `EXPECTED_SENDER_TELEGRAM_ID`,
      `SENDER_CLIENTS`. Old processes using the session are stopped.
- [ ] `alembic upgrade head` in both services; Redis running; both services started.
- [ ] Sender `/v1/account/status` → ready + premium_ready. Bot "وضعیت سیستم" shows all healthy.
- [ ] Test channel(s)/group(s) created; bot AND Premium account are admins with post rights.

## A01 Access
- [ ] Each Main Admin gets the admin menu; a stranger gets only "این ربات خصوصی است." (no buttons).
- [ ] Register a content admin; deactivate → they lose the menu; activate → menu returns; archive (confirm).
- [ ] Press an old/forged button (e.g. after archive) → neutral "no longer valid" answer.
- [ ] Two Main Admins press Approve on the same review card within a second → exactly one wins.

## A02 Destinations
- [ ] Register by `-100…` ID and by @username; preview shows title/type/avatar and both rights.
- [ ] Bot without post right → rejected; Sender account without post right → rejected; duplicate → rejected;
      a private user chat → rejected.
- [ ] Assign one destination to two content admins and two destinations to one admin.
- [ ] Content admin never sees destination names/IDs/counts/errors anywhere.

## A03 Packs
- [ ] Register a real custom emoji pack link; samples render as real custom emoji.
- [ ] Builder (revised, see LIVE_DELTA_CHECKLIST.md): two Non-Adaptive source pack LINKS, direct custom emoji
      selection buttons, paging, selected count, duplicate
      Unicode conflict resolution, title/short name, confirmation → real pack created under the
      Premium owner; link `https://t.me/addemoji/<name>_by_<bot>` opens; mapping verified.
- [ ] Builder blocks Adaptive + Non-Adaptive mixing. Interrupt creation (stop bot mid-way), restart,
      press Retry → pack completes without duplicates.

## A04 UI pack
- [ ] Content admin sending `/set-new-botui-emoji-pack` gets nothing.
- [ ] Main Admin private chat: send a valid link → preview → confirm → menus show the new icons
      (Reply Keyboard and message icons) immediately; invalid link → old pack stays; "بازگشت به پیش‌فرض" → the default UI pack (NewsEmoji); restart keeps choice.
- [ ] Semantic button colors (navigation default; selection primary; confirm success; reject/cancel danger)
      render on current clients; text readable without color.
- [ ] Content conversion packs unchanged by UI pack changes.

## A05 Text fidelity
- [ ] Text with bold/italic/links/spoiler/code/blockquote, surrogate pairs (𝐀, 👋🏽, ZWJ families),
      existing custom emoji and unmatched emoji: preview == published message, byte-for-byte visually.
- [ ] Same with "بدون تبدیل".

## A06 Media matrix
- [ ] Photo, video, document, audio, voice, animation (GIF), sticker, video note, albums
      (photo+video, documents, audio) with captions/entities, order preserved, spoilers.
- [ ] Unsupported (poll, location, contact, dice) → explicit rejection. File > 20 MB → explicit rejection.

## A07 Modes / targets
- [ ] Fast Forward: no review, scheduled time respected. Review Required: cards to all Main Admins.
- [ ] Mode change after draft creation does not affect that draft.
- [ ] Reject requires a reason; author revises; revision 2 reviewed; old card cannot approve.
- [ ] Assignment added after submission does not receive that content; assignment removed (or
      destination deactivated) before send → that destination does not receive it.
- [ ] Author with no active destination → neutral message; Main Admins alerted.

## A08 Time
- [ ] Jalali input incl. leap day (e.g. 1403/12/30), invalid day (1404/12/30) and past time rejected.
- [ ] Message publishes at the Tehran time shown. Approve after the requested time → author must choose
      immediate/new time. Stop Sender across a due time, start it again → publishes once.

## A09 Services
- [ ] Two Sender clients (second API key): each sees only its own jobs; idempotent replay returns same job.

## A10 Failures
- [ ] Kill Sender (`kill -9`) during a large album send → after restart the target is
      `delivery_unknown` (if dispatched) and is NOT resent; others continue.
- [ ] Trigger FloodWait (many targets) → delivery waits and resumes; nothing duplicated.
- [ ] Remove the Sender account's post right mid-run → that target fails `no_post_rights`.
- [ ] (If possible) Premium expiry → payloads with custom emoji fail `premium_unavailable`, not stripped.

## A11 Cancellation
- [ ] Silent cancel of: pending review, scheduled, queued, partially delivered job. Author receives
      nothing and still sees a neutral status; published messages are not deleted; audit row exists.

## A12 Tracking
- [ ] "کارهای جاری"/"تاریخچه ارسال" show per-destination outcomes and message IDs incl. all album
      members; archived destinations keep their history.

## A13 Ops
- [ ] `git status` shows no `.env`, `*.session`, `*.db`; logs contain no token/API hash/API key.
- [ ] Invalid/unauthorized session → Sender reports it and sends nothing (no login prompt).
- [ ] `SENDER_API_URL` pointing to an HTTPS reverse proxy works without code change (optional).

## Remediation live items (fakes do not prove these)
- [ ] Session reuse after the remediation build (no login prompt); `/v1/account/status` ready + premium_ready.
- [ ] Deactivate a Content Admin with a scheduled job and a partially delivered job → no further publication;
      published messages remain; reactivation does not restore.
- [ ] Remove an assignment while an immediate job is being handed off → the revoked destination receives nothing.
- [ ] Remove an assignment (and, separately, deactivate a destination) for a released job scheduled a few minutes
      ahead → at due time the revoked destination receives nothing; job detail shows the target cancelled at Sender.
- [ ] Stop Sender across a scheduled time, restart → published once, late; job detail shows original time and delay.
- [ ] Real album timing: send albums of 2, 5 and 10 items, plus a slow upload; preview count matches; resend a
      late part after submission → explicit "not added" notice.
- [ ] Custom emoji preview vs publication fidelity incl. ZWJ families, flags, skin tones, keycaps.
- [ ] Sticker sent from a known set → published sticker keeps its set link (tap opens the set); otherwise record.
- [ ] Slow mode enabled on a test group → only that destination waits; other destinations publish.
- [ ] Remove posting rights mid-run → `no_post_rights`, Main Admins alerted.
- [ ] (If possible) Premium loss right before a custom-emoji publication → `premium_unavailable`, not stripped;
      Main Admins alerted.
- [ ] Button colors and custom emoji icons render; UI pack replacement and fallback (default UI pack).
- [ ] Message ID mapping for every album member; reconnect after network loss resumes delivery.
- [ ] Cloud: file > 20 MB → explicit cloud-limit rejection. Local Bot API large files: separate, non-blocking.

Sign-off: all items passed ☐ — production readiness may be claimed only after this.
