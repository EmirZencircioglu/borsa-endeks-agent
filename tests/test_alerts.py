from __future__ import annotations

from pathlib import Path

from src.alerts import AlertEngine
from src.config import Settings
from src.models import IndexDefinition, MarketQuote
from src.storage import MarketStorage


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        telegram_bot_token="",
        telegram_chat_id="",
        gemini_api_key="",
        gemini_model="gemini-3.5-flash-lite",
        gemini_fallback_models=(),
        ai_commentary_enabled=False,
        poll_interval_seconds=45,
        off_hours_poll_seconds=300,
        live_ticker_enabled=True,
        live_ticker_update_seconds=8,
        live_ticker_heartbeat_seconds=60,
        public_base_url="https://borsa-endeks-takip-agent.onrender.com",
        alert_mode="core",
        spike_threshold_pct=1.0,
        spike_window_minutes=15,
        daily_milestones_pct=(1.5, 3.0, 5.0),
        alert_cooldown_minutes=20,
        breakout_min_daily_pct=1.5,
        summary_times=("10:05", "18:15"),
        db_path=tmp_path / "test.db",
        indices_path=tmp_path / "indices.yaml",
        log_level="INFO",
    )


def _quote(code: str, price: float, chg: float, high: float | None = None, low: float | None = None, year_high: float | None = None) -> MarketQuote:
    return MarketQuote(
        code=code,
        name=f"Test {code}",
        market="BIST",
        group="bist_ana",
        price=price,
        prev_close=10000.0,
        change_pct=chg,
        high=high or price,
        low=low or price,
        year_high=year_high,
        source="İş Yatırım",
    )


def test_cold_start_does_not_spam(tmp_path: Path) -> None:
    storage = MarketStorage(tmp_path / "test.db")
    engine = AlertEngine(_make_settings(tmp_path), storage)
    defs = {"XU100": IndexDefinition(code="XU100", name="BIST 100", market="BIST", group="bist_ana", core=True)}

    events = engine.evaluate(
        indices_by_code=defs,
        previous_quotes={},
        current_quotes={"XU100": _quote("XU100", 10400.0, 4.0)},
        alert_mode="core",
    )
    assert events == []


def test_spike_and_milestone_and_cooldown(tmp_path: Path) -> None:
    storage = MarketStorage(tmp_path / "test.db")
    engine = AlertEngine(_make_settings(tmp_path), storage)
    defs = {"XBANK": IndexDefinition(code="XBANK", name="BIST Banka", market="BIST", group="bist_sektor", core=True)}

    t0 = 1_700_000_000.0
    q0 = _quote("XBANK", 10000.0, 0.0)
    storage.save_quotes({"XBANK": q0}, now_epoch=t0)

    # 5 dakika sonra %2.0 ani sıçrama
    q1 = _quote("XBANK", 10200.0, 2.0)
    events1 = engine.evaluate(
        indices_by_code=defs,
        previous_quotes={"XBANK": q0},
        current_quotes={"XBANK": q1},
        alert_mode="core",
        now_epoch=t0 + 300,
        trading_day="2026-12-09",
    )
    assert len(events1) == 1
    assert events1[0].alert_type == "spike_up"

    # 2 dakika sonra küçük bir kıpırdama -> cooldown nedeniyle spam olmamalı
    q2 = _quote("XBANK", 10220.0, 2.2)
    events2 = engine.evaluate(
        indices_by_code=defs,
        previous_quotes={"XBANK": q1},
        current_quotes={"XBANK": q2},
        alert_mode="core",
        now_epoch=t0 + 420,
        trading_day="2026-12-09",
    )
    assert events2 == []


def test_custom_alert_triggers_even_in_silent_mode(tmp_path: Path) -> None:
    storage = MarketStorage(tmp_path / "test.db")
    engine = AlertEngine(_make_settings(tmp_path), storage)
    defs = {"XU100": IndexDefinition(code="XU100", name="BIST 100", market="BIST", group="bist_ana", core=True)}

    rule = storage.add_custom_alert(code="XU100", metric="price", operator=">", threshold=11000.0)
    events = engine.evaluate(
        indices_by_code=defs,
        previous_quotes={},
        current_quotes={"XU100": _quote("XU100", 11050.0, 1.2)},
        alert_mode="silent",
    )
    assert len(events) == 1
    assert events[0].alert_type == "custom"
    assert events[0].custom_alert_id == rule.id
    # Tetiklendikten sonra pasifleşmeli
    assert storage.list_custom_alerts(active_only=True) == []
