from aiogram.fsm.state import State, StatesGroup


class AdminReg(StatesGroup):
    waiting_id = State()
    waiting_name = State()


class DestReg(StatesGroup):
    waiting_chat = State()
    preview = State()
    renaming = State()


class PackReg(StatesGroup):
    waiting_link = State()
    preview = State()
    renaming = State()


class BuildFlow(StatesGroup):
    waiting_title = State()
    waiting_short_name = State()


class UiPackFlow(StatesGroup):
    waiting_link = State()
    preview = State()
