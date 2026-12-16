from __future__ import annotations

import asyncio


async def start_background_workers(app, bot, stop: asyncio.Event) -> list[asyncio.Task]:
    """Start durable background loops. Each loop is restart-safe (state lives in SQLite)."""
    tasks: list[asyncio.Task] = []
    for factory in app.services.get("worker_factories", []):
        tasks.append(asyncio.create_task(factory(app, bot, stop)))
    return tasks
