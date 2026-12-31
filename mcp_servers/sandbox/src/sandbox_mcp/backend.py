"""Execution backends for the sandbox server (doc 03, 3.x / roadmap phase 5).

`SandboxBackend` is the seam: Docker first, E2B (or gVisor) later. The Docker backend gives every run its own
container with no network, a read-only root, dropped capabilities, hard memory / cpu / pids limits and a wall-clock
kill that does not depend on the caller still being connected.

SECURITY: this backend needs access to a Docker daemon. Run the sandbox server on its own host or VM (rootless Docker
or gVisor if possible), reachable only from the API with a token carrying `sandbox:run`. Never mount the docker
socket of the application host into it.
"""
from __future__ import annotations

import asyncio
import contextlib
import mimetypes
import os
import shutil
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

WALL_CLOCK_S = 30
MAX_CODE_CHARS = 50_000
MAX_OUTPUT_CHARS = 20_000
MAX_FILES = 5
MAX_FILE_BYTES = 5 * 1024 * 1024
ALLOWED_SUFFIXES = {".png", ".jpg", ".jpeg", ".svg", ".gif", ".csv", ".txt", ".json", ".pdf"}


@dataclass
class OutFile:
    name: str
    mime: str
    data: bytes


@dataclass
class RunResult:
    stdout: str = ""
    stderr: str = ""
    exit_code: int | None = None
    timed_out: bool = False
    files: list[OutFile] = field(default_factory=list)


class SandboxBackend(Protocol):
    async def run_python(self, code: str, *, timeout_s: int = WALL_CLOCK_S) -> RunResult: ...


def docker_command(*, name: str, outdir: str, image: str, memory: str = "256m", cpus: str = "1", pids: int = 64) -> list[str]:
    """The exact `docker run` invocation. Kept pure so the isolation flags are unit-tested."""
    return [
        "docker", "run", "--rm", "-i", "--name", name,
        "--network", "none",
        "--read-only",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--memory", memory, "--memory-swap", memory,
        "--cpus", cpus,
        "--pids-limit", str(pids),
        "--user", "65534:65534",
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
        "-v", f"{outdir}:/out:rw",
        "-w", "/out",
        "-e", "MPLBACKEND=Agg", "-e", "MPLCONFIGDIR=/tmp", "-e", "HOME=/tmp",
        image, "python", "-I", "-",
    ]


def truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    return text if len(text) <= limit else text[:limit] + f"\n... [truncated {len(text) - limit} characters]"


def collect_files(outdir: Path) -> list[OutFile]:
    """Only regular files with an allowed suffix, capped in count and size. Symlinks are never followed."""
    out: list[OutFile] = []
    for p in sorted(outdir.iterdir()):
        if len(out) >= MAX_FILES:
            break
        if p.is_symlink() or not p.is_file() or p.suffix.lower() not in ALLOWED_SUFFIXES:
            continue
        if p.stat().st_size > MAX_FILE_BYTES or p.stat().st_size == 0:
            continue
        mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        out.append(OutFile(p.name, mime, p.read_bytes()))
    return out


class DockerBackend:
    def __init__(self, image: str | None = None) -> None:
        self.image = image or os.environ.get("SANDBOX_IMAGE", "moa-sandbox:latest")

    async def run_python(self, code: str, *, timeout_s: int = WALL_CLOCK_S) -> RunResult:
        if len(code) > MAX_CODE_CHARS:
            return RunResult(stderr=f"Code is longer than {MAX_CODE_CHARS} characters.", exit_code=2)
        name = f"moa-sbx-{uuid.uuid4().hex[:12]}"
        outdir = tempfile.mkdtemp(prefix="moa-sbx-")
        os.chmod(outdir, 0o777)  # the container runs as nobody
        proc: asyncio.subprocess.Process | None = None
        try:
            proc = await asyncio.create_subprocess_exec(
                *docker_command(name=name, outdir=outdir, image=self.image),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            try:
                stdout, stderr = await asyncio.wait_for(proc.communicate(code.encode()), timeout=timeout_s)
            except TimeoutError:
                await self._kill(name)
                return RunResult(stderr=f"Timed out after {timeout_s} s.", timed_out=True, exit_code=124)
            return RunResult(
                stdout=truncate(stdout.decode(errors="replace")), stderr=truncate(stderr.decode(errors="replace")),
                exit_code=proc.returncode, files=collect_files(Path(outdir)))
        finally:
            # Also runs when the caller is cancelled: a stopped run must not leave a container behind.
            if proc is not None and proc.returncode is None:
                await asyncio.shield(self._kill(name))
            shutil.rmtree(outdir, ignore_errors=True)

    @staticmethod
    async def _kill(name: str) -> None:
        with contextlib.suppress(Exception):
            killer = await asyncio.create_subprocess_exec(
                "docker", "rm", "-f", name, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            await asyncio.wait_for(killer.wait(), timeout=10)
