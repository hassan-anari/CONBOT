"""Jalali (Solar Hijri) calendar and Asia/Tehran time helpers. UTC is used internally."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

TEHRAN = ZoneInfo("Asia/Tehran")
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_DATE = re.compile(r"^\s*(\d{4})\s*[/\-.]\s*(\d{1,2})\s*[/\-.]\s*(\d{1,2})\s*$")
_TIME = re.compile(r"^\s*(\d{1,2})\s*[:٫.]\s*(\d{2})\s*$")
MONTH_NAMES = ("فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
               "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند")


class JalaliError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def normalize_digits(value: str) -> str:
    return value.translate(_DIGITS)


def gregorian_to_jalali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    g_d_m = (0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334)
    gy2 = gy + 1 if gm > 2 else gy
    days = 355666 + 365 * gy + (gy2 + 3) // 4 - (gy2 + 99) // 100 + (gy2 + 399) // 400 + gd + g_d_m[gm - 1]
    jy = -1595 + 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm, jd = 1 + days // 31, 1 + days % 31
    else:
        jm, jd = 7 + (days - 186) // 30, 1 + (days - 186) % 30
    return jy, jm, jd


def jalali_to_gregorian(jy: int, jm: int, jd: int) -> tuple[int, int, int]:
    jy += 1595
    days = -355668 + 365 * jy + (jy // 33) * 8 + ((jy % 33) + 3) // 4 + jd
    days += (jm - 1) * 31 if jm < 7 else (jm - 7) * 30 + 186
    gy = 400 * (days // 146097)
    days %= 146097
    if days > 36524:
        days -= 1
        gy += 100 * (days // 36524)
        days %= 36524
        if days >= 365:
            days += 1
    gy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        gy += (days - 1) // 365
        days = (days - 1) % 365
    gd = days + 1
    leap = (gy % 4 == 0 and gy % 100 != 0) or gy % 400 == 0
    month_days = (0, 31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
    gm = 0
    while gm < 13 and gd > month_days[gm]:
        gd -= month_days[gm]
        gm += 1
    return gy, gm, gd


def is_jalali_leap(jy: int) -> bool:
    gy, gm, gd = jalali_to_gregorian(jy, 12, 30)
    return gregorian_to_jalali(gy, gm, gd) == (jy, 12, 30)


def jalali_month_length(jy: int, jm: int) -> int:
    if 1 <= jm <= 6:
        return 31
    if 7 <= jm <= 11:
        return 30
    if jm == 12:
        return 30 if is_jalali_leap(jy) else 29
    raise JalaliError("invalid_month")


@dataclass(frozen=True, slots=True)
class JalaliDate:
    year: int
    month: int
    day: int

    def to_gregorian(self) -> date:
        return date(*jalali_to_gregorian(self.year, self.month, self.day))


def parse_jalali_date(raw: str) -> JalaliDate:
    match = _DATE.match(normalize_digits(raw or ""))
    if not match:
        raise JalaliError("invalid_format")
    jy, jm, jd = (int(x) for x in match.groups())
    if not 1300 <= jy <= 1500:
        raise JalaliError("invalid_year")
    if not 1 <= jm <= 12:
        raise JalaliError("invalid_month")
    if not 1 <= jd <= jalali_month_length(jy, jm):
        raise JalaliError("invalid_day")
    return JalaliDate(jy, jm, jd)


def parse_time(raw: str) -> time:
    match = _TIME.match(normalize_digits(raw or ""))
    if not match:
        raise JalaliError("invalid_time_format")
    hour, minute = int(match.group(1)), int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise JalaliError("invalid_time")
    return time(hour, minute)


def tehran_to_utc(jdate: JalaliDate, at: time) -> datetime:
    local = datetime.combine(jdate.to_gregorian(), at).replace(tzinfo=TEHRAN)
    # Round-trip to reject non-existent local times (historic DST gaps).
    back = local.astimezone(timezone.utc).astimezone(TEHRAN)
    if (back.hour, back.minute) != (at.hour, at.minute):
        raise JalaliError("nonexistent_local_time")
    return local.astimezone(timezone.utc)


MIN_SCHEDULE_LEAD = timedelta(minutes=1)


def validate_future(due_utc: datetime, now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    if due_utc <= now + MIN_SCHEDULE_LEAD:
        raise JalaliError("past_time")
    return due_utc


def utc_to_tehran_parts(value: datetime) -> tuple[int, int, int, int, int]:
    local = value.astimezone(TEHRAN)
    jy, jm, jd = gregorian_to_jalali(local.year, local.month, local.day)
    return jy, jm, jd, local.hour, local.minute
