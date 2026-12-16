from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Awaitable, Callable
from urllib.parse import parse_qs, urlsplit

from src.dashboard import DASHBOARD_HTML

logger = logging.getLogger(__name__)


def resolve_health_port() -> int | None:
    """Render (PORT) veya HEALTH_SERVER_PORT ortam değişkeninden dinlenecek portu döner."""
    raw = (os.getenv("PORT") or os.getenv("HEALTH_SERVER_PORT") or "").strip()
    if not raw:
        return None
    try:
        port = int(raw)
        return port if 1 <= port <= 65535 else None
    except ValueError:
        return None


async def start_health_server(
    port: int,
    status_provider: Callable[[], dict[str, object]],
    *,
    quotes_provider: Callable[[bool], Awaitable[dict[str, object]]] | None = None,
    host: str = "0.0.0.0",
) -> asyncio.AbstractServer:
    """
    Render Web Service için hafif asenkron HTTP sunucusu:
      - GET /            -> Canlı Borsa & Dünya Endeksleri Web Ekranı (Telegram Mini App)
      - GET /health      -> JSON sağlık kontrolü (Render + UptimeRobot)
      - GET /api/quotes  -> Canlı JSON endeks akışı (?live=1 ile hızlı yenileme destekli)
    """
    dashboard_bytes = DASHBOARD_HTML.encode("utf-8")

    async def _handle_client(
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        try:
            raw_line = await asyncio.wait_for(reader.readline(), timeout=5.0)
            if not raw_line:
                return
            request_line = raw_line.decode("utf-8", errors="replace").strip()
            parts = request_line.split(" ")
            method = parts[0].upper() if parts else "GET"
            raw_target = parts[1] if len(parts) > 1 else "/"
            parsed = urlsplit(raw_target)
            path = parsed.path or "/"
            query = parse_qs(parsed.query)

            # Kalan HTTP başlıklarını tüket
            while True:
                header_line = await asyncio.wait_for(reader.readline(), timeout=5.0)
                if not header_line or header_line in (b"\r\n", b"\n"):
                    break

            content_type = "application/json; charset=utf-8"
            extra_headers = "Cache-Control: no-store\r\n"

            if path == "/":
                status_line = "HTTP/1.1 200 OK"
                content_type = "text/html; charset=utf-8"
                body = dashboard_bytes
            elif path in {"/health", "/healthz"}:
                payload = status_provider()
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                status_line = "HTTP/1.1 200 OK"
            elif path == "/api/quotes" and quotes_provider is not None:
                want_live = query.get("live", ["0"])[0] in {"1", "true", "yes"}
                payload = await quotes_provider(want_live)
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                status_line = "HTTP/1.1 200 OK"
            else:
                body = json.dumps({"error": "not_found"}).encode("utf-8")
                status_line = "HTTP/1.1 404 Not Found"

            headers = (
                f"{status_line}\r\n"
                f"Content-Type: {content_type}\r\n"
                f"{extra_headers}"
                f"Content-Length: {len(body)}\r\n"
                "Connection: close\r\n"
                "\r\n"
            ).encode("ascii")
            writer.write(headers)
            if method != "HEAD":
                writer.write(body)
            await writer.drain()
        except Exception:
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    server = await asyncio.start_server(_handle_client, host=host, port=port)
    logger.info("Web & sağlık sunucusu başlatıldı: http://%s:%d/ (health: /health)", host, port)
    return server
