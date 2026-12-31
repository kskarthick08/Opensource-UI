"""FastAPI application factory. Run with: uvicorn app.main:create_app --factory"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Response

from app.agents.context import LlmFactory
from app.agents.graph import build_graph
from app.core.config import get_settings
from app.core.deps import Deps
from app.core.errors import install_handlers
from app.core.logging import setup_logging
from app.db.pool import create_pool, ping
from app.db.repo import messages as msgs
from app.services.bus import CANCEL_CHANNEL, MemoryBus, RedisBus
from app.stream.run import RunRegistry
from app.worker.queue import ArqQueue, NullQueue

# Configure structured logging at import time (before any log calls)
_settings_for_log = get_settings()
setup_logging(_settings_for_log.log_level)

log = logging.getLogger("moa.app")
SETUP_LOCK_KEY = 727001  # LangGraph checkpointer setup lock (migrate.py uses 727002)


def default_llm_factory(role: str, state: dict[str, Any]) -> Any:
    from app.agents.llm import make_chat_model

    return make_chat_model(
        role=role,
        upstream_name=state.get("upstream_name"),
        temperature=state.get("temperature"),
        top_p=state.get("top_p"),
        max_tokens=state.get("max_tokens"),
    )


async def _setup_checkpointer(dsn: str) -> tuple[Any, Any]:
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool

    pool = AsyncConnectionPool(
        dsn, max_size=10, open=False,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )
    await pool.open()
    saver = AsyncPostgresSaver(pool)  # type: ignore[arg-type]
    async with pool.connection() as conn:  # one replica runs setup at a time
        await conn.execute("SELECT pg_advisory_lock(%s)", (SETUP_LOCK_KEY,))
        try:
            await saver.setup()
        finally:
            await conn.execute("SELECT pg_advisory_unlock(%s)", (SETUP_LOCK_KEY,))
    return saver, pool


async def _reaper(deps: Deps, every_s: int = 60) -> None:
    """Mark messages stuck in 'streaming' (API died mid-stream) as error."""
    while True:
        await asyncio.sleep(every_s)
        try:
            live = {r.message_id for r in deps.runs.active()}
            async with deps.pool.connection() as conn:
                n = await msgs.reap_orphans(conn, older_than_s=300)
            if n:
                log.warning("reaped %d orphaned streams (live runs: %d)", n, len(live))
        except Exception:  # noqa: BLE001
            log.exception("reaper failed")


async def _cancel_listener(deps: Deps) -> None:
    """Cancel requests can land on a replica that does not own the run: every replica listens and cancels its own."""
    async for message_id in deps.bus.subscribe(CANCEL_CHANNEL):
        run = deps.runs.get(message_id)
        if run is not None and not run.finished:
            run.cancel("user")


def create_app(llm_factory: LlmFactory | None = None, use_checkpointer: bool = True) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:  # noqa: C901
        settings = get_settings()
        pool = create_pool(settings.database_url)
        await pool.open()
        saver, cp_pool = (await _setup_checkpointer(settings.checkpoint_dsn)) if use_checkpointer else (None, None)
        bus = RedisBus(settings.redis_url) if use_checkpointer else MemoryBus()
        runs = RunRegistry(bus=bus)
        queue = ArqQueue(settings.redis_url) if use_checkpointer else NullQueue()
        app.state.deps = Deps(pool=pool, graph=build_graph(saver), runs=runs,
                              llm_factory=llm_factory or default_llm_factory,
                              jwt_secret=settings.jwt_secret, fernet_key=settings.fernet_key,
                              tool_token_secret=settings.tool_token_secret,
                              signup_enabled=settings.signup_enabled, queue=queue, bus=bus)
        reaper = asyncio.create_task(_reaper(app.state.deps))
        canceller = asyncio.create_task(_cancel_listener(app.state.deps))
        try:
            yield
        finally:
            for task in (reaper, canceller):
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            await bus.close()
            await runs.shutdown(grace_s=20)  # persist active runs as aborted
            await queue.close()
            if cp_pool is not None:
                await cp_pool.close()
            await pool.close()

    app = FastAPI(title="MOA Chat", lifespan=lifespan)
    install_handlers(app)

    from app.api import (
        admin, artifacts, auth, events, knowledge, mcp_servers, memories, models, personas, search, stream, threads,
        shares, uploads, voice,
        # New modules from NTT_Data_Hackathon_27 feature parity
        skills, providers, usage, activity, traces, aml, workbench, vertex_config,
    )

    for router in (
        auth.router, threads.router, stream.router, models.router, personas.router, memories.router,
        admin.router, mcp_servers.router, mcp_servers.persona_router, knowledge.router, events.router,
        artifacts.router, search.router, uploads.router, voice.router, shares.router,
        # Phase-2 feature-parity routers
        skills.router,
        providers.router,
        usage.router,
        activity.router,
        traces.router,
        aml.router,
        workbench.router,
        vertex_config.router,
    ):
        app.include_router(router, prefix="/api")

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        """Liveness: the process is up. Does not touch dependencies."""
        return {"status": "ok"}

    @app.get("/readyz")
    async def readyz(response: Response) -> dict[str, str]:
        """Readiness: the database answers."""
        if await ping(app.state.deps.pool):
            return {"status": "ready"}
        response.status_code = 503
        return {"status": "database_unavailable"}

    return app
