from __future__ import annotations

from pathlib import Path

from src.models import MarketQuote
from src.storage import MarketStorage


def test_storage_quotes_history_and_state(tmp_path: Path) -> None:
    st = MarketStorage(tmp_path / "market.db")
    q1 = MarketQuote(
        code="XU100",
        name="BIST 100",
        market="BIST",
        group="bist_ana",
        price=10500.0,
        change_pct=0.5,
        source="İş Yatırım",
    )
    q2 = MarketQuote(
        code="XU100",
        name="BIST 100",
        market="BIST",
        group="bist_ana",
        price=10650.0,
        change_pct=1.9,
        source="İş Yatırım",
    )

    st.save_quotes({"XU100": q1}, now_epoch=1_700_000_000.0)
    st.save_quotes({"XU100": q2}, now_epoch=1_700_000_300.0)

    latest = st.get_latest_quotes()
    assert latest["XU100"].price == 10650.0

    ref = st.get_reference_price_in_window("XU100", 15, now_epoch=1_700_000_360.0)
    assert ref is not None
    assert ref[0] == 10500.0

    st.set_live_ticker_message_id(98765)
    assert st.get_live_ticker_message_id() == 98765

    st.set_alert_mode("all")
    assert st.get_alert_mode() == "all"

    rule = st.add_custom_alert(code="XBANK", metric="price", operator=">", threshold=14500.0)
    assert len(st.list_custom_alerts()) == 1
    assert st.delete_custom_alert(rule.id) is True
    assert len(st.list_custom_alerts()) == 0
