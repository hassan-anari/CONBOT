"""Content Admin: compose -> pack samples / no conversion -> exact preview -> immediate or Jalali
schedule -> submit -> neutral acknowledgment. No destination data is ever shown."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from aiogram import Bot, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from conbot.bot import texts
from conbot.bot.cb import ContentCb, Nav
from conbot.bot.filters import ContentAdminOnly
from conbot.bot.menus import back_home_row, pager_row, register_content_admin_entry
from conbot.bot.middlewares import respond
from conbot.bot.states import Compose
from conbot.bot.ui import DANGER, PRIMARY, SUCCESS, button, empty, icon_html, icons, markup, titled
from conbot.emoji import samples_html
from conbot.errors import DomainError, StaleAction
from conbot.formatting import copy_id, fa, h, tehran_datetime
from conbot.jalali import (
    TEHRAN,
    JalaliError,
    gregorian_to_jalali,
    parse_jalali_date,
    parse_time,
    tehran_to_utc,
)
from conbot.models import C_APPROVED
from conbot.payload import extract_payload, ingest_media, send_payload
from conbot.services.access import Actor

LOGGER = logging.getLogger("conbot.content")
router = Router(name="content")
router.message.filter(ContentAdminOnly())
router.callback_query.filter(ContentAdminOnly())

async def _menu_new(message, app, actor, state) -> None:
    await start_compose(message, app, state)


def _menu_list(n: int):
    async def action(message, app, actor, state) -> None:
        await show_own_list(message, app, actor, n, 1)
    return action


register_content_admin_entry(10, "new_content", texts.BTN_NEW_CONTENT, "new_content", _menu_new)
register_content_admin_entry(20, "my_pending", texts.BTN_MY_PENDING, "pending", _menu_list(0))
register_content_admin_entry(30, "my_revision", texts.BTN_MY_REVISION, "edit", _menu_list(1))
register_content_admin_entry(40, "my_accepted", texts.BTN_MY_ACCEPTED, "done", _menu_list(2))
LIST_CODES = {0: "p", 1: "r", 2: "a"}
LIST_ICONS = {"p": "pending", "r": "edit", "a": "done"}


def content_error(exc: Exception) -> str:
    if isinstance(exc, (DomainError, JalaliError)):
        return texts.ERRORS.get(exc.code, texts.TEMPORARY_ERROR)
    return texts.TEMPORARY_ERROR


# ---- start / compose ---------------------------------------------------------------------------
def _cancel_markup(app):
    return markup([[button(app.theme, texts.BTN_CANCEL, Nav(to="cancel").pack(), icon="cancel", style=DANGER)]])


async def start_compose(event, app, state: FSMContext) -> None:
    """Enter the content creation workflow (the caller has already reset any previous interaction)."""
    await state.clear()
    await state.set_state(Compose.waiting_content)
    await respond(event, texts.COMPOSE_ASK, _cancel_markup(app))


async def owns(state: FSMContext, content_id: int) -> bool:
    """S01/S02 stale-callback guard: a compose callback acts only on the draft of the CURRENT workflow, so an
    old preview/pack/time button can never pull the user out of a newer workflow."""
    data = await state.get_data()
    return bool(data.get("content_id")) and int(data["content_id"]) == int(content_id)


@router.callback_query(ContentCb.filter(F.a == "new"))
async def new_content(callback: CallbackQuery, actor: Actor, app, state: FSMContext) -> None:
    from conbot.bot.handlers.common import reset_workflow

    await reset_workflow(app, actor, state)
    await callback.answer()
    await start_compose(callback, app, state)


@router.message(F.media_group_id)
async def album_component(message: Message, bot: Bot, actor: Actor, app, state: FSMContext) -> None:
    """Album parts: persisted durably one by one (SQLite), assembled after a quiet period (see
    conbot.services.albums). Parts of an album already being collected are accepted in any FSM state."""
    current = await state.get_state()
    known = app.albums.find(message.chat.id, str(message.media_group_id)) is not None
    if not known and current != Compose.waiting_content.state:
        raise SkipHandler()
    data = await state.get_data() if current == Compose.waiting_content.state else {}
    try:
        _collection_id, component_id = await app.albums.record(
            message, actor, int(data["content_id"]) if data.get("content_id") else None)
    except DomainError as exc:
        await message.answer(content_error(exc))
        return
    if component_id is not None:
        await app.albums.download_component(bot, component_id)
    await asyncio.sleep(app.albums.quiet + 0.02)
    await app.albums.flush_due(bot)


@router.message(Compose.waiting_content)
async def content_received(message: Message, bot: Bot, actor: Actor, app, state: FSMContext) -> None:
    messages = [message]
    try:
        payload = extract_payload(messages)
        payload = await ingest_media(bot, payload, app.settings.media_path, app.settings)
    except DomainError as exc:
        await message.answer(content_error(exc))
        return
    data = await state.get_data()
    source_ids = sorted(m.message_id for m in messages)
    try:
        if data.get("content_id"):
            content_id = int(data["content_id"])
            revision_id = app.content.replace_draft_payload(actor.content_admin_id, content_id, payload,
                                                            message.chat.id, source_ids)
        else:
            content_id, revision_id = app.content.create_draft(actor.content_admin_id, payload, message.chat.id,
                                                               source_ids)
    except DomainError as exc:
        await state.clear()
        await message.answer(content_error(exc))
        return
    await state.update_data(content_id=content_id, revision_id=revision_id)
    await state.set_state(Compose.choosing_pack)
    await show_pack_choice(message, app, content_id, revision_id)


def pack_choice_view(app, content_id: int, revision_id: int, page: int = 1):
    packs = app.packs.active_for_selection()
    per_page = 6
    pages = max(1, (len(packs) + per_page - 1) // per_page)
    page = min(max(1, page), pages)
    chunk = packs[(page - 1) * per_page: page * per_page]
    lines = [f"{fa(i)}. {h(p.label)}\n{samples_html(app.packs.samples(p.id, 6))}"
             for i, p in enumerate(chunk, start=(page - 1) * per_page + 1)]
    rows = [[button(app.theme, fa(i), ContentCb(a="pk", id=content_id, r=revision_id, n=p.id).pack())
             for i, p in enumerate(chunk, start=(page - 1) * per_page + 1)]]
    rows.append(pager_row(app, lambda p: ContentCb(a="pl", id=content_id, r=revision_id, p=p).pack(), page, pages))
    rows.append([button(app.theme, texts.BTN_NO_CONVERSION, ContentCb(a="pk", id=content_id, r=revision_id, n=0).pack())])
    rows.append([button(app.theme, texts.BTN_ABANDON, ContentCb(a="ab", id=content_id).pack(), icon="cancel",
                        style=DANGER)])
    body = texts.PACK_CHOOSE.format(lines="\n\n".join(lines)) if packs else texts.PACK_CHOOSE_NONE
    return body, markup(rows)


async def show_pack_choice(event, app, content_id: int, revision_id: int, page: int = 1) -> None:
    body, keyboard = pack_choice_view(app, content_id, revision_id, page)
    await respond(event, body, keyboard)


@router.callback_query(ContentCb.filter(F.a == "pl"))
async def pack_page(callback: CallbackQuery, callback_data: ContentCb, app, state: FSMContext) -> None:
    if not await owns(state, callback_data.id):
        await callback.answer(texts.STALE)
        return
    await callback.answer()
    await show_pack_choice(callback, app, callback_data.id, callback_data.r, callback_data.p)


@router.callback_query(ContentCb.filter(F.a.in_({"pk"})))
async def pack_chosen(callback: CallbackQuery, callback_data: ContentCb, bot: Bot, actor: Actor, app,
                      state: FSMContext) -> None:
    if not await owns(state, callback_data.id):
        await callback.answer(texts.STALE)
        return
    try:
        final = app.content.set_pack(actor.content_admin_id, callback_data.id, callback_data.r,
                                     callback_data.n or None)
    except (DomainError, StaleAction) as exc:
        await callback.answer(content_error(exc))
        return
    await callback.answer()
    chat_id = callback.from_user.id
    try:
        ids = await send_payload(bot, chat_id, final)
    except TelegramAPIError:
        LOGGER.warning("preview rendering failed content=%s", callback_data.id)
        await bot.send_message(chat_id, texts.ERRORS["preview_failed"],
                               reply_markup=markup([[button(app.theme, texts.BTN_CHANGE_PACK,
                                                            ContentCb(a="cp", id=callback_data.id, r=callback_data.r).pack(),
                                                            icon="packs")]]))
        return
    app.content.set_preview(callback_data.r, chat_id, ids)
    await state.update_data(content_id=callback_data.id, revision_id=callback_data.r)
    await state.set_state(Compose.previewing)
    label = texts.CONVERSION_NONE
    if callback_data.n:
        label = texts.CONVERSION_PACK.format(label=h(app.packs.get(callback_data.n).label))
    c, r = callback_data.id, callback_data.r
    await bot.send_message(chat_id, texts.PREVIEW_TITLE.format(conversion=label), reply_markup=markup([
        [button(app.theme, texts.BTN_CONFIRM, ContentCb(a="ok", id=c, r=r).pack(), icon="confirm", style=SUCCESS)],
        [button(app.theme, texts.BTN_EDIT_CONTENT, ContentCb(a="ed", id=c, r=r).pack(), icon="edit"),
         button(app.theme, texts.BTN_CHANGE_PACK, ContentCb(a="cp", id=c, r=r).pack(), icon="packs")],
        [button(app.theme, texts.BTN_ABANDON, ContentCb(a="ab", id=c).pack(), icon="cancel", style=DANGER)]]))


@router.callback_query(ContentCb.filter(F.a == "cp"))
async def change_pack(callback: CallbackQuery, callback_data: ContentCb, app, state: FSMContext) -> None:
    if not await owns(state, callback_data.id):
        await callback.answer(texts.STALE)
        return
    await callback.answer()
    await state.set_state(Compose.choosing_pack)
    await show_pack_choice(callback, app, callback_data.id, callback_data.r)


@router.callback_query(ContentCb.filter(F.a == "ed"))
async def edit_content(callback: CallbackQuery, callback_data: ContentCb, actor: Actor, app,
                       state: FSMContext) -> None:
    if not await owns(state, callback_data.id):
        await callback.answer(texts.STALE)
        return
    try:
        editable = app.content.can_edit(actor.content_admin_id, callback_data.id)
    except DomainError:
        editable = False
    if not editable:  # decided on the author-visible lifecycle only (no cancellation oracle)
        await callback.answer(texts.STALE)
        return
    await callback.answer()
    await state.set_state(Compose.waiting_content)
    await state.update_data(content_id=callback_data.id)
    await respond(callback, texts.COMPOSE_ASK, _cancel_markup(app))


@router.callback_query(ContentCb.filter(F.a == "ab"))
async def abandon(callback: CallbackQuery, callback_data: ContentCb, actor: Actor, app, state: FSMContext) -> None:
    if not await owns(state, callback_data.id):
        await callback.answer(texts.STALE)
        return
    from conbot.bot.handlers.common import reset_workflow

    await reset_workflow(app, actor, state)
    await callback.answer(texts.ABANDONED)
    from conbot.bot.handlers.common import home_after

    await home_after(callback, app, actor, texts.ABANDONED)


# ---- time ----------------------------------------------------------------------------------------
def _time_keyboard(app, c: int, r: int, *, new_time: bool = False):
    a_now, a_sch = ("nt0", "nt1") if new_time else ("now", "sch")
    return markup([[button(app.theme, texts.BTN_SEND_NOW, ContentCb(a=a_now, id=c, r=r).pack(), icon="now", style=PRIMARY),
                    button(app.theme, texts.BTN_SCHEDULE, ContentCb(a=a_sch, id=c, r=r).pack(), icon="schedule",
                           style=PRIMARY)],
                   [button(app.theme, texts.BTN_CANCEL, Nav(to="cancel").pack(), icon="cancel", style=DANGER)]])


@router.callback_query(Compose.previewing, ContentCb.filter(F.a == "ok"))
async def preview_confirmed(callback: CallbackQuery, callback_data: ContentCb, app, state: FSMContext) -> None:
    if not await owns(state, callback_data.id):
        await callback.answer(texts.STALE)
        return
    await callback.answer()
    await state.set_state(Compose.choosing_time)
    await respond(callback, texts.TIME_CHOOSE, _time_keyboard(app, callback_data.id, callback_data.r))


def _date_example() -> str:
    local = (datetime.now(timezone.utc) + timedelta(days=1)).astimezone(TEHRAN)
    jy, jm, jd = gregorian_to_jalali(local.year, local.month, local.day)
    return fa(f"{jy:04d}/{jm:02d}/{jd:02d}")


@router.callback_query(ContentCb.filter(F.a.in_({"sch", "nt1"})))
async def ask_date(callback: CallbackQuery, callback_data: ContentCb, actor: Actor, app, state: FSMContext) -> None:
    if callback_data.a == "sch" and not await owns(state, callback_data.id):
        await callback.answer(texts.STALE)
        return
    if callback_data.a == "nt1":  # late-approval new time: its own short interaction
        from conbot.bot.handlers.common import reset_workflow

        await reset_workflow(app, actor, state)
    await callback.answer()
    await state.set_state(Compose.waiting_date)
    await state.update_data(content_id=callback_data.id, revision_id=callback_data.r,
                            new_time=callback_data.a == "nt1")
    await respond(callback, texts.ASK_DATE.format(example=_date_example()))


@router.message(Compose.waiting_date)
async def date_received(message: Message, state: FSMContext) -> None:
    try:
        jdate = parse_jalali_date(message.text or "")
    except JalaliError as exc:
        await message.answer(content_error(exc))
        return
    await state.update_data(jdate=[jdate.year, jdate.month, jdate.day])
    await state.set_state(Compose.waiting_time)
    await message.answer(texts.ASK_TIME)


@router.message(Compose.waiting_time)
async def time_received(message: Message, app, state: FSMContext) -> None:
    from conbot.jalali import JalaliDate, validate_future

    data = await state.get_data()
    try:
        at = parse_time(message.text or "")
        due = validate_future(tehran_to_utc(JalaliDate(*data["jdate"]), at))
    except JalaliError as exc:
        await message.answer(content_error(exc))
        return
    await state.update_data(due_at=due.isoformat())
    await state.set_state(Compose.confirming)
    c, r = int(data["content_id"]), int(data["revision_id"])
    action = "ntc" if data.get("new_time") else "sub"
    await message.answer(texts.SCHEDULE_SUMMARY.format(when=tehran_datetime(due)), reply_markup=markup([
        [button(app.theme, texts.BTN_SUBMIT, ContentCb(a=action, id=c, r=r, n=1).pack(), icon="confirm", style=SUCCESS)],
        [button(app.theme, texts.BTN_CANCEL, Nav(to="cancel").pack(), icon="cancel", style=DANGER)]]))


@router.callback_query(ContentCb.filter(F.a == "now"))
async def immediate_chosen(callback: CallbackQuery, callback_data: ContentCb, app, state: FSMContext) -> None:
    if not await owns(state, callback_data.id):
        await callback.answer(texts.STALE)
        return
    await callback.answer()
    await state.set_state(Compose.confirming)
    await state.update_data(due_at=None)
    await respond(callback, texts.IMMEDIATE_SUMMARY, markup([
        [button(app.theme, texts.BTN_SUBMIT, ContentCb(a="sub", id=callback_data.id, r=callback_data.r, n=0).pack(),
                icon="confirm", style=SUCCESS)],
        [button(app.theme, texts.BTN_CANCEL, Nav(to="cancel").pack(), icon="cancel", style=DANGER)]]))


@router.callback_query(Compose.confirming, ContentCb.filter(F.a == "sub"))
async def submit(callback: CallbackQuery, callback_data: ContentCb, bot: Bot, actor: Actor, app,
                 state: FSMContext) -> None:
    if not await owns(state, callback_data.id):
        await callback.answer(texts.STALE)
        return
    data = await state.get_data()
    due = datetime.fromisoformat(data["due_at"]) if callback_data.n == 1 and data.get("due_at") else None
    kind = "scheduled" if callback_data.n == 1 else "immediate"
    try:
        app.content.set_schedule(actor.content_admin_id, callback_data.id, callback_data.r, kind, due)
        outcome = app.content.submit(actor.content_admin_id, callback_data.id, callback_data.r)
    except DomainError as exc:
        if exc.code == "no_eligible_target":
            await state.clear()
            await callback.answer()
            await respond(callback, texts.NO_TARGET_AUTHOR, markup([back_home_row(app)]))
            await alert_admins(bot, app, texts.NO_TARGET_ADMIN.format(name=h(actor.display_name or "")))
            return
        await callback.answer(content_error(exc))
        if exc.code == "past_time":
            await state.set_state(Compose.choosing_time)
            await respond(callback, texts.ERRORS["past_time"], _time_keyboard(app, callback_data.id, callback_data.r))
        return
    await state.clear()
    await callback.answer()
    next_rows = markup([[button(app.theme, texts.BTN_NEW_CONTENT, ContentCb(a="new").pack(), icon="new_content",
                                style=PRIMARY)], back_home_row(app)])
    if outcome == C_APPROVED:
        await respond(callback, f"{icon_html(app.theme, 'done')} {texts.SUBMITTED_ACCEPTED}", next_rows)
        return
    await respond(callback, f"{icon_html(app.theme, 'done')} {texts.SUBMITTED_REVIEW}", next_rows)
    view = app.content.get(callback_data.id)
    if view.status == "pending_review":
        from conbot.bot.handlers.review import send_review_cards

        await send_review_cards(bot, app, callback_data.id)


@router.callback_query(ContentCb.filter(F.a == "sub"))
async def stale_submit(callback: CallbackQuery) -> None:
    await callback.answer(texts.STALE)


async def alert_admins(bot: Bot, app, text: str) -> None:
    for admin_id in sorted(app.settings.main_admin_ids):
        try:
            await bot.send_message(admin_id, text)
        except TelegramAPIError:
            LOGGER.warning("could not alert a main admin")


# ---- late approval: new time -------------------------------------------------------------------
@router.callback_query(ContentCb.filter(F.a == "nt"))
async def new_time_menu(callback: CallbackQuery, callback_data: ContentCb, app) -> None:
    await callback.answer()
    await respond(callback, texts.AUTHOR_NEW_TIME.format(id=fa(callback_data.id)),
                  _time_keyboard(app, callback_data.id, 0, new_time=True))


@router.callback_query(ContentCb.filter(F.a.in_({"nt0", "ntc"})))
async def new_time_chosen(callback: CallbackQuery, callback_data: ContentCb, actor: Actor, app,
                          state: FSMContext) -> None:
    data = await state.get_data()
    kind = "scheduled" if callback_data.a == "ntc" else "immediate"
    due = datetime.fromisoformat(data["due_at"]) if kind == "scheduled" and data.get("due_at") else None
    try:
        app.content.choose_new_time(actor.content_admin_id, callback_data.id, kind, due)
    except (DomainError, StaleAction) as exc:
        await callback.answer(content_error(exc))
        return
    await state.clear()
    await callback.answer()
    await respond(callback, texts.SUBMITTED_ACCEPTED, markup([back_home_row(app)]))


# ---- revision after rejection ---------------------------------------------------------------------
@router.callback_query(ContentCb.filter(F.a == "rev"))
async def start_revision(callback: CallbackQuery, callback_data: ContentCb, actor: Actor, app,
                         state: FSMContext) -> None:
    try:
        view = app.content.get_for_author(actor.content_admin_id, callback_data.id)
    except DomainError as exc:
        await callback.answer(content_error(exc))
        return
    if view.author_status != "revision_required":
        await callback.answer(texts.STALE)
        return
    await callback.answer()
    from conbot.bot.handlers.common import reset_workflow

    await reset_workflow(app, actor, state)
    await state.set_state(Compose.waiting_content)
    await state.update_data(content_id=callback_data.id)
    await respond(callback, texts.COMPOSE_ASK, _cancel_markup(app))


# ---- own lists ----------------------------------------------------------------------------------
def _when(view) -> str:
    if view.schedule_kind == "scheduled" and view.due_at:
        return tehran_datetime(view.due_at)
    return texts.WHEN_IMMEDIATE


@router.callback_query(ContentCb.filter(F.a == "l"))
async def own_list(callback: CallbackQuery, callback_data: ContentCb, actor: Actor, app) -> None:
    await callback.answer()
    await show_own_list(callback, app, actor, callback_data.n, callback_data.p)


async def show_own_list(event, app, actor: Actor, n: int, page: int) -> None:
    code = LIST_CODES.get(n, "p")
    result = app.content.author_list(actor.content_admin_id, code, page)
    rows = [[button(app.theme, fa(texts.CONTENT_ITEM.format(id=v.id, rev=v.revision_number or 1,
                                                            status=texts.AUTHOR_STATUS.get(v.author_status, ""))),
                    ContentCb(a="v", id=v.id).pack())] for v in result.items]
    rows.append(pager_row(app, lambda p: ContentCb(a="l", n=n, p=p).pack(), result.page, result.pages))
    rows.append(back_home_row(app))
    body = titled(app.theme, LIST_ICONS[code], texts.LIST_TITLES[code])
    if not result.items:
        body += "\n" + empty(app)
    await respond(event, body, markup(rows))


@router.callback_query(ContentCb.filter(F.a == "v"))
async def own_view(callback: CallbackQuery, callback_data: ContentCb, actor: Actor, app) -> None:
    try:
        v = app.content.get_for_author(actor.content_admin_id, callback_data.id)
    except DomainError as exc:
        await callback.answer(content_error(exc))
        return
    await callback.answer()
    body = texts.CONTENT_DETAIL.format(id=fa(v.id), rev=fa(v.revision_number or 1),
                                       status=texts.AUTHOR_STATUS.get(v.author_status, ""), when=_when(v),
                                       **icons(app))
    rows = []
    if v.author_status == "revision_required":
        if v.reject_reason:
            body += "\n" + texts.AUTHOR_REJECTED.format(id=fa(v.id), reason=h(v.reject_reason))
        rows.append([button(app.theme, texts.BTN_REVISE, ContentCb(a="rev", id=v.id).pack(), icon="edit", style=PRIMARY)])
    if v.author_status == "awaiting_new_time":
        rows.append([button(app.theme, texts.BTN_NEW_TIME, ContentCb(a="nt", id=v.id).pack(), icon="schedule",
                            style=PRIMARY)])
    rows.append(back_home_row(app))
    await respond(callback, body, markup(rows))


__all__ = ["router", "alert_admins", "copy_id"]
