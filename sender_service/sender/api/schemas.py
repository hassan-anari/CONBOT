"""Hand-written JSON schemas for the OpenAPI document (validation itself lives in sender.payload)."""

ERROR_SCHEMA = {
    "type": "object", "required": ["error"],
    "properties": {"error": {"type": "object", "required": ["code", "message"], "properties": {
        "code": {"type": "string"}, "message": {"type": "string"},
        "retry_after": {"type": "integer"}, "details": {"type": "object"}}}},
}
ERROR_RESPONSES = {
    status: {"description": desc, "content": {"application/json": {"schema": ERROR_SCHEMA}}}
    for status, desc in ((400, "Bad request"), (401, "Missing/invalid API key"), (404, "Not found (or not owned)"),
                         (409, "Idempotency conflict"), (413, "Too large / quota"), (422, "Validation error"),
                         (429, "Rate limit / quota"), (503, "Sender account not ready"))
}
ENTITY_SCHEMA = {
    "type": "object", "required": ["type", "offset", "length"],
    "description": "Telegram entity; offset/length in UTF-16 code units.",
    "properties": {"type": {"type": "string", "enum": [
        "bold", "italic", "underline", "strikethrough", "spoiler", "code", "pre", "text_link", "custom_emoji",
        "blockquote", "expandable_blockquote", "url", "email", "mention", "hashtag", "cashtag", "bot_command",
        "phone_number", "bank_card"]},
        "offset": {"type": "integer"}, "length": {"type": "integer"}, "url": {"type": "string"},
        "language": {"type": "string"}, "custom_emoji_id": {"type": "string"}},
}
MEDIA_SCHEMA = {
    "type": "object", "required": ["type", "asset_id"],
    "properties": {"type": {"type": "string", "enum": ["photo", "video", "document", "audio", "voice", "animation",
                                                         "sticker", "video_note"]},
                   "asset_id": {"type": "string"}, "caption": {"type": "string"},
                   "entities": {"type": "array", "items": ENTITY_SCHEMA},
                   "attributes": {"type": "object", "description": "duration,width,height,supports_streaming,"
                                  "title,performer,file_name,mime_type,length,has_spoiler,emoji"}},
}
MESSAGE_SCHEMA = {"oneOf": [
    {"type": "object", "required": ["type", "text"], "properties": {
        "type": {"const": "text"}, "text": {"type": "string"},
        "entities": {"type": "array", "items": ENTITY_SCHEMA}, "link_preview": {"type": "boolean"}}},
    MEDIA_SCHEMA,
    {"type": "object", "required": ["type", "items"], "properties": {
        "type": {"const": "album"}, "items": {"type": "array", "minItems": 2, "maxItems": 10, "items": MEDIA_SCHEMA}}},
]}
JOB_BODY_SCHEMA = {
    "type": "object", "required": ["payload", "targets"],
    "properties": {
        "payload": {"type": "object", "required": ["messages"], "properties": {
            "messages": {"type": "array", "minItems": 1, "maxItems": 10, "items": MESSAGE_SCHEMA}}},
        "targets": {"type": "array", "items": {"type": "integer"}, "description": "Canonical chat ids"},
        "due_at": {"type": "string", "format": "date-time", "description": "UTC; omitted = immediate. A due_at in the past is accepted and delivered as soon as possible (late delivery is recorded, never dropped)."},
        "correlation_id": {"type": "string", "maxLength": 128},
        "hold": {"type": "boolean", "default": False,
                 "description": "Accept durably but do not dispatch until POST /v1/jobs/{id}/release"},
    },
}
JOB_EXAMPLE = {
    "payload": {"messages": [{"type": "text", "text": "سلام 👋",
                              "entities": [{"type": "custom_emoji", "offset": 5, "length": 2,
                                            "custom_emoji_id": "5368324170671202286"}]}]},
    "targets": [-1001234567890], "due_at": "2026-12-20T08:30:00Z", "correlation_id": "content-12-rev-3",
}
INSPECT_BODY_SCHEMA = {"type": "object", "required": ["chat"], "properties": {
    "chat": {"oneOf": [{"type": "integer"}, {"type": "string"}], "description": "chat id or @username"}}}
CANCEL_BODY_SCHEMA = {"type": "object", "properties": {
    "targets": {"type": "array", "items": {"type": "integer"}, "description": "Subset (revocation); omit = all"}}}
ACCOUNT_STATUS_SCHEMA = {"type": "object", "properties": {k: {"type": t} for k, t in (
    ("ready", "boolean"), ("connected", "boolean"), ("authorized", "boolean"), ("account_matches", "boolean"),
    ("premium", "boolean"), ("premium_ready", "boolean"), ("error", "string"), ("checked_at", "string"),
    ("flood_wait_until", "string"))}}
RELEASE_BODY_SCHEMA = {"type": "object", "properties": {
    "cancel_targets": {"type": "array", "items": {"type": "integer"},
                       "description": "Targets cancelled atomically with the release (no longer authorized)"}}}
