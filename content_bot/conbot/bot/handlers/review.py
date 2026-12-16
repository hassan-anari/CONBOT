"""Main Admin review: exact revision copy + card to every Main Admin; first atomic valid decision wins."""
from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from conbot.bot import texts
from conbot.bot.cb import ContentCb, JobCb, Nav, ReviewCb
from conbot.bot.filters import MainAdminOnly
from conbot.bot.menus import back_home_row, pager_row, register_main_admin_entry
from conbot.bot.middlewares import respond
from conbot.bot.states import ReviewFlow
from conbot.bot.ui import DANGER, PRIMARY, SUCCESS, UiTheme, button, empty, icons, markup, titled
from conbot.errors import DomainError, StaleAction
from conbot.formatting import copy_id, fa, h, tehran_datetime
from conbot.models import C_PENDING_REVIEW
from conbot.payload import send_payload
from conbot.services.access import Actor

LOGGER = logging.getLogger("conbot.review")
router = Router(name="review")
router.message.filter(MainAdminOnly())
router.callback_query.filter(MainAdminOnly())

async def _menu(message, app, actor, state) -> None:
    await show_queue(message, app, 1)


register_main_admin_entry(40, "review", texts.BTN_REVIEW_QUEUE, "review", _menu)


def card_text(view, app=None) -> str:
    when = tehran_datetime(view.due_at) if view.schedule_kind == "scheduled" and view.due_at else texts.WHEN_IMMEDIATE
    return texts.REVIEW_CARD.format(id=fa(view.id), rev=fa(view.revision_number), author=h(view.author_name),
                                    uid=copy_id(view.author_telegram_id), when=when,
                                    **icons(app.theme if app is not None else UiTheme()))


def card_keyboard(app, view):
    return markup([[button(app.theme, texts.BTN_APPROVE, ReviewCb(a="ok", id=view.id, r=view.revision_id).pack(),
                           icon="approve", style=SUCCESS),
                    button(app.theme, texts.BTN_REJECT, ReviewCb(a="no", id=view.id, r=view.revision_id).pack(),
                           icon="reject", style=DANGER)]])


async def send_card(bot: Bot, app, admin_id: int, view) -> None:
    _original, final = app.content.revision_payloads(view.revision_id)
    preview_ids = await send_payload(bot, admin_id, final)
    card = await bot.send_message(admin_id, card_text(view, app), reply_markup=card_keyboard(app, view))
    app.content.record_review_message(view.revision_id, admin_id, admin_id, preview_ids, card.message_id)


async def send_review_cards(bot: Bot, app, content_id: int) -> None:
    view = app.content.get(content_id)
    for admin_id in sorted(app.settings.main_admin_ids):
        try:
            await send_card(bot, app, admin_id, view)
        except TelegramAPIError:
            LOGGER.warning("review card delivery failed content=%s", content_id)


async def close_cards(bot: Bot, app, revision_id: int) -> None:
    for _admin, chat_id, card_id in app.content.review_messages(revision_id):
        if card_id is None:
            continue
        try:
            await bot.edit_message_reply_markup(chat_id=chat_id, message_id=card_id, reply_markup=None)
        except TelegramAPIError:
            pass


@router.callback_query(ReviewCb.filter(F.a == "ok"))
async def approve(callback: CallbackQuery, callback_data: ReviewCb, bot: Bot, actor: Actor, app) -> None:
    try:
        decision = app.content.decide(actor.telegram_user_id, callback_data.id, callback_data.r, True)
    except (StaleAction, DomainError):
        await callback.answer(texts.ALREADY_HANDLED)
        return
    await callback.answer(texts.APPROVED_DONE)
    await close_cards(bot, app, callback_data.r)
    try:
        if decision.outcome == "awaiting_new_time":
            await bot.send_message(decision.author_telegram_id, texts.AUTHOR_NEW_TIME.format(id=fa(decision.content_id)),
                                   reply_markup=markup([[button(app.theme, texts.BTN_NEW_TIME,
                                                                ContentCb(a="nt", id=decision.content_id).pack(),
                                                                icon="schedule", style=PRIMARY)]]))
            if callback.message is not None:
                await callback.message.answer(texts.APPROVED_LATE_ADMIN)
        else:
            await bot.send_message(decision.author_telegram_id, texts.AUTHOR_ACCEPTED.format(id=fa(decision.content_id)))
    except TelegramAPIError:
        LOGGER.warning("author notification failed content=%s", decision.content_id)


@router.callback_query(ReviewCb.filter(F.a == "no"))
async def reject_request(callback: CallbackQuery, callback_data: ReviewCb, app, state: FSMContext) -> None:
    view = app.content.get(callback_data.id)
    if view.status != C_PENDING_REVIEW or view.revision_id != callback_data.r:
        await callback.answer(texts.ALREADY_HANDLED)
        return
    await state.set_state(ReviewFlow.waiting_reason)
    await state.update_data(review_content=callback_data.id, review_revision=callback_data.r)
    await callback.answer()
    if callback.message is not None:
        await callback.message.answer(texts.ASK_REASON, reply_markup=markup([[
            button(app.theme, texts.BTN_CANCEL, Nav(to="cancel").pack(), icon="cancel", style=DANGER)]]))


@router.message(ReviewFlow.waiting_reason)
async def reject_reason(message: Message, bot: Bot, actor: Actor, app, state: FSMContext) -> None:
    data = await state.get_data()
    try:
        decision = app.content.decide(actor.telegram_user_id, int(data["review_content"]),
                                      int(data["review_revision"]), False, message.text or "")
    except DomainError as exc:
        if exc.code == "reason_required":
            await message.answer(texts.ERRORS["reason_required"])
            return
        await state.clear()
        await message.answer(texts.ALREADY_HANDLED)
        return
    await state.clear()
    await message.answer(texts.REJECTED_DONE, reply_markup=markup([back_home_row(app)]))
    await close_cards(bot, app, decision.revision_id)
    try:
        await bot.send_message(decision.author_telegram_id,
                               texts.AUTHOR_REJECTED.format(id=fa(decision.content_id), reason=h(message.text or "")),
                               reply_markup=markup([[button(app.theme, texts.BTN_REVISE,
                                                            ContentCb(a="rev", id=decision.content_id).pack(),
                                                            icon="edit", style=PRIMARY)]]))
    except TelegramAPIError:
        LOGGER.warning("author notification failed content=%s", decision.content_id)


@router.callback_query(JobCb.filter(F.a == "rq"))
async def review_queue(callback: CallbackQuery, callback_data: JobCb, app) -> None:
    await callback.answer()
    await show_queue(callback, app, callback_data.p)


async def show_queue(event, app, page: int) -> None:
    result = app.content.admin_list((C_PENDING_REVIEW,), page)
    rows = [[button(app.theme, fa(f"#{v.id} — {v.author_name} — نسخه {v.revision_number}"),
                    JobCb(a="ro", id=v.id).pack())] for v in result.items]
    rows.append(pager_row(app, lambda p: JobCb(a="rq", p=p).pack(), result.page, result.pages))
    rows.append(back_home_row(app))
    body = titled(app.theme, "review", texts.REVIEW_QUEUE_TITLE_PLAIN)
    body += "\n" + (empty(app) if not result.items else fa(texts.PAGE.format(page=result.page, pages=result.pages)))
    await respond(event, body, markup(rows))


@router.callback_query(JobCb.filter(F.a == "ro"))
async def review_open(callback: CallbackQuery, callback_data: JobCb, bot: Bot, actor: Actor, app) -> None:
    view = app.content.get(callback_data.id)
    if view.status != C_PENDING_REVIEW:
        await callback.answer(texts.ALREADY_HANDLED)
        return
    await callback.answer()
    await send_card(bot, app, actor.telegram_user_id, view)


__all__ = ["router", "send_review_cards", "PRIMARY"]
