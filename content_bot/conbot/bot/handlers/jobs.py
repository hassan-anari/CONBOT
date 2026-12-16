"""Main Admin: current jobs, read-only delivery history, outcomes and silent cancellation."""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery

from conbot.bot import texts
from conbot.bot.cb import JobCb
from conbot.bot.filters import MainAdminOnly
from conbot.bot.menus import back_home_row, pager_row, register_main_admin_entry
from conbot.bot.middlewares import respond
from conbot.bot.ui import DANGER, button, empty, icons, markup, titled
from conbot.errors import DomainError
from conbot.formatting import copy_id, fa, h, tehran_datetime
from conbot.payload import send_payload
from conbot.services.access import Actor

router = Router(name="jobs")
router.message.filter(MainAdminOnly())
router.callback_query.filter(MainAdminOnly())

async def _menu_current(message, app, actor, state) -> None:
    await _list(message, app, "cur", 1)


async def _menu_history(message, app, actor, state) -> None:
    await _list(message, app, "his", 1)


register_main_admin_entry(50, "jobs", texts.BTN_CURRENT_JOBS, "jobs", _menu_current)
register_main_admin_entry(60, "history", texts.BTN_HISTORY, "history", _menu_history)


async def _list(event, app, kind: str, page: int) -> None:
    result = app.jobs.current(page) if kind == "cur" else app.jobs.history(page)
    rows = [[button(app.theme, fa(f"#{v.id} — {v.author_name} — {texts.ADMIN_STATUS.get(v.status, v.status)}"),
                    JobCb(a="v", id=v.id, f="c" if kind == "cur" else "h").pack())] for v in result.items]
    rows.append(pager_row(app, lambda p: JobCb(a=kind, p=p).pack(), result.page, result.pages))
    rows.append(back_home_row(app))
    title = (titled(app.theme, "jobs", texts.JOBS_CURRENT_TITLE_PLAIN) if kind == "cur"
             else titled(app.theme, "history", texts.JOBS_HISTORY_TITLE_PLAIN))
    body = title + ("\n" + empty(app) if not result.items else "")
    body += "\n" + fa(texts.PAGE.format(page=result.page, pages=result.pages))
    await respond(event, body, markup(rows))


@router.callback_query(JobCb.filter(F.a.in_({"cur", "his"})))
async def list_jobs(callback: CallbackQuery, callback_data: JobCb, app) -> None:
    await callback.answer()
    await _list(callback, app, callback_data.a, callback_data.p)


def detail_text(app, content_id: int) -> str:
    v = app.content.get(content_id)
    when = tehran_datetime(v.due_at) if v.schedule_kind == "scheduled" and v.due_at else texts.WHEN_IMMEDIATE
    body = texts.JOB_DETAIL.format(id=fa(v.id), author=h(v.author_name), rev=fa(v.revision_number or 1),
                                   mode=texts.MODE_LABELS.get(v.mode, v.mode),
                                   status=texts.ADMIN_STATUS.get(v.status, v.status), when=when, **icons(app))
    for handoff in app.handoff.handoffs_for_content(content_id):
        sender = ""
        if handoff["sender_state"]:
            sender = " / " + texts.TARGET_STATES.get(handoff["sender_state"], handoff["sender_state"])
        body += texts.JOB_HANDOFF.format(state=texts.HANDOFF_STATES.get(handoff["state"], handoff["state"]),
                                         sender=sender)
        if handoff["due_at"] is not None:
            body += texts.JOB_DUE_LINE.format(due=tehran_datetime(handoff["due_at"]))
        for r in handoff["records"]:
            ids = (" — " + ", ".join(copy_id(i) for i in r["message_ids"])) if r["message_ids"] else ""
            err = f" ({h(r['error'])})" if r["error"] else ""
            if r["sent_at"] is not None:
                ids += " — " + tehran_datetime(r["sent_at"])
                if r["delay_seconds"] and r["delay_seconds"] >= 60:
                    ids += texts.JOB_DELAY.format(minutes=fa(r["delay_seconds"] // 60))
            body += texts.JOB_TARGET.format(label=h(r["label"]), state=texts.TARGET_STATES.get(r["state"], r["state"]),
                                            ids=ids, err=err)
    return body


@router.callback_query(JobCb.filter(F.a == "v"))
async def job_detail(callback: CallbackQuery, callback_data: JobCb, app) -> None:
    try:
        body = detail_text(app, callback_data.id)
    except DomainError:
        await callback.answer(texts.STALE)
        return
    rows = [[button(app.theme, texts.BTN_SHOW_CONTENT, JobCb(a="pv", id=callback_data.id).pack(), icon="search")]]
    if app.jobs.cancellable(callback_data.id):
        rows.append([button(app.theme, texts.BTN_SILENT_CANCEL, JobCb(a="cx", id=callback_data.id).pack(),
                            icon="cancel", style=DANGER)])
    back = "cur" if callback_data.f == "c" else "his"
    rows.append([button(app.theme, texts.BTN_BACK, JobCb(a=back).pack(), icon="back")])
    await callback.answer()
    await respond(callback, body, markup(rows))


@router.callback_query(JobCb.filter(F.a == "pv"))
async def job_preview(callback: CallbackQuery, callback_data: JobCb, bot: Bot, actor: Actor, app) -> None:
    v = app.content.get(callback_data.id)
    original, final = app.content.revision_payloads(v.revision_id)
    await callback.answer()
    await send_payload(bot, actor.telegram_user_id, final or original)


@router.callback_query(JobCb.filter(F.a == "cx"))
async def cancel_request(callback: CallbackQuery, callback_data: JobCb, app) -> None:
    await callback.answer()
    await respond(callback, texts.CANCEL_CONFIRM, markup([[
        button(app.theme, texts.BTN_SILENT_CANCEL, JobCb(a="cxy", id=callback_data.id).pack(), icon="cancel",
               style=DANGER),
        button(app.theme, texts.BTN_BACK, JobCb(a="v", id=callback_data.id).pack(), icon="back")]]))


@router.callback_query(JobCb.filter(F.a == "cxy"))
async def cancel_confirm(callback: CallbackQuery, callback_data: JobCb, actor: Actor, app) -> None:
    if not app.jobs.cancellable(callback_data.id) or not app.content.cancel(actor.telegram_user_id, callback_data.id):
        await callback.answer(texts.ALREADY_HANDLED)
        return
    await callback.answer(texts.CANCEL_DONE)
    await respond(callback, texts.CANCEL_DONE + "\n\n" + detail_text(app, callback_data.id), markup([back_home_row(app)]))
