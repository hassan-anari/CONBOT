"""Main Admin: destination registration via bot UI (ID -> inspect bot+Sender -> preview -> confirm -> assign)."""
from __future__ import annotations

import secrets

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
from conbot.bot.ui import DANGER, PRIMARY, SUCCESS, button, empty, icon_html, icons, markup, notice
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


def _rights(app, is_admin: bool, can_post: bool, error: str | None = None) -> tuple[str, str]:
    """(status icon, text) for one access-rights line; exactly one icon per state."""
    if error:
        state, text = "unknown", texts.RIGHT_UNKNOWN
    elif can_post:
        state, text = "ok", texts.RIGHT_OK
    else:
        state, text = "fail", texts.RIGHT_ADMIN_NO_POST if is_admin else texts.RIGHT_NONE
    return icon_html(app.theme, texts.RIGHT_ICONS[state]), text


def preview_text(app, i: Inspection, label: str | None = None) -> str:
    ic = icons(app)
    bot_icon, bot_text = _rights(app, i.bot_is_admin, i.bot_can_post)
    sender_icon, sender_text = _rights(app, i.sender_is_admin, i.sender_can_post, i.sender_error)
    label_line = texts.DEST_PREVIEW_LABEL_LINE.format(label=h(label), **ic) if label is not None else ""
    return texts.DEST_PREVIEW.format(label_line=label_line, title=h(i.title),
                                     type=texts.CHAT_TYPE_LABELS.get(i.chat_type, h(i.chat_type)),
                                     chat_id=copy_id(i.chat_id), bot=bot_text, bot_icon=bot_icon,
                                     sender=sender_text, sender_icon=sender_icon, **ic)


async def show_list(event, app, f: str = "a", page: int = 1) -> None:
    result = app.destinations.list(f, page)
    rows = [[button(app.theme, item.label, DestCb(a="v", id=item.id, f=f, p=result.page).pack())] for item in result.items]
    body = texts.DESTS_TITLE.format(filter=texts.FILTER_LABELS.get(f, ""))
    if not result.items:
        body += "\n" + empty(app)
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
        await respond(callback, error_text(exc, app), markup([back_home_row(app)]))


def _cancel_row(app) -> list:
    return [button(app.theme, texts.BTN_CANCEL, Nav(to="cancel").pack(), icon="cancel", style=DANGER)]


@router.callback_query(DestCb.filter(F.a == "new"))
async def new_destination(callback: CallbackQuery, app, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(DestReg.waiting_chat)
    await callback.answer()
    await respond(callback, notice(app, "destinations", texts.DEST_ASK_CHAT), markup([_cancel_row(app)]))


def _label_markup(app, rid: int):
    return markup([[button(app.theme, texts.BTN_USE_TITLE, DestCb(a="lt", id=rid).pack(), icon="label")],
                   _cancel_row(app)])


@router.message(DestReg.waiting_chat)
async def chat_received(message: Message, bot: Bot, app, state: FSMContext) -> None:
    try:
        ref = normalize_chat_ref(message.text or "")
        await message.answer(notice(app, "search", texts.DEST_INSPECTING))
        inspection = await app.destinations.inspect(bot, app.sender, ref)
        if app.destinations.is_registered(inspection.chat_id):
            raise DomainError("duplicate_destination")
    except DomainError as exc:
        await message.answer(error_text(exc, app))
        return
    body = preview_text(app, inspection)
    if not inspection.usable:
        # Not eligible: show why, ask for nothing else (no label step, no confirm button).
        await state.clear()
        body += "\n\n" + notice(app, "warning", texts.ERRORS["insufficient_rights"])
        rows = markup([back_home_row(app)])
    else:
        # DELTA-04: eligible -> ask for the internal label; the inspection is kept for the rest of the flow.
        rid = secrets.randbelow(2_000_000_000) + 1
        await state.update_data(inspection=inspection.to_dict(), rid=rid, label=None)
        await state.set_state(DestReg.waiting_label)
        body += "\n\n" + notice(app, "label", texts.DEST_ASK_REG_LABEL)
        rows = _label_markup(app, rid)
    if inspection.photo_file_id:
        try:
            await message.answer_photo(inspection.photo_file_id, caption=body, reply_markup=rows)
            return
        except Exception:
            pass
    await message.answer(body, reply_markup=rows)


async def _final_preview(event, app, state: FSMContext, label: str) -> None:
    data = await state.get_data()
    inspection = Inspection(**data["inspection"])
    rid = int(data["rid"])
    await state.update_data(label=label)
    await state.set_state(DestReg.preview)
    await respond(event, preview_text(app, inspection, label), markup([
        [button(app.theme, texts.BTN_CONFIRM_REGISTER, DestCb(a="ok", id=rid).pack(), icon="confirm", style=SUCCESS)],
        [button(app.theme, texts.BTN_CHANGE_LABEL, DestCb(a="lb", id=rid).pack(), icon="edit")],
        _cancel_row(app)]))


async def _current(state: FSMContext, rid: int, *states) -> dict | None:
    """The registration data when ``rid`` belongs to the registration in progress (else stale)."""
    if await state.get_state() not in {st.state for st in states}:
        return None
    data = await state.get_data()
    return data if data.get("inspection") and int(data.get("rid") or 0) == rid else None


@router.message(DestReg.waiting_label)
async def label_received(message: Message, app, state: FSMContext) -> None:
    try:
        label = app.destinations.clean_label(message.text or "")
    except DomainError as exc:
        await message.answer(error_text(exc, app))
        return
    await _final_preview(message, app, state, label)


@router.callback_query(DestCb.filter(F.a == "lt"))
async def label_use_title(callback: CallbackQuery, callback_data: DestCb, app, state: FSMContext) -> None:
    data = await _current(state, callback_data.id, DestReg.waiting_label)
    if data is None:
        await callback.answer(texts.STALE)
        return
    await callback.answer()
    await _final_preview(callback, app, state, app.destinations.default_label(Inspection(**data["inspection"])))


@router.callback_query(DestCb.filter(F.a == "lb"))
async def label_change(callback: CallbackQuery, callback_data: DestCb, app, state: FSMContext) -> None:
    """Back to the label step without inspecting the destination again."""
    if await _current(state, callback_data.id, DestReg.preview) is None:
        await callback.answer(texts.STALE)
        return
    await state.set_state(DestReg.waiting_label)
    await callback.answer()
    await respond(callback, notice(app, "label", texts.DEST_ASK_REG_LABEL), _label_markup(app, callback_data.id))


@router.callback_query(DestCb.filter(F.a == "ok"))
async def confirm_destination(callback: CallbackQuery, callback_data: DestCb, actor: Actor, app,
                              state: FSMContext) -> None:
    data = await _current(state, callback_data.id, DestReg.preview)
    if data is None:
        await callback.answer(texts.STALE)  # stale, repeated or from an abandoned registration
        return
    await state.clear()  # before registering: a second tap can never register twice
    try:
        # Service re-checks posting rights, duplicates and the label rule at confirmation time.
        view = app.destinations.register(actor.telegram_user_id, Inspection(**data["inspection"]), data.get("label"))
    except DomainError as exc:
        await callback.answer()
        await respond(callback, error_text(exc, app), markup([back_home_row(app)]))
        return
    await callback.answer(texts.DONE)
    if callback.message is not None:
        await callback.message.answer(notice(app, "done", texts.DEST_CREATED))
    from conbot.bot.handlers.admin_management import show_assign_for_destination

    if callback.message is not None:
        await show_assign_for_destination(callback.message, app, view.id)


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
    await respond(callback, notice(app, "warning", texts.ARCHIVE_CONFIRM), markup([[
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
    await respond(callback, notice(app, "label", texts.DEST_ASK_LABEL), markup([_cancel_row(app)]))


@router.message(DestReg.renaming)
async def rename_received(message: Message, actor: Actor, app, state: FSMContext) -> None:
    data = await state.get_data()
    try:
        view = app.destinations.rename(actor.telegram_user_id, int(data["destination_id"]), message.text or "")
    except DomainError as exc:
        await message.answer(error_text(exc, app))
        return
    await state.clear()
    await show_destination(message, app, view.id, note=notice(app, "done", texts.DONE))


@router.callback_query(DestCb.filter(F.a == "rv"))
async def reverify(callback: CallbackQuery, callback_data: DestCb, bot: Bot, actor: Actor, app) -> None:
    await callback.answer(texts.DEST_INSPECTING)
    try:
        current = app.destinations.get(callback_data.id)
        inspection = await app.destinations.inspect(bot, app.sender, current.chat_id)
        app.destinations.reverify(actor.telegram_user_id, callback_data.id, inspection)
    except DomainError as exc:
        await respond(callback, error_text(exc, app), markup([back_home_row(app)]))
        return
    note = notice(app, "refresh", texts.DEST_REVERIFIED) + "\n" + preview_text(app, inspection)
    await show_destination(callback, app, callback_data.id, note=note)
