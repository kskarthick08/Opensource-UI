"""Scheduled housekeeping (doc 02, 2.8): purge soft-deleted and temporary threads, stale uploads, old checkpoints,
expired shares, and next month's usage partition. Each task is independent and returns how many rows it handled."""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

log = logging.getLogger("moa.maintenance")

SOFT_DELETE_DAYS = 30
TEMPORARY_TTL_HOURS = 24
UPLOAD_TTL_HOURS = 24
CHECKPOINT_IDLE_DAYS = 7
BATCH = 200


def object_keys(rows: list[dict[str, Any]]) -> set[str]:
    """Every object key referenced by message attachments and artifacts (including edited versions)."""
    keys: set[str] = set()
    for row in rows:
        for att in row.get("attachments") or []:
            if att.get("object_key"):
                keys.add(att["object_key"])
        for art in row.get("artifacts") or []:
            if art.get("object_key"):
                keys.add(art["object_key"])
            for v in art.get("versions") or []:
                if v.get("object_key"):
                    keys.add(v["object_key"])
    return keys


async def delete_objects(ctx: dict[str, Any], keys: set[str]) -> None:
    delete = ctx.get("delete_object")
    if delete is None:
        return
    for key in keys:
        try:
            await delete(key)
        except Exception:  # noqa: BLE001 - a missing or unreachable object must not stop the purge
            log.warning("could not delete object %s", key)


async def _purge_threads(ctx: dict[str, Any], where: str) -> int:
    async with ctx["pool"].connection() as conn, conn.transaction():
        cur = await conn.execute(f"SELECT id FROM threads WHERE {where} LIMIT {BATCH}")  # noqa: S608 - constants only
        ids = [r["id"] for r in await cur.fetchall()]
        if not ids:
            return 0
        cur = await conn.execute("SELECT attachments, artifacts FROM messages WHERE thread_id = ANY(%s)", (ids,))
        keys = object_keys(await cur.fetchall())
        await conn.execute("DELETE FROM threads WHERE id = ANY(%s)", (ids,))  # cascades to messages and shares
    await delete_objects(ctx, keys)
    return len(ids)


async def purge_deleted_threads(ctx: dict[str, Any]) -> int:
    return await _purge_threads(ctx, f"deleted_at IS NOT NULL AND deleted_at < now() - interval '{SOFT_DELETE_DAYS} days'")


async def purge_temporary_threads(ctx: dict[str, Any]) -> int:
    return await _purge_threads(ctx, f"is_temporary AND created_at < now() - interval '{TEMPORARY_TTL_HOURS} hours'")


async def cleanup_uploads(ctx: dict[str, Any]) -> int:
    async with ctx["pool"].connection() as conn:
        cur = await conn.execute(
            f"""DELETE FROM uploads WHERE id IN (
                    SELECT id FROM uploads WHERE attached_at IS NULL
                       AND created_at < now() - interval '{UPLOAD_TTL_HOURS} hours' LIMIT {BATCH})
                RETURNING object_key""")
        keys = {r["object_key"] for r in await cur.fetchall()}
    await delete_objects(ctx, keys)
    return len(keys)


async def prune_checkpoints(ctx: dict[str, Any]) -> int:
    """Checkpoints are keyed by the assistant message id. Drop those of finished runs idle for a while and of deleted
    messages. Runs paused on an interrupt stay `streaming`, so they are kept."""
    total = 0
    async with ctx["pool"].connection() as conn:
        cur = await conn.execute("SELECT to_regclass('checkpoints') IS NOT NULL AS present")
        if not (await cur.fetchone())["present"]:
            return 0  # the checkpointer tables are created by the API on first start
        for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
            cur = await conn.execute(
                f"""DELETE FROM {table} WHERE thread_id NOT IN (
                        SELECT id::text FROM messages
                         WHERE status = 'streaming' OR updated_at >= now() - interval '{CHECKPOINT_IDLE_DAYS} days')""")  # noqa: S608
            total += cur.rowcount or 0
    return total


async def purge_stale_shares(ctx: dict[str, Any]) -> int:
    async with ctx["pool"].connection() as conn:
        cur = await conn.execute(
            """DELETE FROM thread_shares WHERE (expires_at IS NOT NULL AND expires_at < now() - interval '7 days')
                  OR (revoked_at IS NOT NULL AND revoked_at < now() - interval '30 days')""")
        return cur.rowcount or 0


def month_bounds(year: int, month: int) -> tuple[str, str, str]:
    """(partition name, first day, first day of the following month) for a calendar month."""
    ny, nm = (year + 1, 1) if month == 12 else (year, month + 1)
    return f"usage_events_{year:04d}_{month:02d}", f"{year:04d}-{month:02d}-01", f"{ny:04d}-{nm:02d}-01"


async def ensure_usage_partition(ctx: dict[str, Any], today: datetime | None = None) -> int:
    """Create next month's usage_events partition ahead of time. Until it exists, rows land in the default one."""
    now = today or datetime.now(UTC)
    year, month = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
    name, start, end = month_bounds(year, month)
    try:
        async with ctx["pool"].connection() as conn:
            await conn.execute(
                f"CREATE TABLE IF NOT EXISTS {name} PARTITION OF usage_events FOR VALUES FROM ('{start}') TO ('{end}')")  # noqa: S608
        return 1
    except Exception:  # noqa: BLE001 - e.g. the default partition already holds rows in that range
        log.warning("could not create partition %s", name, exc_info=True)
        return 0


TASKS = (purge_deleted_threads, purge_temporary_threads, cleanup_uploads, prune_checkpoints, purge_stale_shares,
         ensure_usage_partition)


async def run_maintenance(ctx: dict[str, Any]) -> dict[str, int]:
    """Cron entry point: run every task, isolating failures."""
    out: dict[str, int] = {}
    for task in TASKS:
        try:
            out[task.__name__] = await task(ctx)
        except Exception:  # noqa: BLE001
            log.exception("maintenance task %s failed", task.__name__)
            out[task.__name__] = -1
    log.info("maintenance done: %s", out)
    return out
