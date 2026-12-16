from __future__ import annotations

import logging
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from src.models import IndexDefinition, MarketQuote

logger = logging.getLogger(__name__)
ISTANBUL_TZ = ZoneInfo("Europe/Istanbul")

TRADINGVIEW_GLOBAL_SCAN_URL = "https://scanner.tradingview.com/global/scan"

TV_COLUMNS = [
    "name",
    "description",
    "close",
    "change",
    "change_abs",
    "open",
    "high",
    "low",
    "volume",
    "update_mode",
    "RSI",
    "Recommend.All",
]

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Content-Type": "application/json",
    "Origin": "https://www.tradingview.com",
    "Referer": "https://www.tradingview.com/",
}


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        num = float(value)
        return num if num == num else None
    except (TypeError, ValueError):
        return None


def parse_tradingview_response(
    payload: dict[str, Any],
    by_tv_symbol: dict[str, IndexDefinition],
    fetched_at: datetime,
) -> dict[str, MarketQuote]:
    """TradingView Scanner JSON yanıtını MarketQuote sözlüğüne dönüştürür."""
    quotes: dict[str, MarketQuote] = {}
    rows = payload.get("data") or []
    for row in rows:
        symbol = str(row.get("s") or "")
        defn = by_tv_symbol.get(symbol)
        if defn is None:
            continue
        values = row.get("d") or []
        if len(values) < len(TV_COLUMNS):
            continue

        close_price = _to_float(values[2])
        if close_price is None or close_price <= 0:
            continue

        change_pct = _to_float(values[3])
        change_abs = _to_float(values[4])
        prev_close: float | None = None
        if change_abs is not None:
            prev_close = close_price - change_abs
        elif change_pct is not None and change_pct != -100.0:
            prev_close = close_price / (1.0 + change_pct / 100.0)

        open_price = _to_float(values[5])
        high = _to_float(values[6])
        low = _to_float(values[7])
        update_mode = str(values[9] or "")
        rsi = _to_float(values[10])
        tech_rating = _to_float(values[11])

        quotes[defn.code] = MarketQuote(
            code=defn.code,
            name=defn.name,
            market=defn.market,
            group=defn.group,
            price=close_price,
            prev_close=prev_close,
            change_abs=change_abs,
            change_pct=change_pct,
            open_price=open_price if open_price and open_price > 0 else None,
            high=high if high and high > 0 else None,
            low=low if low and low > 0 else None,
            rsi=rsi,
            tech_rating=tech_rating,
            source="TradingView",
            update_mode=update_mode or "tradingview",
            updated_at=fetched_at,
            fetched_at=fetched_at,
            currency=defn.currency,
        )
    return quotes


async def fetch_tradingview_quotes(
    client: httpx.AsyncClient,
    indices: list[IndexDefinition],
) -> tuple[dict[str, MarketQuote], list[str]]:
    """Tek bir POST isteği ile TradingView sembolü olan tüm endeksleri çeker."""
    by_tv_symbol: dict[str, IndexDefinition] = {
        idx.tv_symbol: idx for idx in indices if idx.tv_symbol
    }
    if not by_tv_symbol:
        return {}, []

    fetched_at = datetime.now(ISTANBUL_TZ)
    payload = {
        "symbols": {"tickers": list(by_tv_symbol.keys()), "query": {"types": []}},
        "columns": TV_COLUMNS,
    }
    errors: list[str] = []

    for attempt in range(2):
        try:
            resp = await client.post(
                TRADINGVIEW_GLOBAL_SCAN_URL,
                json=payload,
                headers=DEFAULT_HEADERS,
                timeout=15.0,
            )
            resp.raise_for_status()
            quotes = parse_tradingview_response(resp.json(), by_tv_symbol, fetched_at)
            return quotes, errors
        except Exception as exc:
            if attempt == 0:
                continue
            errors.append(f"TradingView toplu tarama hatası: {exc}")

    return {}, errors
