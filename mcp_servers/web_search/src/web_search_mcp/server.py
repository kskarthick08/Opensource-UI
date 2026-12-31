"""web_search MCP server entry point (`web-search-mcp`): SearXNG search and an SSRF-guarded page reader."""
from __future__ import annotations

import os
from typing import Any

import httpx
import jwt
from fastmcp.exceptions import ToolError
from moa_mcp_common.auth import claims
from moa_mcp_common.envelope import Envelope
from moa_mcp_common.server import build_server, run_http

from .browser import playwright_available, render_page
from .ssrf import BlockedURL, Page, safe_fetch

MIN_STATIC_CHARS = 400  # less visible text than this usually means a JavaScript-rendered shell

mcp = build_server("web_search")


def _require(scope: str) -> dict[str, Any]:
    """Verify the tool token (signature, expiry, subject) and that it carries `scope`."""
    try:
        c = claims()
    except (jwt.PyJWTError, KeyError) as exc:
        raise ToolError("unauthorized") from exc
    if scope not in c.get("scopes", []):
        raise ToolError(f"missing scope {scope}")
    return c


def _searxng_url() -> str:
    return os.environ.get("SEARXNG_URL", "http://searxng:8080").rstrip("/")


@mcp.tool()
async def web_search(query: str, max_results: int = 6) -> Envelope:
    """Search the web through SearXNG. Returns numbered snippets; cite them with their [S#] marker."""
    _require("web:search")
    if not query.strip():
        raise ToolError("query must not be empty")
    try:
        async with httpx.AsyncClient(timeout=15) as http:
            r = await http.get(f"{_searxng_url()}/search", params={"q": query, "format": "json", "safesearch": 1})
            r.raise_for_status()
    except httpx.HTTPError as exc:
        raise ToolError(f"search backend unavailable ({type(exc).__name__})") from exc
    hits = [h for h in r.json().get("results", []) if h.get("url") and h.get("title")]
    hits = hits[: max(1, min(max_results, 10))]
    sources = [
        {"kind": "web", "title": h["title"], "url": h["url"], "snippet": (h.get("content") or "")[:400]}
        for h in hits
    ]
    text = "\n\n".join(f"[S{i}] {s['title']}\n{s['url']}\n{s['snippet']}" for i, s in enumerate(sources, 1))
    return {"text": text or "No results.", "sources": sources, "summary": f"{len(sources)} results"}  # type: ignore[typeddict-item]


@mcp.tool()
async def read_url(url: str) -> Envelope:
    """Fetch a web page and return its main text. Use after web_search to read a result in full."""
    _require("web:read")
    try:
        page = await safe_fetch(url)
    except BlockedURL as exc:
        raise ToolError(str(exc)) from exc
    page = await _maybe_render(page)
    src = {"kind": "web", "title": page.title, "url": page.final_url, "snippet": page.text[:300]}
    return {"text": f"[S1] {page.title}\n{page.text[:24000]}", "sources": [src], "summary": page.title}  # type: ignore[typeddict-item]


async def _maybe_render(page: Page) -> Page:
    """Re-read a thin page in a headless browser. Any failure keeps the static result."""
    if len(page.text) >= MIN_STATIC_CHARS or not playwright_available():
        return page
    try:
        rendered = await render_page(page.final_url)
    except BlockedURL:
        return page
    return rendered if len(rendered.text) > len(page.text) else page


def main() -> None:
    run_http(mcp)


if __name__ == "__main__":
    main()
