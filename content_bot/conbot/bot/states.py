from aiogram.fsm.state import State, StatesGroup


class AdminReg(StatesGroup):
    waiting_id = State()
    waiting_name = State()


class DestReg(StatesGroup):
    waiting_chat = State()
    preview = State()
    renaming = State()
