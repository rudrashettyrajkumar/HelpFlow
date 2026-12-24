"""The only way the crawler reaches the network: an HTTP GET that cannot be
pointed at internal addresses (SSRF).

Users choose the URLs, and the crawler runs inside our hosting network, so an
unguarded fetch could read cloud metadata endpoints or private services and
return the content through chat.

The check runs where the TCP connection is opened, not on the URL. The backend
below resolves the host, refuses it unless EVERY address is public, and connects
to the address it just checked. That covers each redirect hop (every hop opens
its connection through here) and DNS rebinding (there is no second lookup that
could return something else). TLS still verifies the certificate against the
hostname, because httpcore takes that from the URL and not from the address.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpcore
import httpx

USER_AGENT = "Mozilla/5.0 (compatible; HelpFlowBot/1.0)"
MAX_REDIRECTS = 5
MAX_BODY_BYTES = 5 * 1024 * 1024
# Whole-request deadline. httpx timeouts are per read, so a server that drips one
# byte at a time would otherwise hold a crawl slot open indefinitely.
TOTAL_TIMEOUT_S = 30.0
_DNS_TIMEOUT_S = 5.0
_ALLOWED_PORTS = frozenset({80, 443})
# Translation prefixes that can carry a private IPv4 address inside a public IPv6 one.
_NAT64_PREFIX = ipaddress.ip_network("64:ff9b::/96")


class BlockedAddressError(httpcore.ConnectError):
    """The target is not a public web address."""


class ResponseTooLargeError(httpx.HTTPError):
    """The body exceeded `MAX_BODY_BYTES`."""


@dataclass(frozen=True)
class FetchedPage:
    text: str
    content_type: str


def is_public_address(address: str) -> bool:
    """True only for globally routable unicast addresses."""
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address):
        embedded = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if embedded is None and ip in _NAT64_PREFIX:
            embedded = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if embedded is not None:
            return is_public_address(str(embedded))
        if ip.is_site_local:
            return False
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified)


async def _resolve(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(info[4][0] for info in infos))


async def resolve_public(host: str, port: int) -> list[str]:
    """Resolve `host` to addresses that are safe to connect to, or raise
    `BlockedAddressError`. One private address among public ones blocks the host."""
    if port not in _ALLOWED_PORTS:
        raise BlockedAddressError(f"port {port} is not allowed")
    try:
        async with asyncio.timeout(_DNS_TIMEOUT_S):
            addresses = await _resolve(host, port)
    except (OSError, UnicodeError) as exc:  # TimeoutError is an OSError
        raise httpcore.ConnectError(f"could not resolve {host!r}") from exc
    if not addresses or not all(is_public_address(address) for address in addresses):
        raise BlockedAddressError(f"{host!r} is not a public address")
    return addresses


async def is_blocked_url(url: str) -> bool:
    """Early, friendly check for the API. An unresolvable host is not "blocked";
    the crawl reports it. The real enforcement is in `_PublicOnlyBackend`."""
    try:
        parts = urlsplit(url)
        port = parts.port or (443 if parts.scheme == "https" else 80)
        await resolve_public(parts.hostname or "", port)
    except (BlockedAddressError, ValueError):
        return True
    except httpcore.ConnectError:
        return False
    return False


class _PublicOnlyBackend(httpcore.AsyncNetworkBackend):
    def __init__(self) -> None:
        self._inner = httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        last_error: Exception | None = None
        for address in await resolve_public(host, port):
            try:
                return await self._inner.connect_tcp(
                    address, port, timeout, local_address, socket_options
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last_error = exc
        assert last_error is not None  # resolve_public never returns an empty list
        raise last_error

    async def connect_unix_socket(self, *args: Any, **kwargs: Any) -> httpcore.AsyncNetworkStream:
        raise BlockedAddressError("unix sockets are not allowed")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


def _transport() -> httpx.AsyncHTTPTransport:
    transport = httpx.AsyncHTTPTransport()
    # httpx has no public option for the network backend. test_safe_fetch.py
    # connects to a real local server, so it fails if this ever stops applying.
    transport._pool = httpcore.AsyncConnectionPool(
        ssl_context=httpx.create_ssl_context(), network_backend=_PublicOnlyBackend()
    )
    return transport


async def safe_get(url: str, *, timeout: float) -> FetchedPage:
    """GET `url`, following redirects, from public addresses only.

    Raises `httpx.HTTPError` for every failure, including a blocked address, an
    error status, a body over `MAX_BODY_BYTES`, and the overall deadline.
    """
    try:
        async with asyncio.timeout(TOTAL_TIMEOUT_S):
            return await _get(url, timeout)
    except TimeoutError as exc:
        raise httpx.ReadTimeout(f"no complete response within {TOTAL_TIMEOUT_S:g}s") from exc


async def _get(url: str, timeout: float) -> FetchedPage:
    async with (
        # trust_env=False: a proxy from the environment would connect for us and
        # bypass the address check.
        httpx.AsyncClient(
            transport=_transport(),
            timeout=timeout,
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
            max_redirects=MAX_REDIRECTS,
            trust_env=False,
        ) as client,
        client.stream("GET", url) as response,
    ):
        response.raise_for_status()
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body += chunk
            if len(body) > MAX_BODY_BYTES:
                raise ResponseTooLargeError(f"response is larger than {MAX_BODY_BYTES} bytes")
        encoding = response.charset_encoding or "utf-8"
        try:
            text = body.decode(encoding, errors="replace")
        except LookupError:  # unknown charset in the header
            text = body.decode("utf-8", errors="replace")
        return FetchedPage(text=text, content_type=response.headers.get("content-type", ""))
