"""Main Admin: content admin registration, lifecycle, mode and destination assignments."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from conbot.bot import texts
from conbot.bot.cb import AdminCb, AssignCb, Nav
from conbot.bot.filters import MainAdminOnly
from conbot.bot.menus import back_home_row, pager_row, register_main_admin_entry
from conbot.bot.middlewares import respond
from conbot.bot.states import AdminReg
from conbot.bot.ui import DANGER, PRIMARY, SUCCESS, button, empty, icon_html, icons, markup, notice
from conbot.errors import DomainError
from conbot.formatting import copy_id, fa, h
from conbot.models import (
    ADMIN_ACTIVE,
    ADMIN_ARCHIVED,
    ADMIN_INACTIVE,
    MODE_FAST_FORWARD,
    MODE_REVIEW_REQUIRED,
)
from conbot.services.access import Actor
from conbot.services.admins import parse_telegram_user_id

router = Router(name="admin_management")
router.message.filter(MainAdminOnly())
router.callback_query.filter(MainAdminOnly())

async def _menu(message, app, actor, state) -> None:
    await show_list(message, app)


register_main_admin_entry(30, "admins", texts.BTN_ADMINS, "admins", _menu)


def error_text(exc: DomainError, app=None) -> str:
    """Error copy; message bodies pass ``app`` to lead with the warning icon (callback toasts stay plain)."""
    text = texts.ERRORS.get(exc.code, texts.TEMPORARY_ERROR)
    return notice(app, "warning", text) if app is not None else text


def filter_row(app, make, current: str | None = None, options: dict[str, str] | None = None):
    """Ordinary list filters are navigation: default appearance, no bullet/selected style for the current
    filter (the message heading names it). Genuine multi-select controls use ``select_button`` instead."""
    return [button(app.theme, label, make(code), style=None)
            for code, label in (options or texts.FILTER_LABELS).items()]


async def show_list(event, app, f: str = "a", page: int = 1) -> None:
    result = app.admins.list(f, page)
    rows = [[button(app.theme, f"{item.display_name}", AdminCb(a="v", id=item.id, f=f, p=result.page).pack())]
            for item in result.items]
    body = texts.ADMINS_TITLE.format(filter=texts.FILTER_LABELS.get(f, ""))
    if not result.items:
        body += "\n" + empty(app)
    body += "\n" + fa(texts.PAGE.format(page=result.page, pages=result.pages))
    rows.append(filter_row(app, lambda code: AdminCb(a="l", f=code).pack(), f))
    rows.append(pager_row(app, lambda p: AdminCb(a="l", f=f, p=p).pack(), result.page, result.pages))
    rows.append([button(app.theme, texts.BTN_ADD_ADMIN, AdminCb(a="new").pack(), icon="add", style=PRIMARY)])
    rows.append(back_home_row(app))
    await respond(event, body, markup(rows))


async def show_admin(event, app, admin_id: int, f: str = "a", p: int = 1, note: str | None = None) -> None:
    v = app.admins.get(admin_id)
    body = texts.ADMIN_VIEW.format(name=h(v.display_name), uid=copy_id(v.telegram_user_id),
                                   status=texts.STATUS_LABELS[v.status], mode=texts.MODE_LABELS[v.mode],
                                   count=fa(v.destination_count), **icons(app),
                                   status_icon=icon_html(app.theme, "on" if v.status == ADMIN_ACTIVE else "off"))
    if note:
        body = f"{note}\n\n{body}"
    rows = []
    if v.status != ADMIN_ARCHIVED:
        if v.status == ADMIN_ACTIVE:
            rows.append([button(app.theme, texts.BTN_DEACTIVATE, AdminCb(a="st", id=v.id, f="i").pack(), icon="off")])
        else:
            rows.append([button(app.theme, texts.BTN_ACTIVATE, AdminCb(a="st", id=v.id, f="a").pack(), icon="on",
                                style=SUCCESS)])
        other = MODE_FAST_FORWARD if v.mode == MODE_REVIEW_REQUIRED else MODE_REVIEW_REQUIRED
        label = texts.BTN_MODE_FAST if other == MODE_FAST_FORWARD else texts.BTN_MODE_REVIEW
        rows.append([button(app.theme, label, AdminCb(a="md", id=v.id, f="f" if other == MODE_FAST_FORWARD else "r").pack(),
                            icon="settings")])
        rows.append([button(app.theme, texts.BTN_ASSIGN_DESTS, AssignCb(a="adm", c=v.id, o="c").pack(),
                            icon="destinations")])
        rows.append([button(app.theme, texts.BTN_ARCHIVE, AdminCb(a="ar", id=v.id).pack(), icon="archive", style=DANGER)])
    rows.append([button(app.theme, texts.BTN_BACK, AdminCb(a="l", f=f, p=p).pack(), icon="back")])
    await respond(event, body, markup(rows))


@router.callback_query(AdminCb.filter(F.a == "l"))
async def list_admins(callback: CallbackQuery, callback_data: AdminCb, app, state: FSMContext) -> None:
    await state.clear()
    await callback.answer()
    await show_list(callback, app, callback_data.f if callback_data.f in texts.FILTER_LABELS else "a", callback_data.p)


@router.callback_query(AdminCb.filter(F.a == "v"))
async def view_admin(callback: CallbackQuery, callback_data: AdminCb, app) -> None:
    try:
        await callback.answer()
        await show_admin(callback, app, callback_data.id, callback_data.f, callback_data.p)
    except DomainError as exc:
        await respond(callback, error_text(exc, app), markup([back_home_row(app)]))


@router.callback_query(AdminCb.filter(F.a == "new"))
async def new_admin(callback: CallbackQuery, app, state: FSMContext) -> None:
    await state.set_state(AdminReg.waiting_id)
    await callback.answer()
    await respond(callback, notice(app, "user", texts.ADMIN_ASK_ID), markup([[button(app.theme, texts.BTN_CANCEL, Nav(to="cancel").pack(),
                                                               icon="cancel", style=DANGER)]]))


@router.message(AdminReg.waiting_id)
async def admin_id_received(message: Message, app, state: FSMContext) -> None:
    try:
        uid = parse_telegram_user_id(message.text or "")
        if uid in app.settings.main_admin_ids:
            raise DomainError("is_main_admin")
    except DomainError as exc:
        await message.answer(error_text(exc, app))
        return
    await state.update_data(new_admin_id=uid)
    await state.set_state(AdminReg.waiting_name)
    await message.answer(notice(app, "label", texts.ADMIN_ASK_NAME))


@router.message(AdminReg.waiting_name)
async def admin_name_received(message: Message, actor: Actor, app, state: FSMContext) -> None:
    data = await state.get_data()
    try:
        view = app.admins.register(actor.telegram_user_id, int(data["new_admin_id"]), message.text or "")
    except DomainError as exc:
        await message.answer(error_text(exc, app))
        if exc.code != "invalid_name":
            await state.clear()
        return
    await state.clear()
    await show_admin(message, app, view.id, note=notice(app, "done", texts.ADMIN_CREATED))


@router.callback_query(AdminCb.filter(F.a == "st"))
async def set_status(callback: CallbackQuery, callback_data: AdminCb, actor: Actor, app) -> None:
    target = {"a": ADMIN_ACTIVE, "i": ADMIN_INACTIVE}.get(callback_data.f)
    if target is None:
        await callback.answer(texts.STALE)
        return
    try:
        app.admins.set_status(actor.telegram_user_id, callback_data.id, target)
    except DomainError as exc:
        await callback.answer(error_text(exc))
        return
    await callback.answer(texts.DONE)
    await show_admin(callback, app, callback_data.id)


@router.callback_query(AdminCb.filter(F.a == "ar"))
async def archive_request(callback: CallbackQuery, callback_data: AdminCb, app) -> None:
    await callback.answer()
    await respond(callback, notice(app, "warning", texts.ARCHIVE_CONFIRM), markup([[
        button(app.theme, texts.BTN_ARCHIVE, AdminCb(a="ary", id=callback_data.id).pack(), icon="archive", style=DANGER),
        button(app.theme, texts.BTN_CANCEL, AdminCb(a="v", id=callback_data.id).pack(), icon="back")]]))


@router.callback_query(AdminCb.filter(F.a == "ary"))
async def archive_confirm(callback: CallbackQuery, callback_data: AdminCb, actor: Actor, app) -> None:
    try:
        app.admins.set_status(actor.telegram_user_id, callback_data.id, ADMIN_ARCHIVED)
    except DomainError as exc:
        await callback.answer(error_text(exc))
        return
    await callback.answer(texts.DONE)
    await show_admin(callback, app, callback_data.id)


@router.callback_query(AdminCb.filter(F.a == "md"))
async def set_mode(callback: CallbackQuery, callback_data: AdminCb, actor: Actor, app) -> None:
    mode = {"f": MODE_FAST_FORWARD, "r": MODE_REVIEW_REQUIRED}.get(callback_data.f)
    if mode is None:
        await callback.answer(texts.STALE)
        return
    try:
        app.admins.set_mode(actor.telegram_user_id, callback_data.id, mode)
    except DomainError as exc:
        await callback.answer(error_text(exc))
        return
    await callback.answer(texts.MODE_CHANGED)
    await show_admin(callback, app, callback_data.id)


# ---- assignments (shared by both directions) -------------------------------------------------
async def show_assign_for_admin(event, app, admin_id: int, page: int = 1) -> None:
    admin = app.admins.get(admin_id)
    assigned = app.admins.assigned_destination_ids(admin_id)
    result = app.destinations.assignable_destinations(page)
    rows = [[button(app.theme, item.label, AssignCb(a="t", d=item.id, c=admin_id, p=result.page, o="c").pack(),
                    icon="confirm" if item.id in assigned else None,
                    style=SUCCESS if item.id in assigned else None)] for item in result.items]
    rows.append(pager_row(app, lambda p: AssignCb(a="adm", c=admin_id, p=p, o="c").pack(), result.page, result.pages))
    rows.append([button(app.theme, texts.BTN_BACK, AdminCb(a="v", id=admin_id).pack(), icon="back")])
    body = texts.ASSIGN_TITLE_ADMIN.format(name=h(admin.display_name))
    if not result.items:
        body += "\n" + empty(app)
    await respond(event, body + "\n" + fa(texts.PAGE.format(page=result.page, pages=result.pages)), markup(rows))


async def show_assign_for_destination(event, app, destination_id: int, page: int = 1) -> None:
    dest = app.destinations.get(destination_id)
    assigned = app.destinations.assigned_admin_ids(destination_id)
    result = app.admins.active_admins_page(page)
    rows = [[button(app.theme, item.display_name, AssignCb(a="t", d=destination_id, c=item.id, p=result.page, o="d").pack(),
                    icon="confirm" if item.id in assigned else None,
                    style=SUCCESS if item.id in assigned else None)] for item in result.items]
    rows.append(pager_row(app, lambda p: AssignCb(a="dst", d=destination_id, p=p, o="d").pack(), result.page, result.pages))
    from conbot.bot.cb import DestCb

    rows.append([button(app.theme, texts.BTN_BACK, DestCb(a="v", id=destination_id).pack(), icon="back")])
    body = texts.ASSIGN_TITLE_DEST.format(label=h(dest.label))
    if not result.items:
        body += "\n" + empty(app)
    await respond(event, body + "\n" + fa(texts.PAGE.format(page=result.page, pages=result.pages)), markup(rows))


async def _refresh_assign(event, app, data: AssignCb) -> None:
    if data.o == "c":
        await show_assign_for_admin(event, app, data.c, data.p)
    else:
        await show_assign_for_destination(event, app, data.d, data.p)


@router.callback_query(AssignCb.filter(F.a == "adm"))
async def assign_for_admin(callback: CallbackQuery, callback_data: AssignCb, app) -> None:
    await callback.answer()
    try:
        await show_assign_for_admin(callback, app, callback_data.c, callback_data.p)
    except DomainError as exc:
        await respond(callback, error_text(exc, app), markup([back_home_row(app)]))


@router.callback_query(AssignCb.filter(F.a == "dst"))
async def assign_for_destination(callback: CallbackQuery, callback_data: AssignCb, app) -> None:
    await callback.answer()
    try:
        await show_assign_for_destination(callback, app, callback_data.d, callback_data.p)
    except DomainError as exc:
        await respond(callback, error_text(exc, app), markup([back_home_row(app)]))


@router.callback_query(AssignCb.filter(F.a == "t"))
async def toggle_assignment(callback: CallbackQuery, callback_data: AssignCb, actor: Actor, app) -> None:
    if app.destinations.is_assigned(callback_data.d, callback_data.c):
        await callback.answer()
        confirm = AssignCb(a="ry", d=callback_data.d, c=callback_data.c, p=callback_data.p, o=callback_data.o)
        back = AssignCb(a="adm" if callback_data.o == "c" else "dst", d=callback_data.d, c=callback_data.c,
                        p=callback_data.p, o=callback_data.o)
        await respond(callback, texts.UNASSIGN_CONFIRM, markup([[
            button(app.theme, texts.BTN_CONFIRM, confirm.pack(), icon="delete", style=DANGER),
            button(app.theme, texts.BTN_CANCEL, back.pack(), icon="back")]]))
        return
    try:
        app.destinations.assign(actor.telegram_user_id, callback_data.d, callback_data.c)
    except DomainError as exc:
        await callback.answer(error_text(exc))
        return
    await callback.answer(texts.DONE)
    await _refresh_assign(callback, app, callback_data)


@router.callback_query(AssignCb.filter(F.a == "ry"))
async def confirm_unassign(callback: CallbackQuery, callback_data: AssignCb, actor: Actor, app) -> None:
    app.destinations.unassign(actor.telegram_user_id, callback_data.d, callback_data.c)
    await callback.answer(texts.DONE)
    await _refresh_assign(callback, app, callback_data)
