"""SSRF guard. These use a real local HTTP server and the real httpx/httpcore
stack: only name resolution and the definition of "public" are swapped, so a
guard that is silently not installed fails here."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from backend.ingestion import crawler, extractor, safe_fetch
from backend.ingestion.safe_fetch import is_blocked_url, is_public_address, safe_get


@asynccontextmanager
async def _server(respond):
    """Serve `respond(host, path) -> raw HTTP response`; yields (port, hosts seen)."""
    seen: list[str] = []

    async def handle(reader, writer):
        head = (await reader.readuntil(b"\r\n\r\n")).decode()
        headers = dict(line.split(": ", 1) for line in head.splitlines()[1:] if line)
        seen.append(headers["Host"].split(":")[0])
        writer.write(respond(seen[-1], head.split(" ")[1]))
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    try:
        yield server.sockets[0].getsockname()[1], seen
    finally:
        server.close()


def _html(body: str) -> bytes:
    return (
        f"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: {len(body)}\r\n"
        f"Connection: close\r\n\r\n{body}"
    ).encode()


@asynccontextmanager
async def _network(port: int, dns: dict[str, list[str]]):
    """`127.0.0.1` stands in for "a public address"; everything else is private."""
    with (
        patch.object(safe_fetch, "_ALLOWED_PORTS", frozenset({port})),
        patch.object(safe_fetch, "_resolve", AsyncMock(side_effect=lambda h, p: dns[h])) as resolve,
        patch.object(safe_fetch, "is_public_address", lambda a: a == "127.0.0.1"),
    ):
        yield resolve


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.5",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",  # cloud metadata
        "100.64.0.1",  # carrier NAT, used by some hosts internally
        "0.0.0.0",
        "224.0.0.1",
        "255.255.255.255",
        "::1",
        "::",
        "fe80::1",
        "fe80::1%eth0",
        "fd00:ec2::254",  # AWS metadata over IPv6; Railway private network is fd12::/16
        "fd12:3456::1",
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
        "64:ff9b::7f00:1",
        "2002:7f00:1::",
        "ff02::1",
    ],
)
def test_internal_addresses_are_not_public(address):
    assert is_public_address(address) is False


@pytest.mark.parametrize("address", ["93.184.215.14", "8.8.8.8", "2606:4700:4700::1111"])
def test_ordinary_internet_addresses_are_public(address):
    assert is_public_address(address) is True


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "2130706433", "0x7f.1"])
async def test_real_loopback_server_is_never_contacted(host):
    async with _server(lambda *_: _html("secret")) as (port, seen):
        with (
            patch.object(safe_fetch, "_ALLOWED_PORTS", frozenset({port})),
            pytest.raises(httpx.HTTPError),
        ):
            await safe_get(f"http://{host}:{port}/", timeout=5)
    assert seen == []


async def test_redirect_to_an_internal_host_is_blocked():
    def respond(host, _path):
        if host == "site.test":
            return (
                f"HTTP/1.1 302 Found\r\nLocation: http://internal.test:{port}/secret\r\n"
                "Content-Length: 0\r\nConnection: close\r\n\r\n"
            ).encode()
        return _html("secret")

    async with _server(respond) as (port, seen):
        dns = {"site.test": ["127.0.0.1"], "internal.test": ["127.0.0.2"]}
        async with _network(port, dns):
            with pytest.raises(httpx.ConnectError, match="not a public address"):
                await safe_get(f"http://site.test:{port}/", timeout=5)
    assert seen == ["site.test"]


async def test_dns_rebinding_connects_to_the_address_that_was_checked():
    """Resolution happens once per connection. A second lookup would raise here
    (StopAsyncIteration), and it is what a rebinding attack needs."""
    async with _server(lambda *_: _html("hello")) as (port, _seen):
        async with _network(port, {}) as resolve:
            resolve.side_effect = [["127.0.0.1"]]
            page = await safe_get(f"http://site.test:{port}/", timeout=5)
    assert page.text == "hello"
    assert resolve.await_count == 1


async def test_one_private_address_among_public_ones_blocks_the_host():
    async with _server(lambda *_: _html("hello")) as (port, seen):
        async with _network(port, {"mixed.test": ["127.0.0.1", "10.0.0.1"]}):
            with pytest.raises(httpx.ConnectError):
                await safe_get(f"http://mixed.test:{port}/", timeout=5)
    assert seen == []


async def test_proxy_from_the_environment_is_ignored(monkeypatch):
    async with _server(lambda *_: _html("via proxy")) as (port, seen):
        monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{port}")
        with pytest.raises(httpx.HTTPError):
            await safe_get("http://10.0.0.1/", timeout=5)
    assert seen == []


async def test_oversized_body_is_refused():
    async with _server(lambda *_: _html("x" * 5000)) as (port, _seen):
        async with _network(port, {"big.test": ["127.0.0.1"]}):
            with (
                patch.object(safe_fetch, "MAX_BODY_BYTES", 1000),
                pytest.raises(safe_fetch.ResponseTooLargeError),
            ):
                await safe_get(f"http://big.test:{port}/", timeout=5)


async def test_server_that_never_finishes_hits_the_overall_deadline():
    unfinished = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 999\r\n\r\nx"
    release = asyncio.Event()

    async def handle(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        writer.write(unfinished)
        await writer.drain()
        await release.wait()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with _network(port, {"slow.test": ["127.0.0.1"]}):
        with patch.object(safe_fetch, "TOTAL_TIMEOUT_S", 0.3), pytest.raises(httpx.ReadTimeout):
            await safe_get(f"http://slow.test:{port}/", timeout=10)
    release.set()
    server.close()


async def test_crawler_and_extractor_both_go_through_the_guard():
    """The two call sites that fetch user-chosen URLs."""
    with patch.object(safe_fetch, "_resolve", AsyncMock(return_value=["169.254.169.254"])):
        assert await crawler._http_fetch("http://metadata.test/latest/") is None
        assert await extractor.extract_page("http://metadata.test/latest/") is None


async def test_is_blocked_url():
    assert await is_blocked_url("http://127.0.0.1/") is True
    assert await is_blocked_url("http://93.184.215.14:6333/") is True  # non-web port
    assert await is_blocked_url("http://93.184.215.14/") is False
    with patch.object(safe_fetch, "_resolve", AsyncMock(side_effect=OSError)):
        assert await is_blocked_url("http://no-such-host.test/") is False
