from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from src.models import IndexDefinition
from src.providers.isyatirim import parse_isyatirim_payload
from src.providers.tradingview import parse_tradingview_response
from src.providers.yahoo import parse_yahoo_chart_payload

IST = ZoneInfo("Europe/Istanbul")


def test_parse_isyatirim_payload_full_fields() -> None:
    defn = IndexDefinition(
        code="XBANK",
        name="BIST Banka",
        market="BIST",
        group="bist_sektor",
        isyatirim_code="XBANK",
    )
    payload = [
        {
            "updateDate": "2026-12-08T18:09:58.000+03",
            "low": 13727.5,
            "high": 14098.04,
            "last": 13925.35,
            "dayClose": 13969.04,
            "open": 14010.0,
            "volume": 20543659361.98,
            "weekClose": 14200.0,
            "monthClose": 14500.0,
            "prevYearClose": 12000.0,
            "yearHigh": 20940.2,
            "yearLow": 13727.5,
        }
    ]
    q = parse_isyatirim_payload(defn, payload, datetime.now(IST))
    assert q is not None
    assert q.code == "XBANK"
    assert q.price == 13925.35
    assert q.prev_close == 13969.04
    assert q.change_pct is not None and round(q.change_pct, 2) == -0.31
    assert q.volume_tl == 20543659361.98
    assert q.year_high == 20940.2
    assert q.ytd_change_pct is not None and q.ytd_change_pct > 15.0
    assert q.updated_at is not None and q.updated_at.hour == 18


def test_parse_tradingview_response() -> None:
    defn = IndexDefinition(
        code="SPX",
        name="S&P 500",
        market="GLOBAL",
        group="global_us",
        tv_symbol="SP:SPX",
    )
    payload = {
        "data": [
            {
                "s": "SP:SPX",
                "d": [
                    "SPX",
                    "S&P 500",
                    7257.08,
                    0.48,
                    34.54,
                    7230.0,
                    7270.0,
                    7210.0,
                    1000000,
                    "streaming",
                    61.2,
                    0.65,
                ],
            }
        ]
    }
    res = parse_tradingview_response(payload, {"SP:SPX": defn}, datetime.now(IST))
    assert "SPX" in res
    q = res["SPX"]
    assert q.price == 7257.08
    assert q.change_pct == 0.48
    assert q.rsi == 61.2
    assert q.tech_signal_tr == "Güçlü Al"
    assert q.latency_badge == "Canlı"


def test_parse_yahoo_chart_payload_scales_tnx() -> None:
    defn = IndexDefinition(
        code="US10Y",
        name="ABD 10Y Tahvil Faizi",
        market="MACRO",
        group="macro",
        currency="%",
        yahoo_symbol="^TNX",
    )
    payload = {
        "chart": {
            "result": [
                {
                    "meta": {
                        "regularMarketPrice": 50.2,
                        "previousClose": 50.0,
                        "regularMarketDayHigh": 50.5,
                        "regularMarketDayLow": 49.8,
                        "regularMarketTime": 1796765268,
                    }
                }
            ]
        }
    }
    q = parse_yahoo_chart_payload(defn, payload, datetime.now(IST))
    assert q is not None
    assert round(q.price, 2) == 5.02
    assert q.change_pct is not None and round(q.change_pct, 2) == 0.40
