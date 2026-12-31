"""SSRF-guarded page fetcher for `read_url` (roadmap phase 3, security checklist).

Rules: http(s) only, no credentials in the URL, ports 80/443 only, every resolved address must be public,
the connection is pinned to the validated IP (DNS rebinding), redirects are followed manually and each hop is
re-validated, and body size and wall-clock time are capped.
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpx

MAX_BYTES = 2_000_000
MAX_REDIRECTS = 5
TOTAL_TIMEOUT_S = 15.0
ALLOWED_PORTS = {80, 443}
TEXT_TYPES = ("text/html", "application/xhtml+xml", "text/plain")
USER_AGENT = "Mozilla/5.0 (compatible; MOA-ReadURL/1.0)"

Resolver = Callable[[str, int], Awaitable[list[str]]]


class BlockedURL(Exception):
    """The URL (or a redirect target) is not allowed. The message is safe to show to the model."""


def is_public_ip(value: str) -> bool:
    ip = ipaddress.ip_address(value)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped  # ::ffff:10.0.0.1 must be judged as 10.0.0.1
    return not (
        ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
        or ip.is_reserved or ip.is_unspecified
    ) and ip.is_global


async def system_resolver(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(info[4][0] for info in infos))


async def validate_url(url: str, resolver: Resolver = system_resolver) -> tuple[str, str, int, str]:
    """Return (scheme, host, port, pinned_ip) or raise BlockedURL."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise BlockedURL("Only http and https URLs are allowed")
    if parts.username or parts.password:
        raise BlockedURL("URLs with credentials are not allowed")
    host = parts.hostname
    if not host:
        raise BlockedURL("URL has no host")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    if port not in ALLOWED_PORTS:
        raise BlockedURL(f"Port {port} is not allowed")
    try:
        addresses = [str(ipaddress.ip_address(host))]  # literal IP
    except ValueError:
        try:
            addresses = await resolver(host, port)
        except OSError as exc:
            raise BlockedURL("Could not resolve host") from exc
    if not addresses:
        raise BlockedURL("Could not resolve host")
    if not all(is_public_ip(a) for a in addresses):
        raise BlockedURL("Address is not publicly routable")  # one private answer poisons the set
    return parts.scheme, host, port, addresses[0]


@dataclass
class Page:
    title: str
    text: str
    final_url: str


class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "header", "footer", "form", "template", "iframe"}
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "pre"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self._in_title = False
        self._skip_depth = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.SKIP:
            self._skip_depth += 1
        elif tag == "title":
            self._in_title = True
        elif tag in self.BLOCK:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP and self._skip_depth:
            self._skip_depth -= 1
        elif tag == "title":
            self._in_title = False
        elif tag in self.BLOCK:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        elif not self._skip_depth:
            self._parts.append(data)

    def text(self) -> str:
        lines = (" ".join(line.split()) for line in "".join(self._parts).splitlines())
        return "\n".join(line for line in lines if line)


def extract(body: str, content_type: str) -> tuple[str, str]:
    """Return (title, text). Plain text passes through; HTML is stripped of scripts, styles and chrome."""
    if content_type.startswith("text/plain"):
        return "", body.strip()
    parser = _TextExtractor()
    parser.feed(body)
    return " ".join(parser.title.split()), parser.text()


async def safe_fetch(
    url: str,
    *,
    resolver: Resolver = system_resolver,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Page:
    deadline = time.monotonic() + TOTAL_TIMEOUT_S
    current = url
    async with httpx.AsyncClient(transport=transport, timeout=TOTAL_TIMEOUT_S, follow_redirects=False) as http:
        for _ in range(MAX_REDIRECTS + 1):
            scheme, host, port, ip = await validate_url(current, resolver)
            parts = urlsplit(current)
            netloc_ip = f"[{ip}]" if ":" in ip else ip
            default_port = 443 if scheme == "https" else 80
            pinned = parts._replace(netloc=netloc_ip if port == default_port else f"{netloc_ip}:{port}").geturl()
            request = http.build_request(
                "GET", pinned,
                headers={"Host": host, "User-Agent": USER_AGENT, "Accept": "text/html,text/plain;q=0.9"},
                extensions={"sni_hostname": host},  # TLS verifies the certificate against the real hostname
            )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise BlockedURL("Timed out")
            try:
                response = await asyncio.wait_for(http.send(request, stream=True), remaining)
            except (httpx.HTTPError, asyncio.TimeoutError) as exc:
                raise BlockedURL(f"Fetch failed: {type(exc).__name__}") from exc
            try:
                if response.is_redirect and (location := response.headers.get("location")):
                    current = urljoin(current, location)  # validated again at the top of the loop
                    continue
                if response.status_code >= 400:
                    raise BlockedURL(f"HTTP {response.status_code}")
                ctype = response.headers.get("content-type", "text/html").split(";")[0].strip().lower()
                if ctype not in TEXT_TYPES:
                    raise BlockedURL(f"Unsupported content type {ctype}")
                chunks, size = [], 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    chunks.append(chunk)
                    if size > MAX_BYTES or time.monotonic() > deadline:
                        break  # truncate rather than fail: the first 2 MB is plenty of text
                raw = b"".join(chunks)[:MAX_BYTES]
                body = raw.decode(response.encoding or "utf-8", errors="replace")
            finally:
                await response.aclose()
            title, text = extract(body, ctype)
            return Page(title=title or host, text=text, final_url=current)
    raise BlockedURL("Too many redirects")
