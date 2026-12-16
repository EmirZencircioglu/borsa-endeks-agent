from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field

import httpx

from src.models import IndexDefinition, MarketQuote
from src.providers.isyatirim import fetch_isyatirim_quotes
from src.providers.tradingview import fetch_tradingview_quotes
from src.providers.yahoo import fetch_yahoo_quotes

logger = logging.getLogger(__name__)


@dataclass
class FetchReport:
    """Tek bir veri toplama döngüsünün özet raporu."""

    quotes: dict[str, MarketQuote]
    isyatirim_count: int = 0
    tradingview_count: int = 0
    yahoo_count: int = 0
    missing_codes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    duration_ms: int = 0


async def fetch_all_quotes(
    indices: list[IndexDefinition],
    *,
    client: httpx.AsyncClient | None = None,
) -> FetchReport:
    """
    Tüm BIST, Global ve Makro endekslerini çok kaynaklı olarak toplar:
      1. BIST birincil: İş Yatırım OneEndeks (62 endeksin tamamı, TL hacim + hafta/ay/yıl)
      2. Global & Makro birincil + BIST RSI/teknik zenginleştirme: TradingView Scanner (tek POST)
      3. Tamamlayıcı ve otomatik yedek (failover): Yahoo Finance v8 Chart API
    """
    started = time.perf_counter()
    owns_client = client is None
    if client is None:
        client = httpx.AsyncClient(
            timeout=httpx.Timeout(15.0),
            follow_redirects=True,
            limits=httpx.Limits(max_connections=30, max_keepalive_connections=15),
        )

    try:
        bist_defs = [idx for idx in indices if idx.isyatirim_code]
        tv_defs = [idx for idx in indices if idx.tv_symbol]

        (isy_quotes, isy_errors), (tv_quotes, tv_errors) = await asyncio.gather(
            fetch_isyatirim_quotes(client, bist_defs),
            fetch_tradingview_quotes(client, tv_defs),
        )

        merged: dict[str, MarketQuote] = {}

        # 1. Önce İş Yatırım BIST verilerini yerleştir; TradingView varsa RSI/teknik sinyalle zenginleştir
        for code, q in isy_quotes.items():
            tv_match = tv_quotes.get(code)
            if tv_match is not None:
                if tv_match.rsi is not None:
                    q.rsi = tv_match.rsi
                if tv_match.tech_rating is not None:
                    q.tech_rating = tv_match.tech_rating
                # TradingView streaming veya daha taze teknik bilgi sunuyorsa not et
                if q.change_pct is None and tv_match.change_pct is not None:
                    q.change_pct = tv_match.change_pct
                    q.change_abs = tv_match.change_abs
            merged[code] = q

        # 2. TradingView'den gelen Global/Makro (ve İş Yatırım'da eksik kalmış BIST) verileri ekle
        for code, q in tv_quotes.items():
            if code not in merged:
                merged[code] = q

        # 3. Eksik kalan veya birincil kaynağı Yahoo olan (ASX200, TAIEX, BRENT vb.) endeksler için Yahoo'ya git
        missing_for_yahoo = [
            idx for idx in indices if idx.code not in merged and idx.yahoo_symbol
        ]
        yahoo_quotes: dict[str, MarketQuote] = {}
        yahoo_errors: list[str] = []
        if missing_for_yahoo:
            yahoo_quotes, yahoo_errors = await fetch_yahoo_quotes(client, missing_for_yahoo)
            for code, q in yahoo_quotes.items():
                merged[code] = q

        missing_codes = [idx.code for idx in indices if idx.code not in merged]
        duration_ms = int((time.perf_counter() - started) * 1000)

        return FetchReport(
            quotes=merged,
            isyatirim_count=len(isy_quotes),
            tradingview_count=len(tv_quotes),
            yahoo_count=len(yahoo_quotes),
            missing_codes=missing_codes,
            errors=isy_errors + tv_errors + yahoo_errors,
            duration_ms=duration_ms,
        )
    finally:
        if owns_client:
            await client.aclose()
