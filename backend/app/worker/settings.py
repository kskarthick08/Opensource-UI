"""ARQ worker settings. Run with: arq app.worker.settings.WorkerSettings"""
from __future__ import annotations

import os
from typing import Any

from arq import cron
from arq.connections import RedisSettings

from app.ingest.pipeline import ingest_document
from app.worker.jobs import generate_title, memory_extract
from app.worker.maintenance import run_maintenance


async def ping(ctx: dict[str, Any]) -> str:
    """Smoke-test job proving the worker consumes from the queue."""
    return "pong"


async def startup(ctx: dict[str, Any]) -> None:
    from app.core.config import get_settings
    from app.db.pool import create_pool
    from app.main import default_llm_factory

    pool = create_pool(get_settings().database_url)
    await pool.open()
    ctx["pool"] = pool
    ctx["llm_factory"] = default_llm_factory

    from app.ingest.adapters import ObjectStore, vertex_embedder
    from app.services.bus import RedisBus

    settings = get_settings()
    ctx["bus"] = RedisBus(settings.redis_url)  # publishes title / memory_saved / thread_updated to GET /events
    store = ObjectStore(settings)
    ctx["fetch_object"] = store.get
    ctx["delete_object"] = store.delete  # maintenance removes objects of purged threads and stale uploads
    ctx["embed"] = vertex_embedder(settings)
    ctx["embedding_model"] = settings.embedding_model


async def shutdown(ctx: dict[str, Any]) -> None:
    bus = ctx.get("bus")
    if bus is not None:
        await bus.close()
    pool = ctx.get("pool")
    if pool is not None:
        await pool.close()


class WorkerSettings:
    # ingest_document is added in roadmap phase 4.
    functions = [ping, memory_extract, generate_title, ingest_document]
    cron_jobs = [cron(run_maintenance, minute={7, 37}, run_at_startup=False, unique=True)]  # twice an hour
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(os.environ.get("REDIS_URL", "redis://redis:6379/0"))
    max_jobs = 4
    job_timeout = 600
    max_tries = 2
