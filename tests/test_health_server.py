from __future__ import annotations

import asyncio
import json

import pytest

from src.health_server import start_health_server


@pytest.mark.asyncio
async def test_health_server_returns_ok_and_404() -> None:
    server = await start_health_server(
        0,
        lambda: {"status": "ok", "service": "borsa-endeks-takip-agent", "cached_quotes": 102},
        host="127.0.0.1",
    )
    try:
        port = server.sockets[0].getsockname()[1]

        # GET /health -> 200 OK + JSON
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b"GET /health HTTP/1.1\r\nHost: localhost\r\n\r\n")
        await writer.drain()
        raw = await reader.read()
        writer.close()
        await writer.wait_closed()

        head, _, body = raw.partition(b"\r\n\r\n")
        assert b"200 OK" in head
        payload = json.loads(body.decode("utf-8"))
        assert payload["status"] == "ok"
        assert payload["cached_quotes"] == 102

        # HEAD /health -> 200 OK, boş gövde
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b"HEAD /health HTTP/1.1\r\nHost: localhost\r\n\r\n")
        await writer.drain()
        raw_head = await reader.read()
        writer.close()
        await writer.wait_closed()

        head2, _, body2 = raw_head.partition(b"\r\n\r\n")
        assert b"200 OK" in head2
        assert body2 == b""
    finally:
        server.close()
        await server.wait_closed()
