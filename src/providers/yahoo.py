from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx

from src.models import IndexDefinition, MarketQuote

logger = logging.getLogger(__name__)
ISTANBUL_TZ = ZoneInfo("Europe/Istanbul")

YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
}


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        num = float(value)
        return num if num == num else None
    except (TypeError, ValueError):
        return None


def parse_yahoo_chart_payload(
    defn: IndexDefinition,
    payload: dict[str, Any],
    fetched_at: datetime,
) -> MarketQuote | None:
    """Yahoo Finance v8 chart yanıtını MarketQuote nesnesine çevirir."""
    chart = payload.get("chart") or {}
    results = chart.get("result") or []
    if not results:
        return None
    meta = results[0].get("meta") or {}

    price = _to_float(meta.get("regularMarketPrice"))
    if price is None or price <= 0:
        return None

    prev_close = _to_float(meta.get("previousClose")) or _to_float(meta.get("chartPreviousClose"))
    day_high = _to_float(meta.get("regularMarketDayHigh"))
    day_low = _to_float(meta.get("regularMarketDayLow"))
    year_high = _to_float(meta.get("fiftyTwoWeekHigh"))
    year_low = _to_float(meta.get("fiftyTwoWeekLow"))

    # Yahoo ^TNX tahvil faizini 10x ölçekli (ör. 50.2 -> %5.02) döndürür
    if defn.yahoo_symbol == "^TNX" and price > 20.0:
        price /= 10.0
        if prev_close:
            prev_close /= 10.0
        if day_high:
            day_high /= 10.0
        if day_low:
            day_low /= 10.0
        if year_high:
            year_high /= 10.0
        if year_low:
            year_low /= 10.0

    change_abs: float | None = None
    change_pct: float | None = None
    if prev_close and prev_close > 0:
        change_abs = price - prev_close
        change_pct = (change_abs / prev_close) * 100.0

    updated_at = fetched_at
    market_ts = meta.get("regularMarketTime")
    if isinstance(market_ts, (int, float)) and market_ts > 0:
        updated_at = datetime.fromtimestamp(market_ts, tz=timezone.utc).astimezone(ISTANBUL_TZ)

    return MarketQuote(
        code=defn.code,
        name=defn.name,
        market=defn.market,
        group=defn.group,
        price=price,
        prev_close=prev_close,
        change_abs=change_abs,
        change_pct=change_pct,
        high=day_high if day_high and day_high > 0 else None,
        low=day_low if day_low and day_low > 0 else None,
        year_high=year_high if year_high and year_high > 0 else None,
        year_low=year_low if year_low and year_low > 0 else None,
        source="Yahoo Finance",
        update_mode="yahoo",
        updated_at=updated_at,
        fetched_at=fetched_at,
        currency=defn.currency,
    )


async def fetch_yahoo_quotes(
    client: httpx.AsyncClient,
    indices: list[IndexDefinition],
    *,
    concurrency: int = 8,
) -> tuple[dict[str, MarketQuote], list[str]]:
    """Yahoo Finance v8 chart API üzerinden belirtilen endeksleri paralel çeker."""
    targets = [idx for idx in indices if idx.yahoo_symbol]
    if not targets:
        return {}, []

    semaphore = asyncio.Semaphore(max(1, concurrency))
    fetched_at = datetime.now(ISTANBUL_TZ)
    quotes: dict[str, MarketQuote] = {}
    errors: list[str] = []

    async def _fetch_one(defn: IndexDefinition) -> None:
        assert defn.yahoo_symbol is not None
        encoded = quote(defn.yahoo_symbol, safe="")
        url = YAHOO_CHART_URL.format(symbol=encoded)
        async with semaphore:
            for attempt in range(2):
                try:
                    resp = await client.get(
                        url,
                        params={"interval": "5m", "range": "1d"},
                        headers=DEFAULT_HEADERS,
                        timeout=12.0,
                    )
                    resp.raise_for_status()
                    q = parse_yahoo_chart_payload(defn, resp.json(), fetched_at)
                    if q is not None:
                        quotes[defn.code] = q
                        return
                    errors.append(f"{defn.code}: Yahoo boş veri döndürdü")
                    return
                except Exception as exc:
                    if attempt == 0:
                        await asyncio.sleep(0.35)
                        continue
                    errors.append(f"{defn.code}: Yahoo hatası ({exc})")

    await asyncio.gather(*[_fetch_one(defn) for defn in targets])
    return quotes, errors
