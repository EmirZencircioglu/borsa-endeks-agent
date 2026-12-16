from __future__ import annotations

import argparse
import asyncio
import logging
import re
import signal
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from src.alerts import AlertEngine
from src.analyzer import MarketAnalyzer
from src.config import Settings, load_indices, load_settings
from src.formatter import (
    fmt_pct,
    fmt_price,
    fmt_volume_tl,
    format_alert_html,
    format_live_ticker_html,
    format_session_summary_html,
)
from src.health_server import resolve_health_port, start_health_server
from src.market_hours import get_session_status
from src.models import IndexDefinition, MarketQuote
from src.providers.aggregator import FetchReport, fetch_all_quotes
from src.storage import MarketStorage
from src.telegram_bot import TelegramClient, poll_commands_loop, upsert_live_ticker

ISTANBUL_TZ = ZoneInfo("Europe/Istanbul")
logger = logging.getLogger(__name__)

SUMMARY_SLOT_LABELS = {
    "10:05": "BIST Açılış & Sabah Piyasa Bülteni",
    "13:30": "Gün Ortası BIST & Avrupa Piyasa Özeti",
    "18:15": "Borsa İstanbul Kapanış Bülteni",
    "23:15": "ABD & Küresel Piyasalar Kapanış Bülteni",
}


def _configure_console_encoding() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def _configure_logging(level_name: str) -> None:
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[logging.StreamHandler(sys.stdout)],
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def _strip_html(raw_html: str) -> str:
    text = re.sub(r"<[^>]+>", "", raw_html)
    return (
        text.replace("&amp;", "&")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", '"')
    )


async def check_sources_command(indices: list[IndexDefinition]) -> int:
    """Tüm BIST, Global ve Makro endekslerinin canlı veri döndürdüğünü doğrular."""
    print(f"\nToplam {len(indices)} endeks için çok kaynaklı canlı veri kontrolü başlatılıyor...\n")
    report: FetchReport = await fetch_all_quotes(indices)

    bist_ok = [q for q in report.quotes.values() if q.market == "BIST"]
    global_ok = [q for q in report.quotes.values() if q.market == "GLOBAL"]
    macro_ok = [q for q in report.quotes.values() if q.market == "MACRO"]

    print(
        f"Süre: {report.duration_ms} ms | "
        f"İş Yatırım: {report.isyatirim_count} | "
        f"TradingView: {report.tradingview_count} | "
        f"Yahoo: {report.yahoo_count}"
    )
    print(
        f"Başarılı: {len(report.quotes)}/{len(indices)} "
        f"(BIST: {len(bist_ok)}, Global: {len(global_ok)}, Makro: {len(macro_ok)})\n"
    )

    sample_codes = [
        "XU100", "XU030", "XU050", "XBANK", "XUSIN", "XUMAL", "XUHIZ", "XUTEK",
        "XHOLD", "XHARZ", "XK100", "SPX", "NDX", "DJI", "VIX", "DAX", "FTSE",
        "NI225", "HSI", "USDTRY", "GOLD", "BRENT",
    ]
    print("Örnek Canlı Veriler:")
    for code in sample_codes:
        q = report.quotes.get(code)
        if not q:
            print(f"  [EKSİK] {code}")
            continue
        vol = f" | Hacim: {fmt_volume_tl(q.volume_tl)}" if q.volume_tl else ""
        rsi = f" | RSI: {q.rsi:.1f}" if q.rsi is not None else ""
        print(
            f"  [ OK ] {q.code:8s} | {q.name:28s} | "
            f"{fmt_price(q.price, q.currency):>11s} | {fmt_pct(q.change_pct):>8s} | "
            f"{q.source:13s} ({q.update_mode}){vol}{rsi}"
        )

    if report.missing_codes:
        print(f"\nEksik endeksler ({len(report.missing_codes)}): {', '.join(report.missing_codes)}")
    if report.errors:
        print(f"\nHata detayları (ilk 10):")
        for err in report.errors[:10]:
            print(f"  - {err}")

    print()
    return 0 if len(report.quotes) >= int(len(indices) * 0.90) else 1


async def ticker_preview_command(settings: Settings, indices: list[IndexDefinition]) -> int:
    """Telegram'a göndermeden Canlı Tablo (Live Ticker) önizlemesini terminale basar."""
    report = await fetch_all_quotes(indices)
    html_msg = format_live_ticker_html(
        report.quotes,
        indices,
        alert_mode=settings.alert_mode,
        paused=False,
    )
    print("\n" + "=" * 68)
    print(_strip_html(html_msg))
    print("=" * 68 + "\n")
    return 0 if report.quotes else 1


async def summary_preview_command(
    settings: Settings,
    indices: list[IndexDefinition],
    analyzer: MarketAnalyzer | None,
) -> int:
    """Telegram'a göndermeden Seans Özeti (+ Gemini yorumu) önizlemesi üretir."""
    report = await fetch_all_quotes(indices)
    commentary = None
    if analyzer is not None and report.quotes:
        commentary = await analyzer.summarize_market(report.quotes, slot_label="Kuru Çalışma Piyasa Özeti")
    html_msg = format_session_summary_html("Kuru Çalışma Piyasa Özeti", report.quotes, commentary)
    print("\n" + "=" * 68)
    print(_strip_html(html_msg))
    print("=" * 68 + "\n")
    return 0 if report.quotes else 1


def _due_summary_slot(
    summary_times: tuple[str, ...],
    last_sent_slot: str | None,
    now: datetime,
) -> str | None:
    """Şu an (hafta içi) gönderilmesi gereken seans özet slotunu (YYYY-MM-DD HH:MM) döner."""
    if not summary_times or now.weekday() >= 5:
        return None
    today_str = now.strftime("%Y-%m-%d")
    now_hm = now.strftime("%H:%M")
    for hhmm in summary_times:
        slot_id = f"{today_str} {hhmm}"
        if slot_id == last_sent_slot:
            continue
        # Hedef saat ile 5 dakika sonrası arasında tetikle
        target_h, target_m = map(int, hhmm.split(":"))
        target_min = target_h * 60 + target_m
        cur_min = now.hour * 60 + now.minute
        if 0 <= (cur_min - target_min) <= 5:
            if last_sent_slot is None or slot_id > last_sent_slot:
                return slot_id
    return None


async def run_agent(settings: Settings, indices: list[IndexDefinition], *, dry_run: bool, once: bool) -> int:
    storage = MarketStorage(settings.db_path)
    alert_engine = AlertEngine(settings, storage)
    indices_by_code = {idx.code: idx for idx in indices}

    analyzer: MarketAnalyzer | None = None
    if settings.ai_commentary_enabled and settings.gemini_api_key:
        analyzer = MarketAnalyzer(
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            fallback_models=settings.gemini_fallback_models,
        )
        logger.info("Gemini AI yorumlayıcı etkin (birincil model: %s).", analyzer.active_model)
    else:
        logger.info("Gemini AI yorumlayıcı kapalı (GEMINI_API_KEY boş veya AI_COMMENTARY_ENABLED=false).")

    tg: TelegramClient | None = None
    if not dry_run:
        settings.require_telegram()
        tg = TelegramClient(settings.telegram_bot_token)
        await tg.set_my_commands()

    fetch_lock = asyncio.Lock()
    fast_fetch_lock = asyncio.Lock()
    featured_indices = [idx for idx in indices if idx.ticker_featured]
    featured_codes = [idx.code for idx in featured_indices]
    live_cache: dict[str, MarketQuote] = storage.get_latest_quotes()
    last_fast_fetch_mono = 0.0

    def _ticker_signature(quotes_map: dict[str, MarketQuote]) -> tuple[tuple[str, float, float | None], ...]:
        sig: list[tuple[str, float, float | None]] = []
        for code in featured_codes:
            q = quotes_map.get(code)
            if q is not None:
                sig.append(
                    (
                        code,
                        round(q.price, 4),
                        round(q.change_pct, 2) if q.change_pct is not None else None,
                    )
                )
        return tuple(sig)

    async def refresh_featured_fast(*, min_age_seconds: float = 2.0) -> dict[str, MarketQuote]:
        """Yalnızca Canlı Tablo'daki 23 öncü endeksi (~300 ms) hızla yeniler."""
        nonlocal last_fast_fetch_mono
        now_m = time.monotonic()
        if (now_m - last_fast_fetch_mono) < min_age_seconds and live_cache:
            return live_cache
        async with fast_fetch_lock:
            now_m2 = time.monotonic()
            if (now_m2 - last_fast_fetch_mono) < min_age_seconds and live_cache:
                return live_cache
            report = await fetch_all_quotes(featured_indices)
            if report.quotes:
                live_cache.update(report.quotes)
                last_fast_fetch_mono = time.monotonic()
            return live_cache

    async def refresh_quotes() -> dict[str, MarketQuote]:
        nonlocal last_fast_fetch_mono
        async with fetch_lock:
            report = await fetch_all_quotes(indices)
            now_str = datetime.now(ISTANBUL_TZ).strftime("%d.%m.%Y %H:%M:%S TSİ")
            stats_str = (
                f"İşYat:{report.isyatirim_count} · TV:{report.tradingview_count} · "
                f"YF:{report.yahoo_count} ({report.duration_ms}ms)"
            )
            storage.set_state("last_poll_at", now_str)
            storage.set_state("last_fetch_stats", stats_str)
            if report.quotes:
                live_cache.update(report.quotes)
                last_fast_fetch_mono = time.monotonic()
                storage.save_quotes(report.quotes)
            return dict(live_cache)

    def _serialize_quotes_payload() -> dict[str, object]:
        now_dt = datetime.now(ISTANBUL_TZ)
        sess = get_session_status(now_dt)
        ordered_rows: list[dict[str, object]] = []
        for idx in indices:
            q = live_cache.get(idx.code)
            if q is None:
                continue
            ordered_rows.append(
                {
                    "code": q.code,
                    "name": q.name,
                    "market": q.market,
                    "group": q.group,
                    "currency": q.currency,
                    "ticker_featured": idx.ticker_featured,
                    "core": idx.core,
                    "price": q.price,
                    "prev_close": q.prev_close,
                    "change_abs": q.change_abs,
                    "change_pct": q.change_pct,
                    "open_price": q.open_price,
                    "high": q.high,
                    "low": q.low,
                    "volume_tl": q.volume_tl,
                    "week_change_pct": q.week_change_pct,
                    "month_change_pct": q.month_change_pct,
                    "ytd_change_pct": q.ytd_change_pct,
                    "year_high": q.year_high,
                    "year_low": q.year_low,
                    "rsi": q.rsi,
                    "tech_signal_tr": q.tech_signal_tr,
                    "source": q.source,
                    "update_mode": q.update_mode,
                    "updated_at": q.updated_at.isoformat() if q.updated_at else None,
                }
            )
        return {
            "server_time": now_dt.strftime("%d.%m.%Y %H:%M:%S TSİ"),
            "session_badge": sess.badge_text(),
            "count": len(ordered_rows),
            "quotes": ordered_rows,
        }

    async def quotes_api_provider(want_live: bool) -> dict[str, object]:
        if want_live:
            try:
                await refresh_featured_fast(min_age_seconds=2.0)
            except Exception as exc:
                logger.debug("Hızlı API yenilemesi başarısız: %s", exc)
        return _serialize_quotes_payload()

    stop_event = asyncio.Event()

    def _request_stop(*_: object) -> None:
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _request_stop)
        except (ValueError, OSError):
            pass

    health_server: asyncio.AbstractServer | None = None
    health_port = resolve_health_port()
    if health_port is not None and not once:
        def _health_status() -> dict[str, object]:
            return {
                "status": "ok",
                "service": "borsa-endeks-takip-agent",
                "tracked_indices": len(indices),
                "cached_quotes": len(live_cache),
                "last_poll_at": storage.get_state("last_poll_at"),
                "alert_mode": storage.get_alert_mode(settings.alert_mode),
                "paused": storage.is_paused(),
            }

        health_server = await start_health_server(
            health_port,
            _health_status,
            quotes_provider=quotes_api_provider,
        )

    cmd_task: asyncio.Task[None] | None = None
    if tg is not None and not once:
        cmd_task = asyncio.create_task(
            poll_commands_loop(
                tg=tg,
                settings=settings,
                indices=indices,
                storage=storage,
                analyzer=analyzer,
                refresh_quotes_fn=refresh_quotes,
                stop_event=stop_event,
            )
        )

    ticker_task: asyncio.Task[None] | None = None
    last_ticker_sig: tuple[tuple[str, float, float | None], ...] = ()
    last_ticker_edit_mono = 0.0

    async def _fast_ticker_loop() -> None:
        """
        Telegram sabit Canlı Tablo mesajını her `live_ticker_update_seconds` (varsayılan 8 sn)
        kontrol eder; yalnızca en az 1 fiyat değiştiğinde veya heartbeat süresi dolduğunda
        editMessageText çağırarak Telegram 429 hız limitine takılmadan anlık güncelleme sağlar.
        """
        nonlocal last_ticker_sig, last_ticker_edit_mono
        assert tg is not None
        while not stop_event.is_set():
            sess_now = get_session_status()
            interval = (
                settings.live_ticker_update_seconds
                if sess_now.any_major_open
                else max(30, settings.live_ticker_heartbeat_seconds)
            )
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval)
                break
            except asyncio.TimeoutError:
                pass

            if not settings.live_ticker_enabled or not live_cache:
                continue

            try:
                await refresh_featured_fast(min_age_seconds=max(3.0, interval - 1.5))
                cur_sig = _ticker_signature(live_cache)
                now_m = time.monotonic()
                changed = cur_sig != last_ticker_sig
                heartbeat_due = (now_m - last_ticker_edit_mono) >= settings.live_ticker_heartbeat_seconds
                if changed or heartbeat_due:
                    await upsert_live_ticker(
                        tg,
                        settings.telegram_chat_id,
                        storage,
                        live_cache,
                        indices,
                        default_alert_mode=settings.alert_mode,
                        web_app_url=settings.public_base_url,
                        force_new=False,
                    )
                    last_ticker_sig = cur_sig
                    last_ticker_edit_mono = now_m
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("Hızlı Canlı Tablo döngüsü hatası: %s", exc)

    if tg is not None and settings.live_ticker_enabled and not once:
        ticker_task = asyncio.create_task(_fast_ticker_loop())

    last_prune = 0.0

    try:
        while not stop_event.is_set():
            now_dt = datetime.now(ISTANBUL_TZ)
            sess = get_session_status(now_dt)

            previous_quotes = storage.get_latest_quotes()
            async with fetch_lock:
                report = await fetch_all_quotes(indices)
                now_str = now_dt.strftime("%d.%m.%Y %H:%M:%S TSİ")
                stats_str = (
                    f"İşYat:{report.isyatirim_count} · TV:{report.tradingview_count} · "
                    f"YF:{report.yahoo_count} ({report.duration_ms}ms)"
                )
                storage.set_state("last_poll_at", now_str)
                storage.set_state("last_fetch_stats", stats_str)

                current_quotes = report.quotes
                if current_quotes:
                    live_cache.update(current_quotes)
                    last_fast_fetch_mono = time.monotonic()
                    # 1. Alarmları değerlendir (yeni veriyi history'ye kaydetmeden önce önceki pencereyle kıyasla)
                    events = []
                    if not storage.is_paused():
                        events = alert_engine.evaluate(
                            indices_by_code=indices_by_code,
                            previous_quotes=previous_quotes,
                            current_quotes=current_quotes,
                            alert_mode=storage.get_alert_mode(settings.alert_mode),
                        )
                    storage.save_quotes(current_quotes)
                else:
                    events = []

            logger.info(
                "Tarama tamamlandı: %d/%d endeks (%s) | %d alarm | %s",
                len(current_quotes),
                len(indices),
                stats_str,
                len(events),
                sess.badge_text(),
            )

            # 2. Tetiklenen anlık alarmları gönder (+ önemli alarmlarda Gemini yorumu ekle)
            for ev in events:
                if analyzer is not None and ev.severity in {"warning", "critical"}:
                    ev.ai_commentary = await analyzer.comment_on_alert(ev, current_quotes)
                html_alert = format_alert_html(ev)
                if dry_run:
                    print("\n" + "-" * 60)
                    print(_strip_html(html_alert))
                    print("-" * 60)
                elif tg is not None:
                    await tg.send_message(settings.telegram_chat_id, html_alert)

            # 3. Canlı Sabit Tablo (Live Ticker) — ilk açılışta hemen gönder/sabitle, sonrasında hızlı döngü yönetir
            now_mono = time.monotonic()
            if settings.live_ticker_enabled and current_quotes:
                cur_sig = _ticker_signature(live_cache)
                if dry_run:
                    ticker_html = format_live_ticker_html(
                        live_cache,
                        indices,
                        alert_mode=storage.get_alert_mode(settings.alert_mode),
                        paused=storage.is_paused(),
                        session=sess,
                        now=now_dt,
                    )
                    print("\n" + "=" * 68)
                    print(_strip_html(ticker_html))
                    print("=" * 68)
                elif tg is not None and (
                    last_ticker_edit_mono == 0.0
                    or cur_sig != last_ticker_sig
                    or (now_mono - last_ticker_edit_mono) >= settings.live_ticker_heartbeat_seconds
                ):
                    await upsert_live_ticker(
                        tg,
                        settings.telegram_chat_id,
                        storage,
                        live_cache,
                        indices,
                        default_alert_mode=settings.alert_mode,
                        web_app_url=settings.public_base_url,
                        force_new=False,
                    )
                    last_ticker_sig = cur_sig
                    last_ticker_edit_mono = now_mono

            # 4. Zamanlanmış seans özet bültenleri (10:05, 13:30, 18:15, 23:15 TSİ)
            if current_quotes and not storage.is_paused():
                last_slot = storage.get_state("last_summary_slot")
                due_slot = _due_summary_slot(settings.summary_times, last_slot, now_dt)
                if due_slot is not None:
                    hhmm = due_slot.split(" ")[1]
                    label = SUMMARY_SLOT_LABELS.get(hhmm, f"Piyasa Özeti ({hhmm} TSİ)")
                    commentary = None
                    if analyzer is not None:
                        commentary = await analyzer.summarize_market(current_quotes, slot_label=label)
                    summary_html = format_session_summary_html(label, current_quotes, commentary)
                    if dry_run:
                        print("\n" + "=" * 68)
                        print(_strip_html(summary_html))
                        print("=" * 68)
                    elif tg is not None:
                        await tg.send_message(settings.telegram_chat_id, summary_html)
                    storage.set_state("last_summary_slot", due_slot)

            # 5. Periyodik geçmiş temizliği (saatte bir)
            if now_mono - last_prune >= 3600:
                pruned = storage.prune_old_history(keep_hours=48)
                if pruned:
                    logger.debug("%d eski fiyat snapshot kaydı temizlendi.", pruned)
                last_prune = now_mono

            if once:
                break

            sleep_sec = (
                settings.poll_interval_seconds
                if sess.any_major_open
                else settings.off_hours_poll_seconds
            )
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=sleep_sec)
            except asyncio.TimeoutError:
                pass
    finally:
        stop_event.set()
        if health_server is not None:
            health_server.close()
            await health_server.wait_closed()
        for task in (ticker_task, cmd_task):
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Borsa İstanbul (62 endeks) ve Dünya Endeksleri Canlı Takip & Telegram Ajanı",
    )
    parser.add_argument(
        "--check-sources",
        action="store_true",
        help="Tüm BIST, Global ve Makro veri kaynaklarını canlı test et ve çık.",
    )
    parser.add_argument(
        "--ticker-preview",
        action="store_true",
        help="Telegram'a mesaj atmadan Canlı Tablo (Live Ticker) önizlemesini göster.",
    )
    parser.add_argument(
        "--summary-preview",
        action="store_true",
        help="Telegram'a mesaj atmadan Seans Özeti (+ Gemini yorumu) önizlemesini göster.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Telegram'a mesaj göndermeden terminalde kuru çalışma yap.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Tek bir tarama döngüsü çalıştır ve çık.",
    )
    return parser


def main() -> None:
    _configure_console_encoding()
    args = build_arg_parser().parse_args()
    settings = load_settings()
    _configure_logging(settings.log_level)
    indices = load_indices(settings.indices_path)

    if args.check_sources:
        sys.exit(asyncio.run(check_sources_command(indices)))
    if args.ticker_preview:
        sys.exit(asyncio.run(ticker_preview_command(settings, indices)))
    if args.summary_preview:
        analyzer = (
            MarketAnalyzer(
                api_key=settings.gemini_api_key,
                model=settings.gemini_model,
                fallback_models=settings.gemini_fallback_models,
            )
            if (settings.ai_commentary_enabled and settings.gemini_api_key)
            else None
        )
        sys.exit(asyncio.run(summary_preview_command(settings, indices, analyzer)))

    sys.exit(asyncio.run(run_agent(settings, indices, dry_run=args.dry_run, once=args.once)))


if __name__ == "__main__":
    main()
