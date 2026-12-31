"""SSRF guard for user- and admin-registered MCP server URLs (doc 05, 5.7b).

Resolves DNS and rejects any non-public address, unless the host is on the admin allow-list
(`app_settings.mcp_allowed_hosts`), which exists for legitimate self-hosted internal servers.
Limitation: the MCP client connects by hostname, so a DNS rebind between this check and the connection is not
covered here. Mitigation: the check is repeated on refresh and test, and user servers stay opt-in per persona.
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

from app.core.errors import ApiError

Resolver = Callable[[str, int], Awaitable[list[str]]]


def is_public_ip(value: str) -> bool:
    ip = ipaddress.ip_address(value)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified)


async def system_resolver(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(info[4][0] for info in infos))


def _blocked(message: str) -> ApiError:
    return ApiError(422, "mcp_url_blocked", message)


async def validate_mcp_url(url: str, allowed_hosts: list[str] | None = None, resolver: Resolver = system_resolver) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise _blocked("Only http and https URLs are allowed")
    if parts.username or parts.password:
        raise _blocked("URLs with credentials are not allowed")
    host = (parts.hostname or "").lower()
    if not host:
        raise _blocked("URL has no host")
    if host in {h.lower() for h in (allowed_hosts or [])}:
        return
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        addresses = [str(ipaddress.ip_address(host))]
    except ValueError:
        try:
            addresses = await resolver(host, port)
        except OSError as exc:
            raise _blocked("Could not resolve host") from exc
    if not addresses or not all(is_public_ip(a) for a in addresses):
        raise _blocked("Address is not publicly routable. Ask an admin to allow-list internal hosts")
