from __future__ import annotations

from aiogram import Dispatcher, Router
from aiogram.fsm.storage.base import BaseStorage

from conbot.bot.middlewares import ActorMiddleware, ErrorBoundary, IdempotencyMiddleware, PrivateChatGate
from conbot.bot.redis_runtime import UpdateIdempotency


def feature_routers() -> list[Router]:
    """Role-scoped routers. Imported lazily so each phase's module registers its menu entries."""
    from conbot.bot.handlers import common

    routers: list[Router] = [common.router]
    for module_name in ("ui_pack", "admin_management", "destinations", "packs", "content", "review", "jobs"):
        try:
            module = __import__(f"conbot.bot.handlers.{module_name}", fromlist=["router"])
        except ModuleNotFoundError as exc:
            if exc.name != f"conbot.bot.handlers.{module_name}":
                raise
            continue
        routers.append(module.router)
    routers.append(common.fallback_router)
    return routers


def build_dispatcher(app, storage: BaseStorage, idempotency: UpdateIdempotency | None = None) -> Dispatcher:
    dp = Dispatcher(storage=storage)
    dp["app"] = app
    app.services["fsm_storage"] = storage
    dp.update.outer_middleware(ErrorBoundary())
    dp.update.outer_middleware(PrivateChatGate())
    if idempotency is not None:
        dp.update.outer_middleware(IdempotencyMiddleware(idempotency))
    dp.update.outer_middleware(ActorMiddleware())
    for router in feature_routers():
        if router.parent_router is not None:
            router._parent_router = None  # allow rebuilding dispatchers in tests
        dp.include_router(router)
    return dp
