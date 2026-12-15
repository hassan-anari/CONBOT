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
