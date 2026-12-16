"""Persian UI copy (concise, RTL). Keep neutral wording toward content admins."""

from conbot.config import DEFAULT_UI_EMOJI_PACK

NO_ACCESS = "این ربات خصوصی است."
TEMPORARY_ERROR = "خطای موقت رخ داد. لطفاً دوباره تلاش کنید."
ALREADY_HANDLED = "این مورد قبلاً رسیدگی شده است."
STALE = "این دکمه دیگر معتبر نیست."
DENIED = "اجازه این کار را ندارید."
CANCELLED_FLOW = "لغو شد."
MAIN_ADMIN_HOME = "پنل مدیریت محتوا"
CONTENT_ADMIN_HOME = "منوی مدیر محتوا"
MAIN_ADMIN_HOME_INTRO = ("{icon} <b>پنل مدیریت محتوا</b>\n\n"
                         "از منوی پایین می‌توانید مقصدها، مدیران محتوا و پک‌های ایموجی را مدیریت کنید.\n"
                         "صف بررسی و کارهای جاری برای رسیدگی به محتوا و ارسال‌ها در دسترس است و "
                         "تاریخچه ارسال و وضعیت سیستم را نیز از همین منو ببینید.")
CONTENT_ADMIN_HOME_INTRO = ("{icon} <b>منوی مدیر محتوا</b>\n\n"
                            "برای شروع «محتوای جدید» را بزنید و محتوا را بفرستید: متن، عکس، ویدیو، سند، صدا، ویس، "
                            "گیف، استیکر، ویدیو مسیج یا آلبوم.\n"
                            "سپس یک پک ایموجی (یا بدون تبدیل) انتخاب کنید، پیش‌نمایش را ببینید و انتشار فوری یا "
                            "زمان‌بندی را برگزینید.\n"
                            "پس از ثبت، محتوا بسته به تنظیمات بررسی یا مستقیماً پذیرفته می‌شود؛ ثبت به معنای انتشار "
                            "قطعی نیست.\n"
                            "محتوای نیازمند اصلاح و سایر محتواهای شما از همین منو در دسترس است.")
MENU_PLACEHOLDER = "از منو انتخاب کنید"
NOTHING_TO_CANCEL = "عملیات فعالی برای لغو وجود ندارد."
HINT_HOME_CONTENT = "برای ارسال محتوای جدید، ابتدا «محتوای جدید» را از منو بزنید."
HINT_HOME_ADMIN = "لطفاً یکی از بخش‌های منو را انتخاب کنید."
HINT_IN_WORKFLOW = ("این پیام در مرحله فعلی پذیرفته نمی‌شود. با دکمه‌های پیام قبلی ادامه دهید، "
                    "یا با /cancel انصراف دهید و از منو دوباره شروع کنید.")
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
BTN_MODE_REVIEW = "تغییر حالت به: نیاز به بررسی"
BTN_MODE_FAST = "تغییر حالت به: ارسال سریع"
FILTER_LABELS = {"a": "فعال", "i": "غیرفعال", "r": "بایگانی"}
STATUS_LABELS = {"active": "فعال", "inactive": "غیرفعال", "archived": "بایگانی"}
MODE_LABELS = {"REVIEW_REQUIRED": "نیاز به بررسی (Review Required)", "FAST_FORWARD": "ارسال سریع (Fast Forward)"}
CHAT_TYPE_LABELS = {"channel": "کانال", "supergroup": "سوپرگروه", "group": "گروه"}

ADMINS_TITLE = "<b>مدیران محتوا</b> — {filter}"
ADMIN_ASK_ID = "شناسه عددی تلگرام مدیر محتوا را بفرستید."
ADMIN_ASK_NAME = "نام نمایشی این مدیر محتوا را بفرستید."
ADMIN_CREATED = "مدیر محتوا ثبت شد."
ADMIN_VIEW = ("{i_user} <b>اطلاعات مدیر محتوا</b>\n\n{i_label} نام: {name}\n{i_id} شناسه: {uid}\n"
              "{status_icon} وضعیت: {status}\n{i_settings} حالت: {mode}\n{i_destinations} تعداد مقصد: {count}")
ARCHIVE_CONFIRM = "آیا از بایگانی مطمئن هستید؟ این کار بازگشت‌پذیر نیست."
MODE_CHANGED = "حالت تغییر کرد (فقط برای محتوای جدید)."

DESTS_TITLE = "<b>مقصدها</b> — {filter}"
DEST_ASK_CHAT = ("شناسه کانال/گروه (مثل <code>-1001234567890</code>) یا @username را بفرستید.\n"
                 "ربات و حساب ارسال‌کننده هر دو باید مدیر با دسترسی ارسال باشند.")
DEST_INSPECTING = "در حال بررسی دسترسی‌ها…"
# DELTA-03: every line carries its semantic icon from the active Bot UI pack; rights states carry exactly one
# status icon (no ordinary emoji is baked into the RIGHT_* copy).
DEST_PREVIEW = ("{i_destinations} <b>پیش‌نمایش مقصد</b>\n\n{label_line}{i_info} عنوان تلگرام: {title}\n"
                "{i_type} نوع: {type}\n{i_id} شناسه: {chat_id}\n\n{i_settings} دسترسی‌ها\n"
                "{bot_icon} ربات: {bot}\n{sender_icon} حساب ارسال‌کننده: {sender}")
DEST_PREVIEW_LABEL_LINE = "{i_label} برچسب داخلی: {label}\n"
RIGHT_OK = "مدیر با دسترسی ارسال"
RIGHT_ADMIN_NO_POST = "مدیر است اما دسترسی ارسال ندارد"
RIGHT_NONE = "دسترسی کافی ندارد"
RIGHT_UNKNOWN = "قابل بررسی نیست"
RIGHT_ICONS = {"ok": "on", "fail": "off", "unknown": "warning"}
DEST_ASK_REG_LABEL = ("برچسب داخلی این مقصد را بفرستید (حداکثر ۶۴ نویسه؛ فقط داخل CONBOT نمایش داده می‌شود و عنوان "
                      "کانال/گروه تغییر نمی‌کند)، یا از عنوان اصلی تلگرام استفاده کنید.")
BTN_USE_TITLE = "استفاده از عنوان اصلی"
BTN_CHANGE_LABEL = "تغییر برچسب"
BTN_CONFIRM_REGISTER = "تأیید و ثبت"
DEST_CREATED = "مقصد ثبت شد. اکنون مدیران محتوا را تخصیص دهید."
DEST_VIEW = ("{i_destinations} <b>اطلاعات مقصد</b>\n\n{label_line}{i_label} عنوان: {title}\n{i_type} نوع: {type}\n"
             "{i_id} شناسه: {chat_id}\n{status_icon} وضعیت: {status}\n{i_admins} مدیران تخصیص‌یافته: {count}")
DEST_LABEL_LINE = "{i_label} برچسب داخلی: {label}\n"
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
PACK_VIEW = ("{i_packs} <b>اطلاعات پک ایموجی</b>\n\n{i_label} برچسب: {label}\n{i_info} عنوان: {title}\n"
             "{i_type} نوع: {kind}\n{i_info} تعداد: {count}\n{status_icon} وضعیت: {status}\n"
             "{i_confirm} پیش‌فرض محتوا: {default}\n{i_link} لینک: {link}\nنمونه‌ها:\n{samples}")
PACK_REGISTERED = "پک ثبت شد."
PACK_REMOVE_CONFIRM = "این پک از فهرست حذف می‌شود (سابقه حفظ می‌شود). ادامه می‌دهید؟"
PACK_ASK_LABEL = "برچسب داخلی جدید پک را بفرستید."
YES = "بله"
NO = "خیر"

BUILDER_KIND = "<b>ساخت پک جدید</b>\nنوع پک را انتخاب کنید. پک‌های تطبیقی و غیرتطبیقی قابل ترکیب نیستند."
BUILDER_SOURCES_SCREEN = ("{icon} <b>ساخت پک جدید — پک‌های منبع</b>\n"
                          "لینک یک یا چند پک ایموجی سفارشی را بفرستید (هر لینک در یک خط). می‌توانید بعداً لینک‌های "
                          "بیشتری اضافه کنید یا از پک‌های ثبت‌شده انتخاب کنید.\n"
                          "پک‌های منبع در کتابخانه ثبت نمی‌شوند؛ فقط پک نهایی ثبت می‌شود.\n\n"
                          "نوع: {kind}\n{sources}")
BUILDER_NO_SOURCES = "هنوز پک منبعی اضافه نشده است."
BUILDER_SOURCE_LINE = "• {title} (<code>{name}</code>) — {count} ایموجی"
BUILDER_ADDED = "پک «{name}» با {count} ایموجی اضافه شد."
BUILDER_LINK_ERROR = "{link}: {error}"
BUILDER_LIBRARY_TITLE = "انتخاب از پک‌های ثبت‌شده"
BTN_FROM_LIBRARY = "از پک‌های ثبت‌شده"
BTN_REMOVE_SOURCE = "حذف منبع: {title}"
KIND_UNSET = "با اولین پک منبع تعیین می‌شود"
BUILDER_PAGE = ("{icon} <b>انتخاب ایموجی‌ها</b>\nروی هر ایموجی بزنید تا انتخاب یا لغو شود.\n"
                "انتخاب‌شده: {count}\nمنبع این صفحه: {sources}\n{page}")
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

UI_ASK_LINK = ("لینک پک ایموجی جدید برای آیکون‌های ربات را بفرستید.\nپیش‌فرض: " + DEFAULT_UI_EMOJI_PACK)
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
    "duplicate_source": "این پک قبلاً به‌عنوان منبع اضافه شده است.",
    "duplicate_emoji": "این ایموجی قبلاً از منبع دیگری انتخاب شده است.",
    "too_many_sources": "حداکثر ۲۰ پک منبع مجاز است.",
    "no_sources": "ابتدا دست‌کم یک پک منبع اضافه کنید.",
    "ui_pack_no_icons": "هیچ آیکون معنایی در این پک یافت نشد.",
})

# ---- Phase 05: content workflow ----
BTN_NEW_CONTENT = "محتوای جدید"
BTN_MY_PENDING = "در انتظار بررسی"
BTN_MY_REVISION = "نیازمند اصلاح"
BTN_MY_ACCEPTED = "محتوای پذیرفته‌شده"
BTN_NO_CONVERSION = "بدون تبدیل"
BTN_EDIT_CONTENT = "ویرایش محتوا"
BTN_CHANGE_PACK = "تغییر پک"
BTN_ABANDON = "رها کردن"
BTN_SEND_NOW = "ارسال فوری"
BTN_SCHEDULE = "زمان‌بندی"
BTN_SUBMIT = "ثبت نهایی"
BTN_REVISE = "اصلاح محتوا"
BTN_APPROVE = "تأیید"
BTN_REJECT = "رد"
BTN_REVIEW_QUEUE = "صف بررسی"
BTN_NEW_TIME = "زمان جدید"

COMPOSE_ASK = ("محتوای خود را بفرستید (متن، عکس، ویدیو، سند، صدا، ویس، گیف، استیکر، ویدیو مسیج یا آلبوم).\n"
               "قالب‌بندی و ایموجی‌ها دقیقاً حفظ می‌شوند.")
COMPOSE_RECEIVED = "محتوا دریافت شد."
PACK_CHOOSE = "<b>انتخاب پک ایموجی</b>\nبرای تبدیل ایموجی‌ها به ایموجی پریمیوم یک پک را انتخاب کنید:\n\n{lines}"
PACK_CHOOSE_NONE = "<b>انتخاب پک ایموجی</b>\nپک فعالی موجود نیست؛ می‌توانید بدون تبدیل ادامه دهید."
PREVIEW_TITLE = "☝️ پیش‌نمایش دقیق انتشار ({conversion})."
CONVERSION_NONE = "بدون تبدیل"
CONVERSION_PACK = "پک: {label}"
TIME_CHOOSE = "زمان انتشار را انتخاب کنید."
ASK_DATE = "تاریخ شمسی را بفرستید (مثال: {example})."
ASK_TIME = "ساعت به وقت تهران را بفرستید (مثال: ۱۴:۳۰)."
SCHEDULE_SUMMARY = "زمان انتخاب‌شده: {when} (وقت تهران)\nثبت نهایی شود؟"
IMMEDIATE_SUMMARY = "انتشار فوری. ثبت نهایی شود؟"
SUBMITTED_REVIEW = "محتوای شما برای بررسی ثبت شد."
SUBMITTED_ACCEPTED = "محتوای شما ثبت شد."  # neutral: not a delivery claim
NO_TARGET_AUTHOR = "در حال حاضر امکان ثبت این محتوا وجود ندارد. لطفاً بعداً دوباره تلاش کنید."
NO_TARGET_ADMIN = "⚠️ مدیر محتوا «{name}» محتوایی ثبت کرد اما هیچ مقصد فعال تخصیص‌یافته‌ای ندارد."
ABANDONED = "پیش‌نویس رها شد."
REVIEW_CARD = ("{i_review} <b>بازبینی محتوا #{id}</b> — نسخه {rev}\n\n{i_user} نویسنده: {author} {uid}\n"
               "{i_schedule} زمان درخواستی: {when}\n{i_settings} حالت: نیاز به بررسی")
REVIEW_HANDLED = "\n\n✔️ رسیدگی شد."
ASK_REASON = "دلیل رد را بنویسید (الزامی)."
REJECTED_DONE = "رد شد و برای اصلاح به نویسنده بازگشت."
APPROVED_DONE = "تأیید شد."
APPROVED_LATE_ADMIN = "تأیید شد؛ زمان درخواستی گذشته بود و از نویسنده زمان جدید خواسته شد."
AUTHOR_REJECTED = "<b>محتوای #{id} نیاز به اصلاح دارد.</b>\nتوضیح بازبین:\n{reason}"
AUTHOR_ACCEPTED = "محتوای #{id} پذیرفته شد."
AUTHOR_NEW_TIME = "زمان انتخاب‌شده برای محتوای #{id} گذشته است. لطفاً ارسال فوری یا زمان جدید را انتخاب کنید."
WHEN_IMMEDIATE = "فوری"
LIST_TITLES = {"p": "در انتظار بررسی", "r": "نیازمند اصلاح", "a": "محتوای پذیرفته‌شده"}
AUTHOR_STATUS = {"pending_review": "در انتظار بررسی", "revision_required": "نیازمند اصلاح",
                 "awaiting_new_time": "نیازمند زمان جدید", "approved": "پذیرفته‌شده", "draft": "پیش‌نویس"}
CONTENT_ITEM = "#{id} — نسخه {rev} — {status}"
CONTENT_DETAIL = "{i_info} <b>محتوای #{id}</b>\n\n{i_edit} نسخه: {rev}\n{i_pending} وضعیت: {status}\n{i_schedule} زمان: {when}"
REVIEW_QUEUE_TITLE = "<b>صف بررسی</b>"
REVIEW_QUEUE_TITLE_PLAIN = "صف بررسی"

ERRORS.update({
    "unsupported_type": "این نوع پیام قابل بازتولید دقیق نیست و پذیرفته نمی‌شود.",
    "unsupported_layout": "نمایش کپشن بالای رسانه پشتیبانی نمی‌شود.",
    "unsupported_entity": "این پیام شامل قالب‌بندی غیرقابل بازتولید (مثل منشن کاربر بدون نام کاربری) است.",
    "unsupported_album": "ترکیب این آلبوم پشتیبانی نمی‌شود.",
    "multiple_messages": "لطفاً فقط یک پیام یا یک آلبوم بفرستید.",
    "media_too_large": "حجم فایل بیش از حد مجاز پیکربندی‌شده برای دریافت است.",
    "media_download_failed": "دریافت فایل ناموفق بود. دوباره بفرستید.",
    "empty_content": "محتوایی دریافت نشد.",
    "pack_unavailable": "این پک دیگر در دسترس نیست.",
    "invalid_format": "قالب تاریخ نادرست است. مثال: ۱۴۰۵/۱۰/۰۱",
    "invalid_year": "سال نامعتبر است.",
    "invalid_month": "ماه نامعتبر است.",
    "invalid_day": "روز در این ماه وجود ندارد.",
    "invalid_time_format": "قالب ساعت نادرست است. مثال: ۰۹:۰۵",
    "invalid_time": "ساعت نامعتبر است.",
    "nonexistent_local_time": "این ساعت در وقت تهران وجود ندارد.",
    "past_time": "زمان انتخاب‌شده گذشته یا خیلی نزدیک است. زمان دیگری انتخاب کنید.",
    "reason_required": "نوشتن دلیل رد الزامی است.",
    "stale": "این مورد قبلاً رسیدگی شده یا دیگر معتبر نیست.",
    "preview_failed": "نمایش پیش‌نمایش ممکن نشد؛ محتوا بدون تغییر ارسال نمی‌شود.",
})

# ---- Phase 06: jobs / delivery ----
BTN_CURRENT_JOBS = "کارهای جاری"
BTN_HISTORY = "تاریخچه ارسال"
BTN_SHOW_CONTENT = "نمایش محتوا"
BTN_SILENT_CANCEL = "لغو بی‌صدا"
JOBS_CURRENT_TITLE = "<b>کارهای جاری</b>"
JOBS_HISTORY_TITLE = "<b>تاریخچه ارسال</b> (فقط خواندنی)"
JOBS_CURRENT_TITLE_PLAIN = "کارهای جاری"
JOBS_HISTORY_TITLE_PLAIN = "تاریخچه ارسال (فقط خواندنی)"
JOB_DETAIL = ("{i_jobs} <b>محتوای #{id}</b>\n\n{i_user} نویسنده: {author}\n{i_edit} نسخه: {rev}\n{i_settings} حالت: {mode}\n"
              "{i_pending} وضعیت: {status}\n{i_schedule} زمان: {when}")
JOB_HANDOFF = "\n\n<b>ارسال</b> — وضعیت: {state}{sender}"
JOB_TARGET = "\n• {label}: {state}{ids}{err}"
CANCEL_CONFIRM = ("بخش‌های ارسال‌نشده لغو می‌شوند. پیام‌های منتشرشده حذف نمی‌شوند و به نویسنده اطلاعی داده "
                  "نمی‌شود. ادامه می‌دهید؟")
CANCEL_DONE = "لغو ثبت شد."
ADMIN_STATUS = {"draft": "پیش‌نویس", "pending_review": "در انتظار بررسی", "revision_required": "نیازمند اصلاح",
                "awaiting_new_time": "نیازمند زمان جدید", "approved": "تأییدشده", "cancelled": "لغوشده",
                "abandoned": "رهاشده"}
HANDOFF_STATES = {"pending": "در صف تحویل", "accepted": "تحویل سرویس ارسال", "cancelled": "لغوشده",
                  "reconcile": "نیازمند بررسی (تعارض شناسه یکتایی)", "expired": "منقضی (قدیمی)",
                  "failed": "ناموفق"}
TARGET_STATES = {"pending": "در انتظار", "queued": "در صف", "scheduled": "زمان‌بندی‌شده", "sending": "در حال ارسال",
                 "retry_wait": "در انتظار تلاش مجدد", "held": "در انتظار تأیید نهایی ارسال", "sent": "ارسال شد", "failed": "ناموفق", "cancelled": "لغوشده",
                 "delivery_unknown": "نامشخص (بدون ارسال مجدد)", "in_progress": "در جریان", "partial": "ارسال جزئی",
                 "mixed": "نتیجه ترکیبی"}
HANDOFF_FAILED_ALERT = "⚠️ تحویل محتوای #{id} به سرویس ارسال ناموفق بود."
JOB_DUE_LINE = "\nزمان برنامه‌ریزی‌شده اصلی: {due}"
JOB_DELAY = " — تأخیر {minutes} دقیقه"
ADMIN_ALERTS = {
    "handoff_failed": "⚠️ تحویل محتوای #{id} به سرویس ارسال رد شد ({code}).",
    "reconcile_required": ("⚠️ محتوای #{id}: سرویس ارسال تعارض شناسه یکتایی گزارش کرد. هیچ کار جایگزینی ساخته "
                           "نشد؛ آن را در «کارهای جاری» بررسی یا لغو کنید."),
    "target_failed": "⚠️ محتوای #{id}: ارسال به مقصد {chat} ناموفق بود — {reason}",
    "target_delivery_unknown": ("⚠️ محتوای #{id}: نتیجه ارسال به مقصد {chat} نامشخص است ({reason})؛ "
                                "خودکار دوباره ارسال نمی‌شود. کانال را بررسی کنید."),
    "target_retry_wait": "⚠️ محتوای #{id}: ارسال به مقصد {chat} متوقف و در انتظار است — {reason}",
}
ALERT_REASONS = {
    "premium_unavailable": "پریمیوم حساب ارسال‌کننده در دسترس نیست (ایموجی سفارشی حذف نمی‌شود)",
    "premium_unverified": "وضعیت پریمیوم قابل تأیید نیست؛ ارسال نگه داشته شد",
    "session_unavailable": "نشست حساب ارسال‌کننده معتبر نیست",
    "no_post_rights": "حساب ارسال‌کننده دسترسی انتشار ندارد",
    "chat_not_found": "مقصد در دسترس نیست",
    "dispatch_timeout": "پاسخ تلگرام دیر رسید",
}
ALBUM_RECEIVED = "آلبوم با {count} مورد دریافت شد."
ALBUM_UPDATED = ("بخش جدیدی از آلبوم رسید؛ آلبوم اکنون {count} مورد دارد. پیش‌نمایش و تأییدهای قبلی "
                 "نامعتبر شدند؛ لطفاً دوباره انتخاب کنید.")
ALBUM_LATE = ("{count} بخش از آلبوم پس از ثبت محتوا رسید و به آن اضافه نشد. در صورت نیاز آن را به‌عنوان "
              "محتوای جدید بفرستید.")
ALBUM_FAILED = "دریافت کامل آلبوم ممکن نشد. لطفاً آلبوم را دوباره بفرستید."
ERRORS.update({
    "media_too_large_cloud": ("حجم فایل بیش از ۲۰ مگابایت است؛ Bot API ابری تلگرام فایل بزرگ‌تر را به ربات "
                              "تحویل نمی‌دهد."),
    "local_files_not_configured": "دریافت فایل از سرور Bot API محلی پیکربندی نشده است. به مدیر اطلاع دهید.",
    "local_path_rejected": "مسیر فایل سرور Bot API محلی مجاز نیست. به مدیر اطلاع دهید.",
})
