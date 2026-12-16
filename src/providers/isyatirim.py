from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from src.models import IndexDefinition, MarketQuote

logger = logging.getLogger(__name__)
ISTANBUL_TZ = ZoneInfo("Europe/Istanbul")

ISYATIRIM_ONE_ENDEKS_URL = (
    "https://www.isyatirim.com.tr/_layouts/15/Isyatirim.Website/Common/Data.aspx/OneEndeks"
)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.isyatirim.com.tr/tr-tr/analiz/hisse/Sayfalar/Endeksler.aspx",
}


def _to_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        num = float(value)
        return num if num == num else None  # NaN guard
    except (TypeError, ValueError):
        return None


def _pct_change(current: float | None, base: float | None) -> float | None:
    if current is None or base is None or base == 0:
        return None
    return ((current - base) / base) * 100.0


def _parse_isyatirim_time(raw: Any) -> datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    # Örn: "2026-12-08T18:10:10.000+03" -> "+03:00"
    if len(text) >= 3 and text[-3] in {"+", "-"} and text[-2:].isdigit():
        text = f"{text}:00"
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ISTANBUL_TZ)
        return dt.astimezone(ISTANBUL_TZ)
    except ValueError:
        return None


def parse_isyatirim_payload(
    defn: IndexDefinition,
    payload: Any,
    fetched_at: datetime,
) -> MarketQuote | None:
    """İş Yatırım OneEndeks JSON cevabını MarketQuote nesnesine çevirir."""
    if not isinstance(payload, list) or not payload:
        return None
    item = payload[0]
    if not isinstance(item, dict):
        return None

    last_price = _to_float(item.get("last"))
    if last_price is None or last_price <= 0:
        return None

    prev_close = _to_float(item.get("dayClose"))
    change_abs = (last_price - prev_close) if (prev_close and prev_close > 0) else None
    change_pct = _pct_change(last_price, prev_close)

    open_price = _to_float(item.get("open"))
    high = _to_float(item.get("high"))
    low = _to_float(item.get("low"))
    volume_tl = _to_float(item.get("volume"))
    if volume_tl is not None and volume_tl <= 0:
        volume_tl = None

    week_close = _to_float(item.get("weekClose"))
    month_close = _to_float(item.get("monthClose"))
    prev_year_close = _to_float(item.get("prevYearClose")) or _to_float(item.get("yearClose"))
    year_high = _to_float(item.get("yearHigh"))
    year_low = _to_float(item.get("yearLow"))

    return MarketQuote(
        code=defn.code,
        name=defn.name,
        market=defn.market,
        group=defn.group,
        price=last_price,
        prev_close=prev_close,
        change_abs=change_abs,
        change_pct=change_pct,
        open_price=open_price if open_price and open_price > 0 else None,
        high=high if high and high > 0 else None,
        low=low if low and low > 0 else None,
        volume_tl=volume_tl,
        week_change_pct=_pct_change(last_price, week_close),
        month_change_pct=_pct_change(last_price, month_close),
        ytd_change_pct=_pct_change(last_price, prev_year_close),
        year_high=year_high if year_high and year_high > 0 else None,
        year_low=year_low if year_low and year_low > 0 else None,
        source="İş Yatırım",
        update_mode="isyatirim",
        updated_at=_parse_isyatirim_time(item.get("updateDate")),
        fetched_at=fetched_at,
        currency=defn.currency,
    )


async def fetch_isyatirim_quotes(
    client: httpx.AsyncClient,
    indices: list[IndexDefinition],
    *,
    concurrency: int = 12,
) -> tuple[dict[str, MarketQuote], list[str]]:
    """İş Yatırım OneEndeks üzerinden tüm BIST endekslerini paralel olarak çeker."""
    targets = [idx for idx in indices if idx.isyatirim_code]
    if not targets:
        return {}, []

    semaphore = asyncio.Semaphore(max(1, concurrency))
    fetched_at = datetime.now(ISTANBUL_TZ)
    quotes: dict[str, MarketQuote] = {}
    errors: list[str] = []

    async def _fetch_one(defn: IndexDefinition) -> None:
        async with semaphore:
            for attempt in range(2):
                try:
                    resp = await client.get(
                        ISYATIRIM_ONE_ENDEKS_URL,
                        params={"endeks": defn.isyatirim_code},
                        headers=DEFAULT_HEADERS,
                        timeout=12.0,
                    )
                    resp.raise_for_status()
                    quote = parse_isyatirim_payload(defn, resp.json(), fetched_at)
                    if quote is not None:
                        quotes[defn.code] = quote
                        return
                    errors.append(f"{defn.code}: İş Yatırım boş veri döndürdü")
                    return
                except Exception as exc:
                    if attempt == 0:
                        await asyncio.sleep(0.35)
                        continue
                    errors.append(f"{defn.code}: İş Yatırım hatası ({exc})")

    await asyncio.gather(*[_fetch_one(defn) for defn in targets])
    return quotes, errors
