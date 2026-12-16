from __future__ import annotations

import asyncio
import json

import pytest

from src.health_server import start_health_server
from src.telegram_bot import live_ticker_keyboard, main_menu_keyboard


@pytest.mark.asyncio
async def test_health_dashboard_and_quotes_api() -> None:
    async def _quotes_provider(want_live: bool) -> dict[str, object]:
        return {
            "server_time": "16.12.2026 23:45:00 TSİ",
            "session_badge": "🟢 Açık: 🇺🇸 ABD",
            "count": 1,
            "live_requested": want_live,
            "quotes": [{"code": "XU100", "price": 10665.3, "change_pct": -0.25}],
        }

    server = await start_health_server(
        0,
        lambda: {"status": "ok", "service": "borsa-endeks-takip-agent", "cached_quotes": 102},
        quotes_provider=_quotes_provider,
        host="127.0.0.1",
    )
    try:
        port = server.sockets[0].getsockname()[1]

        async def _req(raw_request: bytes) -> tuple[bytes, bytes]:
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(raw_request)
            await writer.drain()
            raw = await reader.read()
            writer.close()
            await writer.wait_closed()
            head, _, body = raw.partition(b"\r\n\r\n")
            return head, body

        # 1. GET / -> HTML Canlı Ekran
        head, body = await _req(b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n")
        assert b"200 OK" in head
        assert b"text/html" in head
        assert b"CANLI BORSA" in body

        # 2. GET /health -> 200 OK JSON
        head, body = await _req(b"GET /health HTTP/1.1\r\nHost: localhost\r\n\r\n")
        assert b"200 OK" in head
        payload = json.loads(body.decode("utf-8"))
        assert payload["status"] == "ok"
        assert payload["cached_quotes"] == 102

        # 3. GET /api/quotes?live=1 -> JSON quotes + live flag
        head, body = await _req(b"GET /api/quotes?live=1 HTTP/1.1\r\nHost: localhost\r\n\r\n")
        assert b"200 OK" in head
        qdata = json.loads(body.decode("utf-8"))
        assert qdata["live_requested"] is True
        assert qdata["quotes"][0]["code"] == "XU100"

        # 4. HEAD /health -> 200 OK, boş gövde
        head, body = await _req(b"HEAD /health HTTP/1.1\r\nHost: localhost\r\n\r\n")
        assert b"200 OK" in head
        assert body == b""
    finally:
        server.close()
        await server.wait_closed()


def test_webapp_button_added_when_https_url_present() -> None:
    kb_with = live_ticker_keyboard("https://borsa-endeks-takip-agent.onrender.com")
    assert kb_with["inline_keyboard"][0][0]["web_app"]["url"] == "https://borsa-endeks-takip-agent.onrender.com"

    kb_without = live_ticker_keyboard("")
    assert "web_app" not in kb_without["inline_keyboard"][0][0]

    menu_with = main_menu_keyboard("https://borsa-endeks-takip-agent.onrender.com")
    assert menu_with["inline_keyboard"][0][0]["web_app"]["url"] == "https://borsa-endeks-takip-agent.onrender.com"
