"""Server-side fetch of a user-supplied document URL (doc 05, 5.9: `POST /collections/{id}/documents/url`).

SSRF defences: every hop (including each redirect target) is validated with the same guard used for MCP URLs,
redirects are followed manually and capped, the body is size-capped while streaming, and the whole fetch has a
timeout. Known limitation (shared with the MCP guard): the HTTP client resolves the name again when connecting, so
a DNS rebind between validation and connection is not covered.
"""
from __future__ import annotations

import posixpath
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

import httpx

from app.core.errors import ApiError
from app.mcp.urlguard import Resolver, system_resolver, validate_mcp_url

MAX_REDIRECTS = 3
TIMEOUT_S = 20.0
USER_AGENT = "MOAChat-Ingest/1.0"
SUFFIX_BY_TYPE = {
    "text/html": ".html", "application/xhtml+xml": ".html", "text/plain": ".txt", "text/markdown": ".md",
    "application/pdf": ".pdf", "text/csv": ".csv",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
}


def _failed(message: str) -> ApiError:
    return ApiError(422, "fetch_failed", message)


def filename_for(url: str, content_type: str, allowed_suffixes: tuple[str, ...]) -> str | None:
    """A safe-ish file name with a supported suffix, or None when the content type is not ingestible."""
    parts = urlsplit(url)
    base = posixpath.basename(unquote(parts.path)).strip() or (parts.hostname or "page")
    if base.lower().endswith(allowed_suffixes):
        return base
    suffix = SUFFIX_BY_TYPE.get(content_type.split(";")[0].strip().lower())
    return f"{base}{suffix}" if suffix else None


async def fetch_public_url(
    url: str, *, max_bytes: int, resolver: Resolver = system_resolver, transport: Any = None
) -> tuple[bytes, str, str]:
    """Returns (body, content_type, final_url). Raises ApiError for blocked, failing or oversized fetches."""
    async with httpx.AsyncClient(follow_redirects=False, timeout=TIMEOUT_S, transport=transport,
                                 headers={"User-Agent": USER_AGENT}) as client:
        for _ in range(MAX_REDIRECTS + 1):
            await validate_mcp_url(url, None, resolver)  # raises ApiError(422, mcp_url_blocked)
            try:
                async with client.stream("GET", url) as resp:
                    if resp.is_redirect:
                        location = resp.headers.get("location")
                        if not location:
                            raise _failed("The server sent a redirect with no destination")
                        url = urljoin(url, location)
                        continue
                    if resp.status_code >= 400:
                        raise _failed(f"The server answered {resp.status_code}")
                    declared = resp.headers.get("content-length")
                    if declared and declared.isdigit() and int(declared) > max_bytes:
                        raise ApiError(413, "payload_too_large", "That page is larger than the 50 MB limit")
                    chunks: list[bytes] = []
                    size = 0
                    async for chunk in resp.aiter_bytes():
                        size += len(chunk)
                        if size > max_bytes:
                            raise ApiError(413, "payload_too_large", "That page is larger than the 50 MB limit")
                        chunks.append(chunk)
                    return b"".join(chunks), resp.headers.get("content-type", ""), url
            except httpx.TimeoutException:
                raise _failed("The server took too long to answer") from None
            except httpx.HTTPError:
                raise _failed("Could not download that URL") from None
        raise _failed("Too many redirects")
