"""Main Admin: emoji pack registry and the custom pack builder."""
from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message

from conbot.bot import texts
from conbot.bot.cb import BuildCb, Nav, PackCb
from conbot.bot.filters import MainAdminOnly
from conbot.bot.handlers.admin_management import error_text, filter_row
from conbot.bot.menus import back_home_row, pager_row, register_main_admin_entry
from conbot.bot.middlewares import respond
from conbot.bot.states import BuildFlow, PackReg
from conbot.bot.ui import (
    DANGER,
    PRIMARY,
    SUCCESS,
    button,
    empty,
    icon_html,
    icons,
    markup,
    notice,
    select_button,
    titled,
)
from conbot.emoji import samples_html, tg_emoji
from conbot.errors import DomainError
from conbot.formatting import fa, h
from conbot.models import PACK_ACTIVE, PACK_INACTIVE, PACK_REMOVED
from conbot.services.access import Actor
from conbot.services.builder import BUILDER_PAGE, full_set_name
from conbot.services.packs import classify, fetch_custom_emoji_set, pack_link, parse_pack_link

LOGGER = logging.getLogger(__name__)
router = Router(name="packs")
router.message.filter(MainAdminOnly())
router.callback_query.filter(MainAdminOnly())

async def _menu(message, app, actor, state) -> None:
    await show_list(message, app)


register_main_admin_entry(20, "packs", texts.BTN_PACKS, "packs", _menu)
DIGITS = "۰۱۲۳۴۵۶۷۸۹"


def _num(n: int) -> str:
    return fa(n)


# ---- registry ------------------------------------------------------------------------------
async def show_list(event, app, f: str = "a", page: int = 1) -> None:
    result = app.packs.list(f, page)
    rows = [[button(app.theme, ("★ " if p.is_default else "") + p.label, PackCb(a="v", id=p.id).pack())]
            for p in result.items]
    body = texts.PACKS_TITLE.format(filter=texts.FILTER_PACK.get(f, ""))
    if not result.items:
        body += "\n" + empty(app)
    body += "\n" + fa(texts.PAGE.format(page=result.page, pages=result.pages))
    rows.append(filter_row(app, lambda c: PackCb(a="l", f=c).pack(), f, texts.FILTER_PACK))
    rows.append(pager_row(app, lambda p: PackCb(a="l", f=f, p=p).pack(), result.page, result.pages))
    rows.append([button(app.theme, texts.BTN_ADD_PACK, PackCb(a="new").pack(), icon="add", style=PRIMARY),
                 button(app.theme, texts.BTN_BUILDER, BuildCb(a="new").pack(), icon="builder", style=PRIMARY)])
    rows.append(back_home_row(app))
    await respond(event, body, markup(rows))


async def show_pack(event, app, pack_id: int, note: str | None = None) -> None:
    v = app.packs.get(pack_id)
    body = texts.PACK_VIEW.format(
        label=h(v.label),
        title=h(v.title),
        kind=texts.KIND_LABELS[v.kind],
        count=fa(v.emoji_count),
        status=texts.PACK_STATUS[v.status],
        default=texts.YES if v.is_default else texts.NO,
        link=h(v.link),
        samples=samples_html(app.packs.samples(v.id, 10)),
        **icons(app),
        status_icon=icon_html(
            app.theme,
            "on" if v.status == PACK_ACTIVE else "off"
        )
    )
    if note:
        body = f"{note}\n\n{body}"
    rows = []
    if v.status == PACK_ACTIVE:
        rows.append([button(app.theme, texts.BTN_DEACTIVATE, PackCb(a="st", id=v.id, f="i").pack(), icon="off"),
                     button(app.theme, texts.BTN_SET_DEFAULT, PackCb(a="df", id=v.id).pack(), icon="confirm")])
    else:
        rows.append([button(app.theme, texts.BTN_ACTIVATE, PackCb(a="st", id=v.id, f="a").pack(), icon="on",
                            style=SUCCESS)])
    if v.status != PACK_REMOVED:
        rows.append([button(app.theme, texts.BTN_RENAME, PackCb(a="rn", id=v.id).pack(), icon="edit"),
                     button(app.theme, texts.BTN_REMOVE, PackCb(a="rm", id=v.id).pack(), icon="delete", style=DANGER)])
    rows.append([button(app.theme, texts.BTN_BACK, PackCb(a="l").pack(), icon="back")])
    await respond(event, body, markup(rows))


@router.callback_query(PackCb.filter(F.a == "l"))
async def list_packs(callback: CallbackQuery, callback_data: PackCb, app, state: FSMContext) -> None:
    await state.clear()
    await callback.answer()
    await show_list(callback, app, callback_data.f if callback_data.f in texts.FILTER_PACK else "a", callback_data.p)


@router.callback_query(PackCb.filter(F.a == "v"))
async def view_pack(callback: CallbackQuery, callback_data: PackCb, app) -> None:
    await callback.answer()
    try:
        await show_pack(callback, app, callback_data.id)
    except DomainError as exc:
        await respond(callback, error_text(exc, app), markup([back_home_row(app)]))


@router.callback_query(PackCb.filter(F.a == "new"))
async def new_pack(callback: CallbackQuery, app, state: FSMContext) -> None:
    await state.set_state(PackReg.waiting_link)
    await callback.answer()
    await respond(callback, texts.PACK_ASK_LINK, markup([[button(app.theme, texts.BTN_CANCEL, Nav(to="cancel").pack(),
                                                                icon="cancel", style=DANGER)]]))


@router.message(PackReg.waiting_link)
async def pack_link_received(message: Message, bot: Bot, app, state: FSMContext) -> None:
    try:
        short_name = parse_pack_link(message.text or "")
        sticker_set = await fetch_custom_emoji_set(bot, short_name)
        kind = classify(sticker_set)
    except DomainError as exc:
        await message.answer(error_text(exc, app))
        return
    await state.update_data(pack_short_name=short_name)
    await state.set_state(PackReg.preview)
    samples = [(s.emoji or "", s.custom_emoji_id) for s in sticker_set.stickers[:10]]
    body = texts.PACK_PREVIEW.format(title=h(sticker_set.title), kind=texts.KIND_LABELS[kind],
                                     count=fa(len(sticker_set.stickers)), samples=samples_html(samples))
    await message.answer(body, reply_markup=markup([[
        button(app.theme, texts.BTN_CONFIRM, PackCb(a="ok").pack(), icon="confirm", style=SUCCESS),
        button(app.theme, texts.BTN_CANCEL, Nav(to="cancel").pack(), icon="cancel", style=DANGER)]]))


@router.callback_query(PackReg.preview, PackCb.filter(F.a == "ok"))
async def confirm_pack(callback: CallbackQuery, bot: Bot, actor: Actor, app, state: FSMContext) -> None:
    data = await state.get_data()
    await state.clear()
    try:
        sticker_set = await fetch_custom_emoji_set(bot, data["pack_short_name"])  # re-validate at confirm
        view = app.packs.register(actor.telegram_user_id, sticker_set)
    except (DomainError, KeyError) as exc:
        await callback.answer(error_text(exc) if isinstance(exc, DomainError) else texts.STALE)
        return
    await callback.answer(texts.DONE)
    await show_pack(callback, app, view.id, note=notice(app, "done", texts.PACK_REGISTERED))


@router.callback_query(PackCb.filter(F.a == "ok"))
async def stale_pack_confirm(callback: CallbackQuery) -> None:
    await callback.answer(texts.STALE)


@router.callback_query(PackCb.filter(F.a == "st"))
async def pack_status(callback: CallbackQuery, callback_data: PackCb, actor: Actor, app) -> None:
    target = {"a": PACK_ACTIVE, "i": PACK_INACTIVE}.get(callback_data.f)
    try:
        if target is None:
            raise DomainError("invalid_transition")
        app.packs.set_status(actor.telegram_user_id, callback_data.id, target)
    except DomainError as exc:
        await callback.answer(error_text(exc))
        return
    await callback.answer(texts.DONE)
    await show_pack(callback, app, callback_data.id)


@router.callback_query(PackCb.filter(F.a == "df"))
async def pack_default(callback: CallbackQuery, callback_data: PackCb, actor: Actor, app) -> None:
    try:
        app.packs.set_default(actor.telegram_user_id, callback_data.id)
    except DomainError as exc:
        await callback.answer(error_text(exc))
        return
    await callback.answer(texts.DONE)
    await show_pack(callback, app, callback_data.id)


@router.callback_query(PackCb.filter(F.a == "rm"))
async def pack_remove_request(callback: CallbackQuery, callback_data: PackCb, app) -> None:
    await callback.answer()
    await respond(callback, texts.PACK_REMOVE_CONFIRM, markup([[
        button(app.theme, texts.BTN_REMOVE, PackCb(a="rmy", id=callback_data.id).pack(), icon="delete", style=DANGER),
        button(app.theme, texts.BTN_CANCEL, PackCb(a="v", id=callback_data.id).pack(), icon="back")]]))


@router.callback_query(PackCb.filter(F.a == "rmy"))
async def pack_remove(callback: CallbackQuery, callback_data: PackCb, actor: Actor, app) -> None:
    try:
        app.packs.set_status(actor.telegram_user_id, callback_data.id, PACK_REMOVED)
    except DomainError as exc:
        await callback.answer(error_text(exc))
        return
    await callback.answer(texts.DONE)
    await show_pack(callback, app, callback_data.id)


@router.callback_query(PackCb.filter(F.a == "rn"))
async def pack_rename_request(callback: CallbackQuery, callback_data: PackCb, app, state: FSMContext) -> None:
    await state.set_state(PackReg.renaming)
    await state.update_data(pack_id=callback_data.id)
    await callback.answer()
    await respond(callback, texts.PACK_ASK_LABEL, markup([[button(app.theme, texts.BTN_CANCEL, Nav(to="cancel").pack(),
                                                                 icon="cancel", style=DANGER)]]))


@router.message(PackReg.renaming)
async def pack_rename(message: Message, actor: Actor, app, state: FSMContext) -> None:
    data = await state.get_data()
    try:
        app.packs.rename(actor.telegram_user_id, int(data["pack_id"]), message.text or "")
    except DomainError as exc:
        await message.answer(error_text(exc, app))
        return
    await state.clear()
    await show_pack(message, app, int(data["pack_id"]), note=notice(app, "done", texts.DONE))


# ---- builder (F04 direct source links + U10 direct custom emoji selection) ------------------------
def _source_lines(state) -> str:
    if not state.sources:
        return texts.BUILDER_NO_SOURCES
    return "\n".join(texts.BUILDER_SOURCE_LINE.format(title=h(title), name=h(name), count=fa(count))
                     for name, title, count in state.sources)


def _kind(state) -> str:
    return texts.KIND_LABELS.get(state.kind, texts.KIND_UNSET)


async def show_sources(event, app, actor: Actor, build_id: int, note: str | None = None) -> None:
    state = app.builder.get(actor.telegram_user_id, build_id)
    body = texts.BUILDER_SOURCES_SCREEN.format(icon=icon_html(app.theme, "builder"), kind=_kind(state),
                                               sources=_source_lines(state))
    if note:
        body = f"{note}\n\n{body}"
    rows = [[button(app.theme, texts.BTN_FROM_LIBRARY, BuildCb(a="lib", id=build_id, p=1).pack(), icon="packs")]]
    for name, title, _count in state.sources:
        rows.append([button(app.theme, texts.BTN_REMOVE_SOURCE.format(title=title[:40]),
                            BuildCb(a="rm", id=build_id, n=_source_index(state, name)).pack(), icon="delete")])
    if state.sources:
        rows.append([button(app.theme, texts.BTN_SOURCES_DONE, BuildCb(a="pg", id=build_id, p=1).pack(), icon="next")])
    rows.append([button(app.theme, texts.BTN_CANCEL, BuildCb(a="ab", id=build_id).pack(), icon="cancel", style=DANGER)])
    await respond(event, body, markup(rows))


def _source_index(state, name: str) -> int:
    return [n for n, _t, _c in state.sources].index(name)


@router.callback_query(BuildCb.filter(F.a == "new"))
async def builder_new(callback: CallbackQuery, actor: Actor, app, state: FSMContext) -> None:
    from conbot.bot.handlers.common import reset_workflow

    await reset_workflow(app, actor, state)
    build = app.builder.start(actor.telegram_user_id)
    await state.set_state(BuildFlow.waiting_links)
    await state.update_data(build_id=build.id)
    await callback.answer()
    await show_sources(callback, app, actor, build.id)


async def _current_build(state: FSMContext, build_id: int) -> bool:
    data = await state.get_data()
    return data.get("build_id") is not None and int(data["build_id"]) == int(build_id)


@router.message(BuildFlow.waiting_links)
async def builder_links(message: Message, bot: Bot, actor: Actor, app, state: FSMContext) -> None:
    data = await state.get_data()
    build_id = int(data["build_id"])
    try:
        report = await app.builder.add_links(bot, actor.telegram_user_id, build_id, message.text or "")
    except DomainError as exc:
        await message.answer(error_text(exc, app))
        return
    notes = [f"{icon_html(app.theme, 'done')} " + texts.BUILDER_ADDED.format(name=h(n), count=fa(c))
             for n, c in report.added]
    notes += [f"{icon_html(app.theme, 'off')} " + texts.BUILDER_LINK_ERROR.format(
        link=h(link[:64]), error=texts.ERRORS.get(code, code)) for link, code in report.errors]
    await show_sources(message, app, actor, build_id, "\n".join(notes) or None)


@router.callback_query(BuildCb.filter(F.a == "src"))
async def builder_sources(callback: CallbackQuery, callback_data: BuildCb, actor: Actor, app,
                          state: FSMContext) -> None:
    current = app.builder.get(actor.telegram_user_id, callback_data.id)
    if current.status != "draft":
        await callback.answer(texts.STALE)
        return
    await state.set_state(BuildFlow.waiting_links)
    await state.update_data(build_id=callback_data.id)
    await callback.answer()
    await show_sources(callback, app, actor, callback_data.id)


@router.callback_query(BuildCb.filter(F.a == "rm"))
async def builder_remove_source(callback: CallbackQuery, callback_data: BuildCb, actor: Actor, app) -> None:
    current = app.builder.get(actor.telegram_user_id, callback_data.id)
    names = [n for n, _t, _c in current.sources]
    if not 0 <= callback_data.n < len(names):
        await callback.answer(texts.STALE)
        return
    try:
        app.builder.remove_source(actor.telegram_user_id, callback_data.id, names[callback_data.n])
    except DomainError as exc:
        await callback.answer(error_text(exc))
        return
    await callback.answer(texts.DONE)
    await show_sources(callback, app, actor, callback_data.id)


@router.callback_query(BuildCb.filter(F.a == "lib"))
async def builder_library(callback: CallbackQuery, callback_data: BuildCb, actor: Actor, app) -> None:
    current = app.builder.get(actor.telegram_user_id, callback_data.id)
    kind = current.kind if current.kind in ("adaptive", "non_adaptive") else None
    result = app.packs.list("a", callback_data.p, kind=kind)
    used = {n.lower() for n, _t, _c in current.sources}
    rows = [[select_button(app.theme, p.label, BuildCb(a="ls", id=callback_data.id, n=p.id, p=result.page).pack(),
                           p.short_name.lower() in used)] for p in result.items]
    rows.append(pager_row(app, lambda p: BuildCb(a="lib", id=callback_data.id, p=p).pack(), result.page, result.pages))
    rows.append([button(app.theme, texts.BTN_BACK, BuildCb(a="src", id=callback_data.id).pack(), icon="back")])
    body = titled(app.theme, "packs", texts.BUILDER_LIBRARY_TITLE)
    if not result.items:
        body += "\n" + empty(app)
    await callback.answer()
    await respond(callback, body, markup(rows))


@router.callback_query(BuildCb.filter(F.a == "ls"))
async def builder_library_pick(callback: CallbackQuery, callback_data: BuildCb, actor: Actor, app) -> None:
    try:
        current = app.builder.get(actor.telegram_user_id, callback_data.id)
        pack = app.packs.get(callback_data.n)
        names = [n.lower() for n, _t, _c in current.sources]
        if pack.short_name.lower() in names:
            app.builder.remove_source(actor.telegram_user_id, callback_data.id,
                                      current.sources[names.index(pack.short_name.lower())][0])
        else:
            app.builder.add_library_pack(actor.telegram_user_id, callback_data.id, callback_data.n)
    except DomainError as exc:
        await callback.answer(error_text(exc))
        return
    await builder_library(callback, BuildCb(a="lib", id=callback_data.id, p=callback_data.p), actor, app)


def selection_view(app, actor: Actor, build_id: int, page: int):
    """Each button IS the source custom emoji (icon_custom_emoji_id = the entry's own custom emoji id, never a
    UI-pack icon); its Unicode emoji is the text, so a client without custom-emoji buttons still shows which
    entry it is. Callback data carries the stable entry id, never the displayed text or page position."""
    state = app.builder.get(actor.telegram_user_id, build_id)
    items, pages = app.builder.candidates(actor.telegram_user_id, build_id, page)
    page = min(max(1, page), pages)
    selected = set(state.selected)
    toggles = [select_button(app.theme, item.emoji or "⭐", BuildCb(a="te", id=build_id, n=item.id, p=page).pack(),
                             item.id in selected, icon_custom_emoji_id=item.custom_emoji_id) for item in items]
    rows = [toggles[i:i + 5] for i in range(0, len(toggles), 5)]
    rows.append(pager_row(app, lambda p: BuildCb(a="pg", id=build_id, p=p).pack(), page, pages))
    rows.append([button(app.theme, texts.BTN_BACK, BuildCb(a="src", id=build_id).pack(), icon="back"),
                 button(app.theme, texts.BTN_SELECTION_DONE, BuildCb(a="nx", id=build_id).pack(), icon="next",
                        style=SUCCESS)])
    rows.append([button(app.theme, texts.BTN_CANCEL, BuildCb(a="ab", id=build_id).pack(), icon="cancel", style=DANGER)])
    on_page = sorted({item.source_title or item.source_name for item in items})
    body = texts.BUILDER_PAGE.format(icon=icon_html(app.theme, "builder"), count=fa(len(state.selected)),
                                     sources=h("، ".join(on_page)),
                                     page=fa(texts.PAGE.format(page=page, pages=pages)))
    return body, markup(rows)


async def show_selection(event, app, actor: Actor, build_id: int, page: int) -> None:
    body, keyboard = selection_view(app, actor, build_id, page)
    await respond(event, body, keyboard)


@router.callback_query(BuildCb.filter(F.a == "pg"))
async def builder_page(callback: CallbackQuery, callback_data: BuildCb, actor: Actor, app, state: FSMContext) -> None:
    current = app.builder.get(actor.telegram_user_id, callback_data.id)
    if not current.sources:
        await callback.answer(texts.ERRORS["no_sources"])
        return
    if await state.get_state() == BuildFlow.waiting_links.state:
        await state.set_state(None)  # links are no longer expected; the build itself stays durable
    await callback.answer()
    await show_selection(callback, app, actor, callback_data.id, callback_data.p)


@router.callback_query(BuildCb.filter(F.a == "te"))
async def builder_toggle_emoji(callback: CallbackQuery, callback_data: BuildCb, actor: Actor, app) -> None:
    try:
        app.builder.toggle_emoji(actor.telegram_user_id, callback_data.id, callback_data.n)
    except DomainError as exc:
        await callback.answer(error_text(exc))
        return
    await callback.answer()
    await show_selection(callback, app, actor, callback_data.id, callback_data.p)


async def next_step(event, app, actor: Actor, build_id: int, state: FSMContext) -> None:
    current = app.builder.get(actor.telegram_user_id, build_id)
    if not current.selected:
        await respond(event, texts.ERRORS["empty_selection"],
                      markup([[button(app.theme, texts.BTN_BACK, BuildCb(a="pg", id=build_id, p=1).pack(), icon="back")]]))
        return
    unresolved = app.builder.unresolved(actor.telegram_user_id, build_id)
    if unresolved:
        emoji, options = next(iter(unresolved.items()))
        rows = [[InlineKeyboardButton(text=emoji or "⭐", icon_custom_emoji_id=cid,
                                      callback_data=BuildCb(a="rs", id=build_id, n=eid).pack())
                 for eid, cid in options]]
        rows.append([button(app.theme, texts.BTN_BACK, BuildCb(a="pg", id=build_id, p=1).pack(), icon="back")])
        lines = " ".join(tg_emoji(cid, emoji) for _eid, cid in options)
        await respond(event, texts.BUILDER_CONFLICT.format(emoji=h(emoji), lines=lines), markup(rows))
        return
    if not current.title:
        await state.set_state(BuildFlow.waiting_title)
        await state.update_data(build_id=build_id)
        await respond(event, texts.BUILDER_ASK_TITLE)
        return
    if not current.short_name:
        await state.set_state(BuildFlow.waiting_short_name)
        await state.update_data(build_id=build_id)
        bot_username = app.services.get("bot_username", "bot")
        await respond(event, texts.BUILDER_ASK_NAME.format(bot=h(bot_username)))
        return
    await show_build_preview(event, app, actor, build_id)


async def show_build_preview(event, app, actor: Actor, build_id: int) -> None:
    current = app.builder.get(actor.telegram_user_id, build_id)
    selected = app.builder.selected_rows(actor.telegram_user_id, build_id)
    name = full_set_name(current.short_name or "", app.services.get("bot_username", "bot"))
    body = texts.BUILDER_PREVIEW.format(title=h(current.title), name=h(name), kind=_kind(current),
                                        count=fa(len(selected)), samples=samples_html(selected[:BUILDER_PAGE]))
    await respond(event, body, markup([
        [button(app.theme, texts.BTN_CREATE, BuildCb(a="go", id=build_id).pack(), icon="confirm", style=SUCCESS)],
        [button(app.theme, texts.BTN_BACK, BuildCb(a="pg", id=build_id, p=1).pack(), icon="back"),
         button(app.theme, texts.BTN_CANCEL, BuildCb(a="ab", id=build_id).pack(), icon="cancel", style=DANGER)]]))


@router.callback_query(BuildCb.filter(F.a == "nx"))
async def builder_next(callback: CallbackQuery, callback_data: BuildCb, actor: Actor, app, state: FSMContext) -> None:
    await callback.answer()
    await next_step(callback, app, actor, callback_data.id, state)


@router.callback_query(BuildCb.filter(F.a == "rs"))
async def builder_resolve(callback: CallbackQuery, callback_data: BuildCb, actor: Actor, app, state: FSMContext) -> None:
    try:
        app.builder.resolve(actor.telegram_user_id, callback_data.id, callback_data.n)
    except DomainError as exc:
        await callback.answer(error_text(exc))
        return
    await callback.answer(texts.DONE)
    await next_step(callback, app, actor, callback_data.id, state)


@router.message(BuildFlow.waiting_title)
async def builder_title(message: Message, actor: Actor, app, state: FSMContext) -> None:
    data = await state.get_data()
    try:
        app.builder.set_identity(actor.telegram_user_id, int(data["build_id"]), title=message.text or "")
    except DomainError as exc:
        await message.answer(error_text(exc, app))
        return
    await state.set_state(None)
    await next_step(message, app, actor, int(data["build_id"]), state)


@router.message(BuildFlow.waiting_short_name)
async def builder_short_name(message: Message, bot: Bot, actor: Actor, app, state: FSMContext) -> None:
    data = await state.get_data()
    me = await bot.get_me()
    app.services["bot_username"] = me.username or "bot"
    try:
        app.builder.set_identity(actor.telegram_user_id, int(data["build_id"]), short_name=message.text or "",
                                 bot_username=me.username or "")
    except DomainError as exc:
        await message.answer(error_text(exc, app))
        return
    await state.set_state(None)
    await show_build_preview(message, app, actor, int(data["build_id"]))


@router.callback_query(BuildCb.filter(F.a.in_({"go", "rt"})))
async def builder_create(callback: CallbackQuery, callback_data: BuildCb, bot: Bot, actor: Actor, app,
                         state: FSMContext) -> None:
    await callback.answer(texts.BUILDER_CREATING)
    try:
        result = await app.builder.create(bot, actor.telegram_user_id, callback_data.id)
    except DomainError as exc:
        await respond(callback, error_text(exc, app), markup([back_home_row(app)]))
        return
    if result.status == "created" and result.result_pack_id:
        await state.clear()  # S02: the builder workflow is complete
        view = app.packs.get(result.result_pack_id)
        created = notice(app, "done", texts.BUILDER_CREATED.format(link=h(pack_link(view.short_name))))
        try:
            await show_pack(callback, app, view.id, note=created)
        except Exception:
            # DELTA-01: the pack is already created, verified and registered (the build row is `created`, so a
            # repeated tap only re-renders and never creates again). A presentation failure must not look
            # like a failed creation: log it and fall back to the plain confirmation.
            LOGGER.exception("pack result rendering failed (build %s, pack %s)", callback_data.id, view.id)
            await respond(callback, created, markup([back_home_row(app)]))
        return
    if result.status == "abandoned":
        await callback.answer(texts.STALE)
        return
    await respond(callback, notice(app, "warning", texts.BUILDER_FAILED.format(code=h(result.last_error or ""))), markup([
        [button(app.theme, texts.BTN_RETRY, BuildCb(a="rt", id=callback_data.id).pack(), icon="refresh", style=PRIMARY)],
        back_home_row(app)]))


@router.callback_query(BuildCb.filter(F.a == "ab"))
async def builder_abandon(callback: CallbackQuery, callback_data: BuildCb, actor: Actor, app, state: FSMContext) -> None:
    await state.clear()
    try:
        app.builder.abandon(actor.telegram_user_id, callback_data.id)
    except DomainError:
        pass
    await callback.answer(texts.CANCELLED_FLOW)
    await show_list(callback, app)
