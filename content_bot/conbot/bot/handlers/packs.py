"""Main Admin: emoji pack registry and the custom pack builder."""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from conbot.bot import texts
from conbot.bot.cb import BuildCb, Nav, PackCb
from conbot.bot.filters import MainAdminOnly
from conbot.bot.handlers.admin_management import error_text
from conbot.bot.menus import back_home_row, pager_row, register_main_admin_entry
from conbot.bot.middlewares import respond
from conbot.bot.states import BuildFlow, PackReg
from conbot.bot.ui import DANGER, PRIMARY, SUCCESS, button, markup
from conbot.emoji import samples_html, tg_emoji
from conbot.errors import DomainError
from conbot.formatting import fa, h
from conbot.models import PACK_ACTIVE, PACK_INACTIVE, PACK_REMOVED
from conbot.services.access import Actor
from conbot.services.builder import BUILDER_PAGE, full_set_name
from conbot.services.packs import classify, fetch_custom_emoji_set, pack_link, parse_pack_link

router = Router(name="packs")
router.message.filter(MainAdminOnly())
router.callback_query.filter(MainAdminOnly())

register_main_admin_entry(10, lambda app: button(app.theme, texts.BTN_PACKS, PackCb(a="l").pack(),
                                                 icon="packs", style=PRIMARY))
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
        body += "\n" + texts.EMPTY_LIST
    body += "\n" + fa(texts.PAGE.format(page=result.page, pages=result.pages))
    rows.append([button(app.theme, ("• " if c == f else "") + label, PackCb(a="l", f=c).pack(),
                        style=PRIMARY if c == f else None) for c, label in texts.FILTER_PACK.items()])
    rows.append(pager_row(app, lambda p: PackCb(a="l", f=f, p=p).pack(), result.page, result.pages))
    rows.append([button(app.theme, texts.BTN_ADD_PACK, PackCb(a="new").pack(), icon="add", style=PRIMARY),
                 button(app.theme, texts.BTN_BUILDER, BuildCb(a="new").pack(), icon="builder", style=PRIMARY)])
    rows.append(back_home_row(app))
    await respond(event, body, markup(rows))


async def show_pack(event, app, pack_id: int, note: str | None = None) -> None:
    v = app.packs.get(pack_id)
    body = texts.PACK_VIEW.format(label=h(v.label), title=h(v.title), kind=texts.KIND_LABELS[v.kind],
                                  count=fa(v.emoji_count), status=texts.PACK_STATUS[v.status],
                                  default=texts.YES if v.is_default else texts.NO, link=h(v.link),
                                  samples=samples_html(app.packs.samples(v.id, 10)))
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
    rows.append([button(app.theme, texts.BTN_BACK, PackCb(a="l").pack(), icon="back", style=PRIMARY)])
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
        await respond(callback, error_text(exc), markup([back_home_row(app)]))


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
        await message.answer(error_text(exc))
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
    await show_pack(callback, app, view.id, note=texts.PACK_REGISTERED)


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
        button(app.theme, texts.BTN_CANCEL, PackCb(a="v", id=callback_data.id).pack(), icon="back", style=PRIMARY)]]))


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
        await message.answer(error_text(exc))
        return
    await state.clear()
    await show_pack(message, app, int(data["pack_id"]), note=texts.DONE)


# ---- builder -------------------------------------------------------------------------------
@router.callback_query(BuildCb.filter(F.a == "new"))
async def builder_new(callback: CallbackQuery, app) -> None:
    await callback.answer()
    await respond(callback, texts.BUILDER_KIND, markup([
        [button(app.theme, texts.BTN_ADAPTIVE, BuildCb(a="k", n=1).pack(), style=PRIMARY),
         button(app.theme, texts.BTN_NON_ADAPTIVE, BuildCb(a="k", n=0).pack(), style=PRIMARY)],
        [button(app.theme, texts.BTN_BACK, PackCb(a="l").pack(), icon="back")]]))


@router.callback_query(BuildCb.filter(F.a == "k"))
async def builder_kind(callback: CallbackQuery, callback_data: BuildCb, actor: Actor, app) -> None:
    state = app.builder.start(actor.telegram_user_id, "adaptive" if callback_data.n == 1 else "non_adaptive")
    await callback.answer()
    await show_sources(callback, app, actor, state.id, 1)


async def show_sources(event, app, actor: Actor, build_id: int, page: int) -> None:
    state = app.builder.get(actor.telegram_user_id, build_id)
    result = app.packs.list("a", page, kind=state.kind)
    rows = [[button(app.theme, p.label, BuildCb(a="ts", id=build_id, n=p.id, p=result.page).pack(),
                    icon="confirm" if p.id in state.sources else None,
                    style=SUCCESS if p.id in state.sources else None)] for p in result.items]
    rows.append(pager_row(app, lambda p: BuildCb(a="src", id=build_id, p=p).pack(), result.page, result.pages))
    if state.sources:
        rows.append([button(app.theme, texts.BTN_SOURCES_DONE, BuildCb(a="pg", id=build_id, p=1).pack(), icon="next",
                            style=PRIMARY)])
    rows.append([button(app.theme, texts.BTN_CANCEL, BuildCb(a="ab", id=build_id).pack(), icon="cancel", style=DANGER)])
    body = texts.BUILDER_SOURCES.format(kind=texts.KIND_LABELS[state.kind])
    if not result.items:
        body += "\n" + texts.EMPTY_LIST
    await respond(event, body, markup(rows))


@router.callback_query(BuildCb.filter(F.a == "src"))
async def builder_sources(callback: CallbackQuery, callback_data: BuildCb, actor: Actor, app) -> None:
    await callback.answer()
    await show_sources(callback, app, actor, callback_data.id, callback_data.p)


@router.callback_query(BuildCb.filter(F.a == "ts"))
async def builder_toggle_source(callback: CallbackQuery, callback_data: BuildCb, actor: Actor, app) -> None:
    try:
        app.builder.toggle_source(actor.telegram_user_id, callback_data.id, callback_data.n)
    except DomainError as exc:
        await callback.answer(error_text(exc))
        return
    await callback.answer()
    await show_sources(callback, app, actor, callback_data.id, callback_data.p)


async def show_selection(event, app, actor: Actor, build_id: int, page: int) -> None:
    state = app.builder.get(actor.telegram_user_id, build_id)
    items, pages = app.builder.candidates(actor.telegram_user_id, build_id, page)
    page = min(max(1, page), pages)
    lines = []
    toggles = []
    for index, item in enumerate(items, start=1):
        mark = "✅" if item.id in state.selected else "▫️"
        lines.append(f"{mark} {_num(index)}. {tg_emoji(item.custom_emoji_id, item.emoji or '⭐')}")
        toggles.append(button(app.theme, _num(index), BuildCb(a="te", id=build_id, n=item.id, p=page).pack(),
                              style=SUCCESS if item.id in state.selected else None))
    rows = [toggles[i:i + 5] for i in range(0, len(toggles), 5)]
    rows.append(pager_row(app, lambda p: BuildCb(a="pg", id=build_id, p=p).pack(), page, pages))
    rows.append([button(app.theme, texts.BTN_BACK, BuildCb(a="src", id=build_id).pack(), icon="back"),
                 button(app.theme, texts.BTN_SELECTION_DONE, BuildCb(a="nx", id=build_id).pack(), icon="next",
                        style=PRIMARY)])
    body = texts.BUILDER_PAGE.format(count=fa(len(state.selected)), lines="\n".join(lines),
                                     page=fa(texts.PAGE.format(page=page, pages=pages)))
    await respond(event, body, markup(rows))


@router.callback_query(BuildCb.filter(F.a == "pg"))
async def builder_page(callback: CallbackQuery, callback_data: BuildCb, actor: Actor, app) -> None:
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
        lines = "\n".join(f"{_num(i)}. {tg_emoji(cid, emoji)}" for i, (_eid, cid) in enumerate(options, start=1))
        rows = [[button(app.theme, _num(i), BuildCb(a="rs", id=build_id, n=eid).pack(), style=PRIMARY)
                 for i, (eid, _cid) in enumerate(options, start=1)]]
        rows.append([button(app.theme, texts.BTN_BACK, BuildCb(a="pg", id=build_id, p=1).pack(), icon="back")])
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
    body = texts.BUILDER_PREVIEW.format(title=h(current.title), name=h(name), kind=texts.KIND_LABELS[current.kind],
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
        await message.answer(error_text(exc))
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
        await message.answer(error_text(exc))
        return
    await state.clear()
    await show_build_preview(message, app, actor, int(data["build_id"]))


@router.callback_query(BuildCb.filter(F.a.in_({"go", "rt"})))
async def builder_create(callback: CallbackQuery, callback_data: BuildCb, bot: Bot, actor: Actor, app) -> None:
    await callback.answer(texts.BUILDER_CREATING)
    try:
        result = await app.builder.create(bot, actor.telegram_user_id, callback_data.id)
    except DomainError as exc:
        await respond(callback, error_text(exc), markup([back_home_row(app)]))
        return
    if result.status == "created" and result.result_pack_id:
        view = app.packs.get(result.result_pack_id)
        await show_pack(callback, app, view.id, note=texts.BUILDER_CREATED.format(link=h(pack_link(view.short_name))))
        return
    await respond(callback, texts.BUILDER_FAILED.format(code=h(result.last_error or "")), markup([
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
