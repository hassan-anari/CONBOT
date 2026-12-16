"""Sender API v1 (FastAPI). Bearer API key identifies the client; every resource is client-scoped."""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, File, Form, Header, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from sender import API_VERSION, __version__
from sender.account import AccountMonitor
from sender.api.schemas import (
    ACCOUNT_STATUS_SCHEMA,
    CANCEL_BODY_SCHEMA,
    ERROR_RESPONSES,
    INSPECT_BODY_SCHEMA,
    JOB_BODY_SCHEMA,
    JOB_EXAMPLE,
    RELEASE_BODY_SCHEMA,
)
from sender.config import ClientConfig, Settings
from sender.db import create_db_engine, create_session_factory
from sender.errors import ApiError
from sender.service import SenderCore
from sender.spool import Spool
from sender.transport.base import FloodWait, PermanentError, SessionUnavailable, Transport
from sender.worker import DeliveryWorker

LOGGER = logging.getLogger("sender.api")


def _envelope(status: int, code: str, message: str, retry_after: int | None = None,
              details: dict | None = None) -> JSONResponse:
    body: dict[str, Any] = {"error": {"code": code, "message": message}}
    if retry_after is not None:
        body["error"]["retry_after"] = retry_after
    if details:
        body["error"]["details"] = details
    headers = {"Retry-After": str(retry_after)} if retry_after is not None else None
    return JSONResponse(body, status_code=status, headers=headers)


def build_transport(settings: Settings) -> Transport:
    if settings.transport == "fake":
        from sender.transport.fake import FakeTransport

        return FakeTransport(settings.fake_transport_state, settings.expected_sender_telegram_id)
    from sender.transport.telethon_transport import TelethonTransport

    return TelethonTransport(settings.telegram_api_id, settings.telegram_api_hash,  # type: ignore[arg-type]
                             settings.telegram_session_path, settings.expected_sender_telegram_id)  # type: ignore[arg-type]


def create_app(settings: Settings, transport: Transport | None = None, *, run_background: bool = True) -> FastAPI:
    engine = create_db_engine(settings.database_url)
    sessions = create_session_factory(engine)
    spool = Spool(settings.spool_path)
    core = SenderCore(settings, sessions, spool)
    transport = transport or build_transport(settings)
    monitor = AccountMonitor(transport, core, settings.account_check_interval_seconds)
    worker = DeliveryWorker(core, transport, monitor, concurrency=settings.worker_concurrency,
                            max_attempts=settings.max_send_attempts, poll_seconds=settings.poll_interval_seconds)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        spool.init()
        stats = core.recover_interrupted()
        if any(stats.values()):
            LOGGER.warning("startup recovery requeued=%s unknown=%s cancelled=%s",
                           stats["requeued"], stats["unknown"], stats["cancelled"])
        stop = asyncio.Event()
        tasks: list[asyncio.Task] = []
        await monitor.refresh()
        if run_background:
            tasks.append(asyncio.create_task(monitor.run(stop)))
            tasks.append(asyncio.create_task(worker.run(stop)))
            tasks.append(asyncio.create_task(_cleanup_loop(core, stop)))
        app.state.stop = stop
        try:
            yield
        finally:
            stop.set()
            for task in tasks:
                with contextlib.suppress(asyncio.TimeoutError, asyncio.CancelledError):
                    await asyncio.wait_for(task, timeout=35)
            with contextlib.suppress(Exception):
                await transport.stop()
            engine.dispose()

    app = FastAPI(title="CONBOT Sender Service API", version=__version__, lifespan=lifespan,
                  description=_DESCRIPTION)
    app.state.settings = settings
    app.state.core = core
    app.state.worker = worker
    app.state.monitor = monitor
    app.state.transport = transport

    @app.exception_handler(ApiError)
    async def _api_error(_request: Request, exc: ApiError):
        return _envelope(exc.status, exc.code, exc.message, exc.retry_after, exc.details)

    @app.exception_handler(RequestValidationError)
    async def _validation(_request: Request, exc: RequestValidationError):
        return _envelope(422, "validation_error", "request validation failed",
                         details={"fields": [".".join(str(p) for p in e.get("loc", ())) for e in exc.errors()]})

    @app.exception_handler(StarletteHTTPException)
    async def _http(_request: Request, exc: StarletteHTTPException):
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        return _envelope(exc.status_code, code, str(exc.detail))

    @app.exception_handler(Exception)
    async def _unexpected(_request: Request, exc: Exception):
        LOGGER.error("unhandled error: %s", type(exc).__name__)
        return _envelope(500, "internal_error", "internal error")

    def authenticate(authorization: str | None = Header(default=None)) -> ClientConfig:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise ApiError(401, "unauthorized", "missing bearer API key")
        key = authorization[7:].strip()
        client = settings.client_by_hash(hashlib.sha256(key.encode()).hexdigest()) if key else None
        if client is None:
            raise ApiError(401, "unauthorized", "invalid API key")
        return client

    @app.get("/health", tags=["system"], summary="Non-sensitive liveness/readiness")
    async def health() -> dict:
        return {"status": "ok", "api_version": API_VERSION, "version": __version__,
                "sender_ready": monitor.status.ready}

    @app.get("/v1/account/status", tags=["account"], responses=ERROR_RESPONSES,
             summary="Connection and Premium readiness of the Sender account",
             openapi_extra={"responses": {"200": {"content": {"application/json": {"schema": ACCOUNT_STATUS_SCHEMA}}}}})
    async def account_status(refresh: bool = Query(False), _client: ClientConfig = Depends(authenticate)) -> dict:
        status = await (monitor.refresh() if refresh else monitor.fresh())
        return status.view(core.flood_wait_until())

    @app.post("/v1/destinations/inspect", tags=["destinations"], responses=ERROR_RESPONSES,
              summary="Canonical chat id, title/type and Sender admin/post rights",
              openapi_extra={"requestBody": {"required": True, "content": {"application/json": {"schema": INSPECT_BODY_SCHEMA}}}})
    async def inspect_destination(request: Request, _client: ClientConfig = Depends(authenticate)) -> dict:
        body = await _json(request)
        chat = body.get("chat") if isinstance(body, dict) else None
        if isinstance(chat, bool) or not isinstance(chat, (int, str)) or chat in ("", 0):
            raise ApiError(422, "validation_error", "chat must be a chat id or @username")
        if isinstance(chat, str):
            chat = chat.strip()
            if chat.lstrip("-").isdigit():
                chat = int(chat)
            elif not chat.startswith("@") or len(chat) > 64:
                raise ApiError(422, "validation_error", "chat must be a numeric id or @username")
        status = await monitor.fresh()
        if not status.ready:
            raise ApiError(503, "account_not_ready", "sender account is not ready", retry_after=60,
                           details={"reason": status.error_code})
        try:
            info = await transport.inspect(chat)
        except FloodWait as exc:
            raise ApiError(429, "flood_wait", "Telegram rate limit", retry_after=exc.seconds)
        except PermanentError as exc:
            raise ApiError(422, exc.code, "destination cannot be used")
        except SessionUnavailable as exc:
            raise ApiError(503, "account_not_ready", "sender account is not ready", details={"reason": exc.code})
        return {"chat_id": info.chat_id, "title": info.title, "type": info.chat_type,
                "sender_is_admin": info.is_admin, "sender_can_post": info.can_post,
                "usable": info.is_admin and info.can_post}

    @app.post("/v1/assets", tags=["assets"], status_code=201, responses=ERROR_RESPONSES,
              summary="Upload media bytes (multipart) into the durable spool")
    def upload_asset(file: UploadFile = File(...), mime_type: str | None = Form(None),
                     file_name: str | None = Form(None), sha256: str | None = Form(None),
                     client: ClientConfig = Depends(authenticate)) -> dict:
        try:
            return core.create_asset(client, file.file, mime_type=mime_type or file.content_type,
                                     file_name=file_name or file.filename, expected_sha256=sha256)
        finally:
            file.file.close()

    @app.post("/v1/jobs", tags=["jobs"], status_code=201, responses=ERROR_RESPONSES,
              summary="Create an immutable publication job (Idempotency-Key required)",
              openapi_extra={"requestBody": {"required": True, "content": {"application/json": {
                  "schema": JOB_BODY_SCHEMA, "example": JOB_EXAMPLE}}}})
    async def create_job(request: Request, idempotency_key: str | None = Header(default=None),
                         client: ClientConfig = Depends(authenticate)):
        body = await _json(request)
        job, created = await asyncio.to_thread(core.create_job, client, idempotency_key, body)
        return JSONResponse(job, status_code=201 if created else 200)

    @app.get("/v1/jobs", tags=["jobs"], responses=ERROR_RESPONSES, summary="Paginated client-owned jobs")
    def list_jobs(page: int = Query(1, ge=1), per_page: int = Query(20, ge=1, le=100),
                  idempotency_key: str | None = Query(None, max_length=128,
                                                      description="Reconciliation: the job created with this key"),
                  client: ClientConfig = Depends(authenticate)) -> dict:
        return core.list_jobs(client, page, per_page, idempotency_key)

    @app.get("/v1/jobs/{job_id}", tags=["jobs"], responses=ERROR_RESPONSES,
             summary="Aggregate and per-target state, attempts and Telegram message ids")
    def get_job(job_id: str, client: ClientConfig = Depends(authenticate)) -> dict:
        return core.get_job(client, job_id)

    @app.post("/v1/jobs/{job_id}/cancel", tags=["jobs"], responses=ERROR_RESPONSES,
              summary="Idempotently cancel unsent portions (optionally a target subset)",
              openapi_extra={"requestBody": {"required": False, "content": {"application/json": {"schema": CANCEL_BODY_SCHEMA}}}})
    async def cancel_job(job_id: str, request: Request, client: ClientConfig = Depends(authenticate)) -> dict:
        raw = await request.body()
        body = await _json(request) if raw.strip() else None
        return await asyncio.to_thread(core.cancel_job, client, job_id, body)

    @app.post("/v1/jobs/{job_id}/release", tags=["jobs"], responses=ERROR_RESPONSES,
              summary="Release a held job for dispatch, atomically cancelling no-longer-authorized targets",
              openapi_extra={"requestBody": {"required": False, "content": {"application/json": {
                  "schema": RELEASE_BODY_SCHEMA}}}})
    async def release_job(job_id: str, request: Request, client: ClientConfig = Depends(authenticate)) -> dict:
        raw = await request.body()
        body = await _json(request) if raw.strip() else None
        return await asyncio.to_thread(core.release_job, client, job_id, body)

    return app


async def _json(request: Request) -> Any:
    try:
        return await request.json()
    except Exception:
        raise ApiError(400, "invalid_json", "request body must be valid JSON")


async def _cleanup_loop(core: SenderCore, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            removed = await asyncio.to_thread(core.cleanup_assets)
            if removed:
                LOGGER.info("asset cleanup removed=%s", removed)
        except Exception:
            LOGGER.exception("asset cleanup failed")
        try:
            await asyncio.wait_for(stop.wait(), 3600)
        except asyncio.TimeoutError:
            pass


_DESCRIPTION = """
Generic, multi-client Telegram publication API (v1). Polling only; no webhooks.

* **Auth**: `Authorization: Bearer <api key>`; each key identifies one client. Resources of other
  clients are reported as `404 not_found`.
* **Errors**: `{"error": {"code": str, "message": str, "retry_after"?: int, "details"?: object}}`.
  Codes: `unauthorized` 401, `invalid_json` 400, `idempotency_key_required` 400, `not_found` 404,
  `idempotency_conflict` 409, `payload_too_large`/`quota_exceeded` 413, `validation_error`,
  `unsupported_message_type`, `unsupported_entity`, `invalid_album`, `asset_not_found`,
  `checksum_mismatch`, `chat_not_found`, `private_chat_not_allowed` 422, `quota_exceeded`/`flood_wait`
  429, `account_not_ready` 503, `internal_error` 500.
* **Hold / release** (optional): `hold: true` accepts the job durably with targets in `held`; nothing is
  dispatched until `POST /v1/jobs/{id}/release`, which can atomically cancel targets the client no longer
  authorizes. Release is idempotent. `GET /v1/jobs?idempotency_key=` finds the job a key created.
* **Slow mode** is destination-specific (only that chat waits, for every client); FloodWait is account-wide.
* **States** (per target): held, queued, scheduled, sending, retry_wait, sent, failed, cancelled,
  delivery_unknown. Aggregate adds `in_progress`, `partial` (some sent) and `mixed`.
* **Delivery semantics**: at-most-once per message *attempt*; no exactly-once claim. Confirmed no-send
  failures are retried with bounded backoff; FloodWait is honored account-wide; ambiguous sends become
  `delivery_unknown` and are never resent automatically. Custom emoji are never stripped.
* **Limits**: configurable per deployment (asset size, per-client storage quota, active jobs, targets
  per job, 10 messages per job, 2..10 items per album, text 4096 / caption 2048 UTF-16 units, caption
  >1024 requires Premium).
"""
