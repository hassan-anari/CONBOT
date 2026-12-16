from aiogram.fsm.state import State, StatesGroup


class AdminReg(StatesGroup):
    waiting_id = State()
    waiting_name = State()


class DestReg(StatesGroup):
    waiting_chat = State()
    waiting_label = State()  # DELTA-04: inspected and eligible, waiting for the internal label
    preview = State()
    renaming = State()


class PackReg(StatesGroup):
    waiting_link = State()
    preview = State()
    renaming = State()


class BuildFlow(StatesGroup):
    waiting_links = State()
    waiting_title = State()
    waiting_short_name = State()


class UiPackFlow(StatesGroup):
    waiting_link = State()
    preview = State()


class Compose(StatesGroup):
    waiting_content = State()
    choosing_pack = State()
    previewing = State()
    choosing_time = State()
    waiting_date = State()
    waiting_time = State()
    confirming = State()


class ReviewFlow(StatesGroup):
    waiting_reason = State()
