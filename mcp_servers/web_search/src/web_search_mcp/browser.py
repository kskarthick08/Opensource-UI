"""Headless-browser fallback for `read_url` on JavaScript-rendered pages.

Security model: Chromium never opens a socket itself. Every request it makes (document, redirect hop, script,
XHR) is intercepted and served by `fetch_hop`, which applies the same URL rules as `safe_fetch` (public
addresses only, ports 80/443, connection pinned to the validated IP) and allows GET only. Redirects are handed
back to the browser as 3xx responses, so each hop is validated again. WebSockets are disabled.
"""
from __future__ import annotations

import asyncio
import os
from typing import Any
from urllib.parse import urlsplit

import httpx

from .ssrf import USER_AGENT, BlockedURL, Page, Resolver, system_resolver, validate_url

MAX_SUBRESOURCE_BYTES = 1_000_000
RENDER_TIMEOUT_S = 20.0
MAX_TEXT_CHARS = 24_000
PASS_HEADERS = {"content-type", "location", "cache-control"}  # content-length/encoding are recomputed by the browser


async def fetch_hop(
    url: str,
    method: str = "GET",
    *,
    resolver: Resolver = system_resolver,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[int, dict[str, str], bytes]:
    """One validated, IP-pinned request. Raises BlockedURL. Redirects are returned, never followed."""
    if method.upper() != "GET":
        raise BlockedURL("Only GET requests are allowed")
    scheme, host, port, ip = await validate_url(url, resolver)
    parts = urlsplit(url)
    netloc_ip = f"[{ip}]" if ":" in ip else ip
    default_port = 443 if scheme == "https" else 80
    pinned = parts._replace(netloc=netloc_ip if port == default_port else f"{netloc_ip}:{port}").geturl()
    async with httpx.AsyncClient(transport=transport, timeout=10, follow_redirects=False) as http:
        request = http.build_request(
            "GET", pinned, headers={"Host": host, "User-Agent": USER_AGENT}, extensions={"sni_hostname": host}
        )
        try:
            response = await http.send(request, stream=True)
        except httpx.HTTPError as exc:
            raise BlockedURL(f"Fetch failed: {type(exc).__name__}") from exc
        try:
            chunks, size = [], 0
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                chunks.append(chunk)
                if size > MAX_SUBRESOURCE_BYTES:
                    break
            body = b"".join(chunks)[:MAX_SUBRESOURCE_BYTES]
            headers = {k: v for k, v in response.headers.items() if k.lower() in PASS_HEADERS}
            return response.status_code, headers, body
        finally:
            await response.aclose()


def playwright_available() -> bool:
    try:
        import playwright  # noqa: F401
    except ImportError:
        return False
    return True


async def render_page(
    url: str,
    *,
    resolver: Resolver = system_resolver,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout_s: float = RENDER_TIMEOUT_S,
) -> Page:
    """Render `url` in headless Chromium and return its visible text. Raises BlockedURL on any failure."""
    await validate_url(url, resolver)  # fail fast, before a browser is started
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise BlockedURL("Browser rendering is not installed") from exc

    async def handler(route: Any) -> None:
        req = route.request
        try:
            status, headers, body = await fetch_hop(req.url, req.method, resolver=resolver, transport=transport)
        except BlockedURL:
            await route.abort("blockedbyclient")
            return
        await route.fulfill(status=status, headers=headers, body=body)

    async def run() -> Page:
        args = ["--no-sandbox"] if os.environ.get("PLAYWRIGHT_NO_SANDBOX") else []
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(args=args)
            try:
                context = await browser.new_context(user_agent=USER_AGENT, service_workers="block")
                await context.add_init_script("window.WebSocket = undefined;")
                await context.route("**/*", handler)
                page = await context.new_page()
                await page.goto(url, wait_until="domcontentloaded", timeout=int(timeout_s * 1000))
                try:
                    await page.wait_for_load_state("networkidle", timeout=4000)  # let client-side rendering settle
                except Exception:  # noqa: BLE001 - a chatty page that never idles is still readable
                    pass
                title = (await page.title()).strip()
                text = await page.evaluate("document.body ? document.body.innerText : ''")
                lines = (" ".join(line.split()) for line in str(text).splitlines())
                clean = "\n".join(line for line in lines if line)
                host = urlsplit(page.url).hostname or ""
                return Page(title=title or host, text=clean[:MAX_TEXT_CHARS], final_url=page.url)
            finally:
                await browser.close()

    try:
        return await asyncio.wait_for(run(), timeout_s + 10)
    except BlockedURL:
        raise
    except Exception as exc:  # noqa: BLE001 - any browser failure becomes a clean tool error
        raise BlockedURL(f"Render failed: {type(exc).__name__}") from exc
