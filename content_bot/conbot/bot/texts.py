"""Persian UI copy (concise, RTL). Keep neutral wording toward content admins."""

NO_ACCESS = "این ربات خصوصی است."
TEMPORARY_ERROR = "خطای موقت رخ داد. لطفاً دوباره تلاش کنید."
ALREADY_HANDLED = "این مورد قبلاً رسیدگی شده است."
STALE = "این دکمه دیگر معتبر نیست."
DENIED = "اجازه این کار را ندارید."
CANCELLED_FLOW = "لغو شد."
MAIN_ADMIN_HOME = "منوی مدیر اصلی"
CONTENT_ADMIN_HOME = "منوی مدیر محتوا"
SYSTEM_STATUS_TITLE = "وضعیت سیستم"
STATUS_OK = "سالم"
STATUS_FAIL = "ناموفق"
STATUS_UNKNOWN = "نامشخص"
PAGE = "صفحه {page} از {pages}"
EMPTY_LIST = "موردی وجود ندارد."

BTN_HOME = "خانه"
BTN_BACK = "بازگشت"
BTN_NEXT = "بعدی"
BTN_PREV = "قبلی"
BTN_CANCEL = "انصراف"
BTN_CONFIRM = "تأیید"
BTN_STATUS = "وضعیت سیستم"
BTN_REFRESH = "بروزرسانی"

# ---- Phase 03: administration ----
BTN_ADMINS = "مدیران محتوا"
BTN_DESTINATIONS = "مقصدها"
BTN_ADD_ADMIN = "افزودن مدیر محتوا"
BTN_ADD_DEST = "افزودن مقصد"
BTN_ACTIVATE = "فعال‌سازی"
BTN_DEACTIVATE = "غیرفعال‌سازی"
BTN_ARCHIVE = "بایگانی"
BTN_RENAME = "تغییر برچسب"
BTN_REVERIFY = "بررسی مجدد دسترسی"
BTN_ASSIGN_ADMINS = "مدیران تخصیص‌یافته"
BTN_ASSIGN_DESTS = "مقصدهای تخصیص‌یافته"
BTN_MODE_REVIEW = "حالت: نیاز به بررسی"
BTN_MODE_FAST = "حالت: ارسال سریع"
FILTER_LABELS = {"a": "فعال", "i": "غیرفعال", "r": "بایگانی"}
STATUS_LABELS = {"active": "فعال", "inactive": "غیرفعال", "archived": "بایگانی"}
MODE_LABELS = {"REVIEW_REQUIRED": "نیاز به بررسی (Review Required)", "FAST_FORWARD": "ارسال سریع (Fast Forward)"}
CHAT_TYPE_LABELS = {"channel": "کانال", "supergroup": "سوپرگروه", "group": "گروه"}

ADMINS_TITLE = "<b>مدیران محتوا</b> — {filter}"
ADMIN_ASK_ID = "شناسه عددی تلگرام مدیر محتوا را بفرستید."
ADMIN_ASK_NAME = "نام نمایشی این مدیر محتوا را بفرستید."
ADMIN_CREATED = "مدیر محتوا ثبت شد."
ADMIN_VIEW = ("<b>{name}</b>\nشناسه: {uid}\nوضعیت: {status}\nحالت: {mode}\nتعداد مقصد: {count}")
ARCHIVE_CONFIRM = "آیا از بایگانی مطمئن هستید؟ این کار بازگشت‌پذیر نیست."
MODE_CHANGED = "حالت تغییر کرد (فقط برای محتوای جدید)."

DESTS_TITLE = "<b>مقصدها</b> — {filter}"
DEST_ASK_CHAT = ("شناسه کانال/گروه (مثل <code>-1001234567890</code>) یا @username را بفرستید.\n"
                 "ربات و حساب ارسال‌کننده هر دو باید مدیر با دسترسی ارسال باشند.")
DEST_INSPECTING = "در حال بررسی دسترسی‌ها…"
DEST_PREVIEW = ("<b>پیش‌نمایش مقصد</b>\nعنوان: {title}\nنوع: {type}\nشناسه: {chat_id}\n"
                "ربات: {bot}\nحساب ارسال‌کننده: {sender}")
RIGHT_OK = "مدیر با دسترسی ارسال ✅"
RIGHT_ADMIN_NO_POST = "مدیر است اما دسترسی ارسال ندارد ❌"
RIGHT_NONE = "دسترسی کافی ندارد ❌"
RIGHT_UNKNOWN = "قابل بررسی نیست ❌"
DEST_CREATED = "مقصد ثبت شد. اکنون مدیران محتوا را تخصیص دهید."
DEST_VIEW = ("<b>{label}</b>\nعنوان: {title}\nنوع: {type}\nشناسه: {chat_id}\nوضعیت: {status}\n"
             "مدیران تخصیص‌یافته: {count}")
DEST_ASK_LABEL = "برچسب داخلی جدید را بفرستید."
DEST_REVERIFIED = "دسترسی‌ها دوباره بررسی شد."
ASSIGN_TITLE_DEST = "<b>تخصیص مدیران به «{label}»</b>\nبرای افزودن/حذف لمس کنید."
ASSIGN_TITLE_ADMIN = "<b>تخصیص مقصدها به «{name}»</b>\nبرای افزودن/حذف لمس کنید."
UNASSIGN_CONFIRM = "حذف این تخصیص ارسال‌های هنوز انجام‌نشده به این مقصد را متوقف می‌کند. ادامه می‌دهید؟"
DONE = "انجام شد."

ERRORS = {
    "invalid_user_id": "شناسه عددی معتبر نیست.",
    "invalid_name": "نام باید بین ۱ تا ۶۴ نویسه باشد.",
    "duplicate_admin": "این کاربر قبلاً ثبت شده است.",
    "is_main_admin": "مدیران اصلی را نمی‌توان مدیر محتوا ثبت کرد.",
    "invalid_chat_id": "شناسه یا نام کاربری معتبر نیست.",
    "private_chat": "گفتگوی خصوصی کاربر نمی‌تواند مقصد باشد.",
    "bot_cannot_access": "ربات به این گفتگو دسترسی ندارد. ابتدا ربات را مدیر کنید.",
    "duplicate_destination": "این مقصد قبلاً ثبت شده است.",
    "insufficient_rights": "دسترسی ربات یا حساب ارسال‌کننده کافی نیست؛ ثبت انجام نشد.",
    "invalid_label": "برچسب باید بین ۱ تا ۶۴ نویسه باشد.",
    "invalid_transition": "این تغییر وضعیت مجاز نیست.",
    "not_found": "مورد یافت نشد.",
}

# ---- Phase 04: emoji packs & UI ----
BTN_PACKS = "پک‌های ایموجی"
BTN_ADD_PACK = "ثبت پک"
BTN_BUILDER = "ساخت پک جدید"
BTN_SET_DEFAULT = "پیش‌فرض محتوا"
BTN_REMOVE = "حذف از فهرست"
BTN_ADAPTIVE = "تطبیقی (Adaptive)"
BTN_NON_ADAPTIVE = "غیرتطبیقی (Non-Adaptive)"
BTN_SOURCES_DONE = "ادامه: انتخاب ایموجی‌ها"
BTN_SELECTION_DONE = "ادامه"
BTN_CREATE = "ساخت پک"
BTN_RETRY = "تلاش مجدد"
BTN_RESET_DEFAULT = "بازگشت به پیش‌فرض"
KIND_LABELS = {"adaptive": "تطبیقی (Adaptive)", "non_adaptive": "غیرتطبیقی (Non-Adaptive)"}
PACK_STATUS = {"active": "فعال", "inactive": "غیرفعال", "removed": "حذف‌شده از فهرست"}
FILTER_PACK = {"a": "فعال", "i": "غیرفعال", "r": "حذف‌شده"}
PACKS_TITLE = "<b>پک‌های ایموجی</b> — {filter}"
PACK_ASK_LINK = "لینک پک ایموجی (مثل https://t.me/addemoji/NAME) را بفرستید."
PACK_PREVIEW = "<b>{title}</b>\nنوع: {kind}\nتعداد: {count}\nنمونه‌ها:\n{samples}"
PACK_VIEW = ("<b>{label}</b>\nعنوان: {title}\nنوع: {kind}\nتعداد: {count}\nوضعیت: {status}\n"
             "پیش‌فرض محتوا: {default}\nلینک: {link}\nنمونه‌ها:\n{samples}")
PACK_REGISTERED = "پک ثبت شد."
PACK_REMOVE_CONFIRM = "این پک از فهرست حذف می‌شود (سابقه حفظ می‌شود). ادامه می‌دهید؟"
PACK_ASK_LABEL = "برچسب داخلی جدید پک را بفرستید."
YES = "بله"
NO = "خیر"

BUILDER_KIND = "<b>ساخت پک جدید</b>\nنوع پک را انتخاب کنید. پک‌های تطبیقی و غیرتطبیقی قابل ترکیب نیستند."
BUILDER_SOURCES = "<b>پک‌های منبع ({kind})</b>\nیک یا چند پک را انتخاب کنید."
BUILDER_PAGE = "<b>انتخاب ایموجی‌ها</b> — انتخاب‌شده: {count}\n{lines}\n{page}"
BUILDER_CONFLICT = ("<b>تداخل نگاشت</b>\nچند ایموجی سفارشی برای «{emoji}» انتخاب شده است.\n"
                    "کدام برای تبدیل استفاده شود؟\n{lines}")
BUILDER_ASK_TITLE = "عنوان پک جدید را بفرستید (حداکثر ۶۴ نویسه)."
BUILDER_ASK_NAME = ("نام کوتاه لاتین پک را بفرستید (حروف/عدد/زیرخط، با حرف شروع شود).\n"
                    "نام نهایی: <code>NAME_by_{bot}</code>")
BUILDER_PREVIEW = ("<b>پیش‌نمایش پک</b>\nعنوان: {title}\nنام: <code>{name}</code>\nنوع: {kind}\nتعداد: {count}\n"
                   "مالک: حساب پریمیوم تنظیم‌شده\n{samples}\n\n"
                   "با تأیید، شما اعلام می‌کنید که مجوز استفاده از این طرح‌ها را دارید.")
BUILDER_CREATING = "در حال ساخت پک در تلگرام…"
BUILDER_CREATED = "پک ساخته، بررسی و ثبت شد:\n{link}"
BUILDER_FAILED = "ساخت پک ناموفق بود ({code}). می‌توانید با خیال راحت دوباره تلاش کنید."

UI_ASK_LINK = ("لینک پک ایموجی جدید برای آیکون‌های ربات را بفرستید.\nپیش‌فرض: https://t.me/addemoji/tgmacicons")
UI_PREVIEW = "<b>پیش‌نمایش آیکون‌ها</b> ({count} آیکون)\n{lines}\n\nپک فعلی تا تأیید تغییر نمی‌کند."
UI_APPLIED = "پک آیکون ربات فعال شد."
UI_RESET_DONE = "پک آیکون ربات به پیش‌فرض بازگشت."
UI_INVALID = "پک نامعتبر است؛ پک فعلی بدون تغییر ماند."

ERRORS.update({
    "invalid_pack_link": "لینک پک معتبر نیست.",
    "pack_not_found": "پک یافت نشد.",
    "not_custom_emoji_pack": "این پک، پک ایموجی سفارشی نیست.",
    "pack_empty": "پک خالی است.",
    "mixed_pack": "این پک ترکیبی از ایموجی تطبیقی و غیرتطبیقی است و پذیرفته نمی‌شود.",
    "duplicate_pack": "این پک قبلاً ثبت شده است.",
    "mixed_kinds": "ترکیب پک‌های تطبیقی و غیرتطبیقی مجاز نیست.",
    "too_many": "حداکثر ۲۰۰ ایموجی قابل انتخاب است.",
    "invalid_title": "عنوان معتبر نیست.",
    "invalid_short_name": "نام کوتاه معتبر نیست.",
    "empty_selection": "هیچ ایموجی انتخاب نشده است.",
    "unresolved_conflicts": "ابتدا تداخل‌های نگاشت را رفع کنید.",
    "missing_identity": "عنوان و نام پک لازم است.",
    "build_locked": "این ساخت دیگر قابل ویرایش نیست.",
    "ui_pack_no_icons": "هیچ آیکون معنایی در این پک یافت نشد.",
})
