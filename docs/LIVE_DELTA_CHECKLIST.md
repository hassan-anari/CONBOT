# Owner-run final live delta checklist

Only behavior changed by the final live-acceptance remediation. Run on the existing native Windows installation
with the existing authorized session, after the upgrade steps in DEPLOYMENT.md §3a. Nothing here was verified
against real Telegram by automated tests (they use a Bot API mock and a Telethon network-boundary double).

## Startup
- [ ] Sender starts natively on Windows with NO local source patch (no fcntl error); second Sender on the same
      session/spool is refused with exit code 3; after Ctrl+C a new Sender starts.
- [ ] Existing session reused without login; `/v1/account/status` → `ready` and `premium_ready` true.
- [ ] `python -m conbot --check` prints Python/aiogram and "configuration ok"; Content Bot starts; no
      "does not support HELLO (RESP3)" warning.
- [ ] Existing destinations, Content Admins, assignments, packs, active UI pack, content, history and scheduled
      content are all still present after `alembic upgrade head`.

## Media (F01–F03)
- [ ] Normal Photo (sent as photo, not file) without caption → published as a Photo.
- [ ] Photo with formatted caption + links + Premium Emoji conversion → Photo, caption/entities identical to preview.
- [ ] PNG screenshot sent as photo → Photo.
- [ ] Same image sent as Document → still a Document (unchanged).
- [ ] Photo album (3 and 10 photos) → one Photo album, order and caption preserved, every message ID recorded.
- [ ] Mixed Photo + Video album → one album, each item keeps its type, video plays.
- [ ] Document album and audio album unchanged.
- [ ] Previously failed records (#15, #20) are NOT requeued automatically; resubmit as new content if wanted.
- [ ] If a photo still fails: job detail shows a stage + RPC class (e.g. `dispatch:...`); report it.
- [ ] Remaining unverified types if not yet done: video, animation, audio, voice, video note, sticker.

## State and commands (S01–S05)
- [ ] Five consecutive content submissions (Review Required and Fast Forward, immediate and scheduled) with no
      /cancel in between; each one gets its response.
- [ ] Sending content without pressing «محتوای جدید» (and during preview/time steps) gets a hint, not silence.
- [ ] `/start` and `/cancel` during: waiting for content, pack choice, preview, Jalali date/time entry, album
      upload, reject reason, destination/admin/pack registration, pack builder link/title/name steps.
- [ ] After `/cancel`, old preview/pack/time buttons answer as no longer valid; already submitted and scheduled
      content is unaffected.
- [ ] Telegram command menu shows only `/start` and `/cancel` with the Persian descriptions.

## UI (U01–U10)
- [ ] Main Admin home: persistent Reply Keyboard with the seven sections, short Persian introduction.
- [ ] Content Admin home: four-section Reply Keyboard and guidance; no destination information anywhere.
- [ ] Internal pages still use Inline Keyboards; no inline copy of the home menu.
- [ ] Colors: navigation default; selected items highlighted; approve/confirm green; reject/delete/cancel red.
- [ ] Premium Emoji icons on Reply and Inline buttons and in system message titles/lines; replacing the UI pack
      updates both; content previews/publications never get UI icons.
- [ ] Destination detail shows the title once.
- [ ] Record per client (desktop/Android/iOS) whether Reply Keyboard custom emoji icons render (Telegram
      decides; ordinary emoji fallback otherwise).

## Pack builder (F04/U10)
- [ ] Create New Pack → paste two pack links on separate lines → both accepted; add a third later.
- [ ] Invalid link, missing pack, regular sticker set, duplicate link, Adaptive+Non-Adaptive mix → explained.
- [ ] Select emoji by tapping the actual custom emoji buttons; selection kept across pages and sources.
- [ ] Create → real pack created and verified; ONLY the new pack appears in «پک‌های ایموجی» (no source packs).
- [ ] Cancel a builder midway → nothing registered.

## Final owner polish (after `442a141`)
- [ ] Pack builder: create a pack with the active UI pack → result card shows (no `KeyError`), pack registered once.
- [ ] Destination, Content Admin and pack lists: Active/Inactive/Archive filters all look identical (no blue, no
      bullet); the heading names the shown filter. Assignment toggles and emoji selection still highlight selections.
- [ ] Add destination → preview icons (heading, label, title, type, ID, bot/Sender rights) come from the active UI
      pack; one status icon per right.
- [ ] Label step: typed label, «استفاده از عنوان اصلی», «تغییر برچسب», invalid (empty / > 64), `/cancel` and `/start`
      during the step; confirm → destination listed under the chosen label; the channel's own title is unchanged.
