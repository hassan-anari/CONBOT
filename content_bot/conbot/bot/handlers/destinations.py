"""Main Admin: destination registration via bot UI (ID -> inspect bot+Sender -> preview -> confirm -> assign)."""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from conbot.bot import texts
from conbot.bot.cb import AssignCb, DestCb, Nav
from conbot.bot.filters import MainAdminOnly
from conbot.bot.handlers.admin_management import error_text, filter_row
from conbot.bot.menus import back_home_row, pager_row, register_main_admin_entry
from conbot.bot.middlewares import respond
from conbot.bot.states import DestReg
from conbot.bot.ui import DANGER, PRIMARY, SUCCESS, button, icon_html, icons, markup
from conbot.errors import DomainError
from conbot.formatting import copy_id, fa, h
from conbot.models import DEST_ACTIVE, DEST_ARCHIVED, DEST_INACTIVE
from conbot.services.access import Actor
from conbot.services.destinations import Inspection, normalize_chat_ref

router = Router(name="destinations")
router.message.filter(MainAdminOnly())
router.callback_query.filter(MainAdminOnly())

async def _menu(message, app, actor, state) -> None:
    await show_list(message, app)


register_main_admin_entry(10, "destinations", texts.BTN_DESTINATIONS, "destinations", _menu)


def _rights(is_admin: bool, can_post: bool, error: str | None = None) -> str:
    if error:
        return texts.RIGHT_UNKNOWN
    if can_post:
        return texts.RIGHT_OK
    return texts.RIGHT_ADMIN_NO_POST if is_admin else texts.RIGHT_NONE


def preview_text(i: Inspection) -> str:
    return texts.DEST_PREVIEW.format(title=h(i.title), type=texts.CHAT_TYPE_LABELS.get(i.chat_type, i.chat_type),
                                     chat_id=copy_id(i.chat_id), bot=_rights(i.bot_is_admin, i.bot_can_post),
                                     sender=_rights(i.sender_is_admin, i.sender_can_post, i.sender_error))


async def show_list(event, app, f: str = "a", page: int = 1) -> None:
    result = app.destinations.list(f, page)
    rows = [[button(app.theme, item.label, DestCb(a="v", id=item.id, f=f, p=result.page).pack())] for item in result.items]
    body = texts.DESTS_TITLE.format(filter=texts.FILTER_LABELS.get(f, ""))
    if not result.items:
        body += "\n" + texts.EMPTY_LIST
    body += "\n" + fa(texts.PAGE.format(page=result.page, pages=result.pages))
    rows.append(filter_row(app, lambda code: DestCb(a="l", f=code).pack(), f))
    rows.append(pager_row(app, lambda p: DestCb(a="l", f=f, p=p).pack(), result.page, result.pages))
    rows.append([button(app.theme, texts.BTN_ADD_DEST, DestCb(a="new").pack(), icon="add", style=PRIMARY)])
    rows.append(back_home_row(app))
    await respond(event, body, markup(rows))


async def show_destination(event, app, destination_id: int, note: str | None = None, f: str = "a", p: int = 1) -> None:
    v = app.destinations.get(destination_id)
    # U08: one coherent detail card; the internal label is shown only when it differs from the title.
    ic = icons(app)
    label_line = "" if v.label == v.title else texts.DEST_LABEL_LINE.format(label=h(v.label), **ic)
    body = texts.DEST_VIEW.format(label_line=label_line, title=h(v.title),
                                  type=texts.CHAT_TYPE_LABELS.get(v.chat_type, ""), chat_id=copy_id(v.chat_id),
                                  status=texts.STATUS_LABELS[v.status], count=fa(v.admin_count), **ic,
                                  status_icon=icon_html(app.theme, "on" if v.status == DEST_ACTIVE else "off"))
    if note:
        body = f"{note}\n\n{body}"
    rows = []
    if v.status != DEST_ARCHIVED:
        if v.status == DEST_ACTIVE:
            rows.append([button(app.theme, texts.BTN_DEACTIVATE, DestCb(a="st", id=v.id, f="i").pack(), icon="off")])
        else:
            rows.append([button(app.theme, texts.BTN_ACTIVATE, DestCb(a="st", id=v.id, f="a").pack(), icon="on",
                                style=SUCCESS)])
        rows.append([button(app.theme, texts.BTN_ASSIGN_ADMINS, AssignCb(a="dst", d=v.id, o="d").pack(), icon="admins",
                            )])
        rows.append([button(app.theme, texts.BTN_RENAME, DestCb(a="rn", id=v.id).pack(), icon="edit"),
                     button(app.theme, texts.BTN_REVERIFY, DestCb(a="rv", id=v.id).pack(), icon="refresh")])
        rows.append([button(app.theme, texts.BTN_ARCHIVE, DestCb(a="ar", id=v.id).pack(), icon="archive", style=DANGER)])
    rows.append([button(app.theme, texts.BTN_BACK, DestCb(a="l", f=f, p=p).pack(), icon="back")])
    await respond(event, body, markup(rows))


@router.callback_query(DestCb.filter(F.a == "l"))
async def list_destinations(callback: CallbackQuery, callback_data: DestCb, app, state: FSMContext) -> None:
    await state.clear()
    await callback.answer()
    await show_list(callback, app, callback_data.f if callback_data.f in texts.FILTER_LABELS else "a", callback_data.p)


@router.callback_query(DestCb.filter(F.a == "v"))
async def view_destination(callback: CallbackQuery, callback_data: DestCb, app) -> None:
    await callback.answer()
    try:
        await show_destination(callback, app, callback_data.id, f=callback_data.f, p=callback_data.p)
    except DomainError as exc:
        await respond(callback, error_text(exc), markup([back_home_row(app)]))


@router.callback_query(DestCb.filter(F.a == "new"))
async def new_destination(callback: CallbackQuery, app, state: FSMContext) -> None:
    await state.set_state(DestReg.waiting_chat)
    await callback.answer()
    await respond(callback, texts.DEST_ASK_CHAT, markup([[button(app.theme, texts.BTN_CANCEL, Nav(to="cancel").pack(),
                                                                icon="cancel", style=DANGER)]]))


@router.message(DestReg.waiting_chat)
async def chat_received(message: Message, bot: Bot, app, state: FSMContext) -> None:
    try:
        ref = normalize_chat_ref(message.text or "")
        await message.answer(texts.DEST_INSPECTING)
        inspection = await app.destinations.inspect(bot, app.sender, ref)
        if app.destinations.is_registered(inspection.chat_id):
            raise DomainError("duplicate_destination")
    except DomainError as exc:
        await message.answer(error_text(exc))
        return
    await state.update_data(inspection=inspection.to_dict())
    await state.set_state(DestReg.preview)
    rows = []
    if inspection.usable:
        rows.append([button(app.theme, texts.BTN_CONFIRM, DestCb(a="ok").pack(), icon="confirm", style=SUCCESS)])
    rows.append([button(app.theme, texts.BTN_CANCEL, Nav(to="cancel").pack(), icon="cancel", style=DANGER)])
    body = preview_text(inspection)
    if not inspection.usable:
        body += "\n\n" + texts.ERRORS["insufficient_rights"]
    if inspection.photo_file_id:
        try:
            await message.answer_photo(inspection.photo_file_id, caption=body, reply_markup=markup(rows))
            return
        except Exception:
            pass
    await message.answer(body, reply_markup=markup(rows))


@router.callback_query(DestReg.preview, DestCb.filter(F.a == "ok"))
async def confirm_destination(callback: CallbackQuery, actor: Actor, app, state: FSMContext) -> None:
    data = await state.get_data()
    raw = data.get("inspection")
    if not raw:
        await callback.answer(texts.STALE)
        return
    try:
        view = app.destinations.register(actor.telegram_user_id, Inspection(**raw))
    except DomainError as exc:
        await state.clear()
        await callback.answer(error_text(exc))
        return
    await state.clear()
    await callback.answer(texts.DONE)
    if callback.message is not None:
        await callback.message.answer(texts.DEST_CREATED)
    from conbot.bot.handlers.admin_management import show_assign_for_destination

    if callback.message is not None:
        await show_assign_for_destination(callback.message, app, view.id)


@router.callback_query(DestCb.filter(F.a == "ok"))
async def stale_confirm(callback: CallbackQuery) -> None:
    await callback.answer(texts.STALE)


@router.callback_query(DestCb.filter(F.a == "st"))
async def set_status(callback: CallbackQuery, callback_data: DestCb, actor: Actor, app) -> None:
    target = {"a": DEST_ACTIVE, "i": DEST_INACTIVE}.get(callback_data.f)
    if target is None:
        await callback.answer(texts.STALE)
        return
    try:
        app.destinations.set_status(actor.telegram_user_id, callback_data.id, target)
    except DomainError as exc:
        await callback.answer(error_text(exc))
        return
    await callback.answer(texts.DONE)
    await show_destination(callback, app, callback_data.id)


@router.callback_query(DestCb.filter(F.a == "ar"))
async def archive_request(callback: CallbackQuery, callback_data: DestCb, app) -> None:
    await callback.answer()
    await respond(callback, texts.ARCHIVE_CONFIRM, markup([[
        button(app.theme, texts.BTN_ARCHIVE, DestCb(a="ary", id=callback_data.id).pack(), icon="archive", style=DANGER),
        button(app.theme, texts.BTN_CANCEL, DestCb(a="v", id=callback_data.id).pack(), icon="back")]]))


@router.callback_query(DestCb.filter(F.a == "ary"))
async def archive_confirm(callback: CallbackQuery, callback_data: DestCb, actor: Actor, app) -> None:
    try:
        app.destinations.set_status(actor.telegram_user_id, callback_data.id, DEST_ARCHIVED)
    except DomainError as exc:
        await callback.answer(error_text(exc))
        return
    await callback.answer(texts.DONE)
    await show_destination(callback, app, callback_data.id)


@router.callback_query(DestCb.filter(F.a == "rn"))
async def rename_request(callback: CallbackQuery, callback_data: DestCb, app, state: FSMContext) -> None:
    await state.set_state(DestReg.renaming)
    await state.update_data(destination_id=callback_data.id)
    await callback.answer()
    await respond(callback, texts.DEST_ASK_LABEL, markup([[button(app.theme, texts.BTN_CANCEL, Nav(to="cancel").pack(),
                                                                 icon="cancel", style=DANGER)]]))


@router.message(DestReg.renaming)
async def rename_received(message: Message, actor: Actor, app, state: FSMContext) -> None:
    data = await state.get_data()
    try:
        view = app.destinations.rename(actor.telegram_user_id, int(data["destination_id"]), message.text or "")
    except DomainError as exc:
        await message.answer(error_text(exc))
        return
    await state.clear()
    await show_destination(message, app, view.id, note=texts.DONE)


@router.callback_query(DestCb.filter(F.a == "rv"))
async def reverify(callback: CallbackQuery, callback_data: DestCb, bot: Bot, actor: Actor, app) -> None:
    await callback.answer(texts.DEST_INSPECTING)
    try:
        current = app.destinations.get(callback_data.id)
        inspection = await app.destinations.inspect(bot, app.sender, current.chat_id)
        app.destinations.reverify(actor.telegram_user_id, callback_data.id, inspection)
    except DomainError as exc:
        await respond(callback, error_text(exc), markup([back_home_row(app)]))
        return
    note = texts.DEST_REVERIFIED + "\n" + preview_text(inspection)
    await show_destination(callback, app, callback_data.id, note=note)
