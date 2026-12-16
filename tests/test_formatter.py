from __future__ import annotations

from pathlib import Path

from src.config import load_indices
from src.formatter import (
    format_group_tables_html,
    format_index_detail_html,
    format_live_ticker_html,
    format_movers_html,
)
from src.models import IndexDefinition, MarketQuote
from src.telegram_bot import parse_alarm_command


def test_indices_catalog_loads_all_groups() -> None:
    catalog_path = Path(__file__).resolve().parent.parent / "config" / "indices.yaml"
    indices = load_indices(catalog_path)
    bist = [i for i in indices if i.market == "BIST"]
    glob = [i for i in indices if i.market == "GLOBAL"]
    macro = [i for i in indices if i.market == "MACRO"]

    assert len(bist) >= 60
    assert len(glob) >= 30
    assert len(macro) >= 6
    codes = {i.code for i in indices}
    for must_have in ("XU100", "XU030", "XBANK", "XUSIN", "XUMAL", "XUHIZ", "SPX", "NDX", "DAX", "NI225"):
        assert must_have in codes


def test_live_ticker_and_detail_formatting() -> None:
    idx_list = [
        IndexDefinition(code="XU100", name="BIST 100", market="BIST", group="bist_ana", core=True, ticker_featured=True),
        IndexDefinition(code="XBANK", name="BIST Banka", market="BIST", group="bist_sektor", core=True, ticker_featured=True),
        IndexDefinition(code="SPX", name="S&P 500", market="GLOBAL", group="global_us", core=True, ticker_featured=True),
        IndexDefinition(code="USDTRY", name="Dolar / TL", market="MACRO", group="macro", currency="TRY", core=True, ticker_featured=True),
    ]
    quotes = {
        "XU100": MarketQuote(code="XU100", name="BIST 100", market="BIST", group="bist_ana", price=10665.3, change_pct=-0.25, volume_tl=84_000_000_000, source="İş Yatırım"),
        "XBANK": MarketQuote(code="XBANK", name="BIST Banka", market="BIST", group="bist_sektor", price=13925.35, change_pct=1.42, volume_tl=20_500_000_000, source="İş Yatırım"),
        "SPX": MarketQuote(code="SPX", name="S&P 500", market="GLOBAL", group="global_us", price=7257.08, change_pct=0.48, rsi=61.0, tech_rating=0.55, source="TradingView"),
        "USDTRY": MarketQuote(code="USDTRY", name="Dolar / TL", market="MACRO", group="macro", price=50.94, change_pct=-0.10, currency="TRY", source="TradingView"),
    }

    ticker = format_live_ticker_html(quotes, idx_list)
    assert "CANLI BORSA" in ticker
    assert "XU100" in ticker
    assert "84,00 Mlr" in ticker
    assert len(ticker) < 4096

    detail = format_index_detail_html(quotes["SPX"])
    assert "S&amp;P 500" in detail
    assert "Güçlü Al" in detail

    movers = format_movers_html(quotes)
    assert "EN ÇOK HAREKET EDEN" in movers

    pages = format_group_tables_html("Test", list(quotes.values()), chunk_size=2)
    assert len(pages) == 2


def test_parse_alarm_command_variants() -> None:
    defs = {
        "XU100": IndexDefinition(code="XU100", name="BIST 100", market="BIST", group="bist_ana"),
        "XBANK": IndexDefinition(code="XBANK", name="BIST Banka", market="BIST", group="bist_sektor"),
    }
    act, p = parse_alarm_command("XU100 > 11000", defs)
    assert act == "add" and p["code"] == "XU100" and p["metric"] == "price" and p["operator"] == ">" and p["threshold"] == 11000.0

    act2, p2 = parse_alarm_command("banka % < -2.5", defs)
    assert act2 == "add" and p2["code"] == "XBANK" and p2["metric"] == "pct" and p2["operator"] == "<" and p2["threshold"] == -2.5

    act3, p3 = parse_alarm_command("sil 3", defs)
    assert act3 == "delete" and p3["id"] == 3

    act4, _ = parse_alarm_command("", defs)
    assert act4 == "list"
