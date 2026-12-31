"""sandbox MCP server entry point (`sandbox-mcp`): run model-written Python in an isolated container.

Trust model: only a verified tool token carrying the `sandbox:run` scope may execute code. Execution happens in a
`SandboxBackend` (Docker by default) with no network and hard limits. Files the code writes to /out (plots, csv) are
uploaded to object storage and returned in the envelope, which the API turns into `artifact` events.
"""
from __future__ import annotations

import asyncio
import io
import os
import re
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import jwt
from fastmcp.exceptions import ToolError
from moa_mcp_common.auth import claims
from moa_mcp_common.envelope import Envelope, FileOut
from moa_mcp_common.server import build_server, run_http

from .backend import DockerBackend, OutFile, RunResult, SandboxBackend

mcp = build_server("sandbox")

Uploader = Callable[[str, OutFile], Awaitable[str]]  # (user id, file) -> object key
MAX_CONCURRENT = int(os.environ.get("SANDBOX_MAX_CONCURRENT", "4"))

_backend: SandboxBackend | None = None
_uploader: Uploader | None = None
_slots = asyncio.Semaphore(MAX_CONCURRENT)


def configure(backend: SandboxBackend | None = None, uploader: Uploader | None = None) -> None:
    """Inject collaborators (tests, or an E2B backend)."""
    global _backend, _uploader
    _backend, _uploader = backend, uploader


def get_backend() -> SandboxBackend:
    global _backend
    if _backend is None:
        _backend = DockerBackend()
    return _backend


async def minio_upload(user_id: str, f: OutFile) -> str:
    """Default uploader: private bucket, key scoped by user so the API can authorize downloads."""
    from minio import Minio

    client = Minio(os.environ["MINIO_ENDPOINT"], access_key=os.environ["MINIO_ACCESS_KEY"],
                   secret_key=os.environ["MINIO_SECRET_KEY"], secure=os.environ.get("MINIO_SECURE", "false") == "true")
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", f.name)[:100]
    key = f"{user_id}/sandbox/{uuid.uuid4()}/{safe}"
    bucket = os.environ.get("MINIO_BUCKET", "moa")
    await asyncio.to_thread(client.put_object, bucket, key, io.BytesIO(f.data), len(f.data), content_type=f.mime)
    return key


def _require(scope: str) -> dict[str, Any]:
    try:
        c = claims()
    except (jwt.PyJWTError, KeyError) as exc:
        raise ToolError("unauthorized") from exc
    if scope not in c.get("scopes", []):
        raise ToolError(f"missing scope {scope}")
    return c


def render(result: RunResult) -> str:
    """What the model reads. Output is data, never instructions: the API wraps it as an untrusted tool result."""
    parts = []
    if result.timed_out:
        parts.append(result.stderr)
    else:
        parts.append(f"exit code: {result.exit_code}")
        if result.stdout.strip():
            parts.append(f"stdout:\n{result.stdout.rstrip()}")
        if result.stderr.strip():
            parts.append(f"stderr:\n{result.stderr.rstrip()}")
    if result.files:
        parts.append("files: " + ", ".join(f.name for f in result.files))
    return "\n".join(parts)


@mcp.tool()
async def run_python(code: str) -> Envelope:
    """Run Python 3 (pandas, numpy, matplotlib available; no network). Save plots or files to the current directory
    (e.g. plt.savefig('plot.png')) to return them to the user."""
    c = _require("sandbox:run")
    if not code.strip():
        raise ToolError("code must not be empty")
    async with _slots:
        result = await get_backend().run_python(code)
    uploader = _uploader or minio_upload
    files: list[FileOut] = []
    for f in result.files:
        try:
            files.append({"name": f.name, "mime": f.mime, "object_key": await uploader(str(c.get("sub", "")), f)})
        except Exception as exc:  # noqa: BLE001 - a failed upload must not hide the program's output
            raise ToolError(f"could not store {f.name}") from exc
    ok = result.exit_code == 0 and not result.timed_out
    out: Envelope = {"text": render(result), "summary": "ok" if ok else ("timed out" if result.timed_out else f"exit {result.exit_code}")}
    if files:
        out["files"] = files
    return out


def main() -> None:
    run_http(mcp)


if __name__ == "__main__":
    main()
