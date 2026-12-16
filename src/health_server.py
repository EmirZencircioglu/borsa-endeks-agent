from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Callable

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
    host: str = "0.0.0.0",
) -> asyncio.AbstractServer:
    """
    Render Free Tier Web Service sağlık kontrolü (/ ve /health) için
    ek bağımlılık gerektirmeyen hafif asenkron HTTP sunucusu.
    """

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
            path = parts[1].split("?", 1)[0] if len(parts) > 1 else "/"

            # Kalan HTTP başlıklarını tüket
            while True:
                header_line = await asyncio.wait_for(reader.readline(), timeout=5.0)
                if not header_line or header_line in (b"\r\n", b"\n"):
                    break

            if path in {"/", "/health", "/healthz"}:
                payload = status_provider()
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                status_line = "HTTP/1.1 200 OK"
            else:
                body = json.dumps({"error": "not_found"}).encode("utf-8")
                status_line = "HTTP/1.1 404 Not Found"

            headers = (
                f"{status_line}\r\n"
                "Content-Type: application/json; charset=utf-8\r\n"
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
    logger.info("HTTP sağlık sunucusu başlatıldı: http://%s:%d/health", host, port)
    return server
