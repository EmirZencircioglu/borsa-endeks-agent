from __future__ import annotations

import html
from datetime import datetime
from zoneinfo import ZoneInfo

from src.market_hours import SessionStatus, get_session_status
from src.models import (
    GROUP_LABELS,
    AlertEvent,
    CustomAlertRule,
    IndexDefinition,
    MarketCommentary,
    MarketQAOutput,
    MarketQuote,
)

ISTANBUL_TZ = ZoneInfo("Europe/Istanbul")

ALERT_MODE_LABELS = {
    "all": "🔥 Tüm Endeksler (100+ endeks)",
    "core": "🎯 Ana Endeksler (BIST Ana + Banka/Sektör + Büyük Global)",
    "critical": "🔴 Sadece Sert Hareketler (Yüksek Eşik)",
    "silent": "🔕 Sessiz (Yalnızca Canlı Tablo, Özet ve Özel Alarmlar)",
}


def fmt_price(value: float | None, currency: str = "Puan") -> str:
    if value is None:
        return "-"
    if currency in {"TRY", "%"} or value < 100:
        s = f"{value:,.2f}"
        if value < 10 and currency in {"TRY", "USD"}:
            s = f"{value:,.4f}"
    else:
        s = f"{value:,.2f}"
    return s.replace(",", "_").replace(".", ",").replace("_", ".")


def fmt_pct(value: float | None) -> str:
    if value is None:
        return "  -   "
    return f"{value:+.2f}%".replace(".", ",")


def fmt_volume_tl(volume_tl: float | None) -> str:
    if volume_tl is None or volume_tl <= 0:
        return "-"
    if volume_tl >= 1_000_000_000:
        return f"{volume_tl / 1_000_000_000:.2f} Mlr ₺".replace(".", ",")
    if volume_tl >= 1_000_000:
        return f"{volume_tl / 1_000_000:.1f} Mn ₺".replace(".", ",")
    return f"{volume_tl:,.0f} ₺".replace(",", ".")


def direction_dot(change_pct: float | None, *, invert: bool = False) -> str:
    if change_pct is None:
        return "⚪"
    val = -change_pct if invert else change_pct
    if val >= 2.0:
        return "🟢"
    if val > 0.02:
        return "🟩"
    if val <= -2.0:
        return "🔴"
    if val < -0.02:
        return "🟥"
    return "⚪"


def _compact_table_rows(quotes: list[MarketQuote]) -> str:
    lines: list[str] = []
    for q in quotes:
        dot = direction_dot(q.change_pct, invert=(q.code == "VIX"))
        code = q.code[:8].ljust(8)
        price = fmt_price(q.price, q.currency).rjust(11)
        pct = fmt_pct(q.change_pct).rjust(8)
        lines.append(f"{dot} {code} {price} {pct}")
    return "\n".join(lines)


def format_live_ticker_html(
    quotes: dict[str, MarketQuote],
    indices: list[IndexDefinition],
    *,
    alert_mode: str = "core",
    paused: bool = False,
    session: SessionStatus | None = None,
    now: datetime | None = None,
) -> str:
    """Telegram'da sabitlenip canlı güncellenen ana özet ekranı (Live Ticker)."""
    ref_now = now or datetime.now(ISTANBUL_TZ)
    sess = session or get_session_status(ref_now)
    ts_str = ref_now.strftime("%d.%m.%Y %H:%M:%S TSİ")

    featured_bist = [
        quotes[idx.code]
        for idx in indices
        if idx.ticker_featured and idx.market == "BIST" and idx.code in quotes
    ]
    featured_global = [
        quotes[idx.code]
        for idx in indices
        if idx.ticker_featured and idx.market == "GLOBAL" and idx.code in quotes
    ]
    featured_macro = [
        quotes[idx.code]
        for idx in indices
        if idx.ticker_featured and idx.market == "MACRO" and idx.code in quotes
    ]

    parts: list[str] = [
        "<b>📊 CANLI BORSA &amp; DÜNYA ENDEKSLERİ</b>",
        f"<i>{html.escape(sess.badge_text())}</i>",
    ]

    if featured_bist:
        xu100 = quotes.get("XU100")
        vol_info = (
            f" · Hacim: <b>{html.escape(fmt_volume_tl(xu100.volume_tl))}</b>"
            if xu100 and xu100.volume_tl
            else ""
        )
        parts.append(f"\n<b>🇹🇷 Borsa İstanbul</b>{vol_info}")
        parts.append(f"<pre>{html.escape(_compact_table_rows(featured_bist))}</pre>")

    # Günün en çok yükselen & düşen BIST sektörü
    bist_sectors = [
        q for q in quotes.values() if q.group == "bist_sektor" and q.change_pct is not None
    ]
    if len(bist_sectors) >= 2:
        best = max(bist_sectors, key=lambda x: x.change_pct or -999)
        worst = min(bist_sectors, key=lambda x: x.change_pct or 999)
        parts.append(
            f"🏆 Sektör Lideri: <b>{html.escape(best.code)}</b> ({html.escape(best.name)}) "
            f"<b>{html.escape(fmt_pct(best.change_pct))}</b>\n"
            f"📉 En Zayıf Sektör: <b>{html.escape(worst.code)}</b> ({html.escape(worst.name)}) "
            f"<b>{html.escape(fmt_pct(worst.change_pct))}</b>"
        )

    if featured_global:
        parts.append("\n<b>🌍 Dünya Endeksleri</b>")
        parts.append(f"<pre>{html.escape(_compact_table_rows(featured_global))}</pre>")

    if featured_macro:
        parts.append("\n<b>💱 Kur &amp; Makro</b>")
        parts.append(f"<pre>{html.escape(_compact_table_rows(featured_macro))}</pre>")

    status_label = "⏸ Duraklatıldı" if paused else f"🔔 Mod: {alert_mode.upper()}"
    parts.append(
        f"\n<i>⏱ Güncelleme: {ts_str} | {len(quotes)} endeks aktif | {status_label}</i>"
    )
    return "\n".join(parts)


def format_alert_html(event: AlertEvent) -> str:
    """Anlık alarm kartını Telegram HTML olarak biçimlendirir."""
    q = event.quote
    dot = direction_dot(q.change_pct, invert=(q.code == "VIX"))
    lines: list[str] = [
        f"<b>{html.escape(event.headline)}</b>",
        f"<i>{html.escape(event.detail)}</i>\n",
        f"{dot} <b>Fiyat:</b> <code>{html.escape(fmt_price(q.price, q.currency))}</code>"
        + (
            f"  |  <b>Günlük:</b> <code>{html.escape(fmt_pct(q.change_pct))}</code>"
            if q.change_pct is not None
            else ""
        ),
    ]

    range_bits: list[str] = []
    if q.low is not None and q.high is not None:
        range_bits.append(
            f"Gün Aralığı: {fmt_price(q.low, q.currency)} – {fmt_price(q.high, q.currency)}"
        )
    if q.volume_tl:
        range_bits.append(f"Hacim: {fmt_volume_tl(q.volume_tl)}")
    if range_bits:
        lines.append("📌 " + html.escape(" | ".join(range_bits)))

    tech_bits: list[str] = []
    if q.rsi is not None:
        tech_bits.append(f"RSI(14): {q.rsi:.1f}")
    if q.tech_signal_tr:
        tech_bits.append(f"Teknik: {q.tech_signal_tr}")
    if tech_bits:
        lines.append("📐 " + html.escape(" | ".join(tech_bits)))

    if event.ai_commentary:
        lines.append(f"\n🧠 <b>AI Piyasa Yorumu:</b>\n{html.escape(event.ai_commentary)}")

    time_str = (q.updated_at or datetime.now(ISTANBUL_TZ)).astimezone(ISTANBUL_TZ).strftime(
        "%H:%M:%S TSİ"
    )
    lines.append(
        f"\n<i>Kaynak: {html.escape(q.source or 'Piyasa')} ({html.escape(q.latency_badge)}) · {time_str}</i>"
    )
    return "\n".join(lines)


def format_group_tables_html(
    title: str,
    quotes: list[MarketQuote],
    *,
    sort_by_change: bool = True,
    chunk_size: int = 24,
) -> list[str]:
    """Belirli bir endeks grubunu Telegram 4096 karakter sınırına uygun tablolara böler."""
    if not quotes:
        return [f"<b>{html.escape(title)}</b>\n\nHenüz veri bulunamadı."]

    ordered = (
        sorted(quotes, key=lambda q: q.change_pct if q.change_pct is not None else -9999.0, reverse=True)
        if sort_by_change
        else quotes
    )
    now_str = datetime.now(ISTANBUL_TZ).strftime("%H:%M:%S TSİ")
    messages: list[str] = []
    total_pages = (len(ordered) + chunk_size - 1) // chunk_size

    for page_idx in range(total_pages):
        chunk = ordered[page_idx * chunk_size : (page_idx + 1) * chunk_size]
        page_tag = f" ({page_idx + 1}/{total_pages})" if total_pages > 1 else ""
        rows: list[str] = []
        for q in chunk:
            dot = direction_dot(q.change_pct, invert=(q.code == "VIX"))
            code = q.code[:7].ljust(7)
            short_name = q.name.replace("BIST ", "")[:14].ljust(14)
            price = fmt_price(q.price, q.currency).rjust(10)
            pct = fmt_pct(q.change_pct).rjust(7)
            rows.append(f"{dot}{code} {short_name} {price} {pct}")
        body = (
            f"<b>{html.escape(title)}{page_tag}</b>\n"
            f"<pre>{html.escape(chr(10).join(rows))}</pre>\n"
            f"<i>⏱ {now_str} · Detay için: /endeks KOD</i>"
        )
        messages.append(body)
    return messages


def format_index_detail_html(q: MarketQuote) -> str:
    """Tek bir endeks için kapsamlı detay kartı (/endeks XU100)."""
    dot = direction_dot(q.change_pct, invert=(q.code == "VIX"))
    group_label = GROUP_LABELS.get(q.group, q.market)
    lines: list[str] = [
        f"{dot} <b>{html.escape(q.name)} ({html.escape(q.code)})</b>",
        f"<i>{html.escape(group_label)}</i>\n",
        f"💰 <b>Son Fiyat:</b> <code>{html.escape(fmt_price(q.price, q.currency))}</code> {html.escape(q.currency)}",
    ]

    if q.change_pct is not None:
        abs_str = f" ({q.change_abs:+.2f})" if q.change_abs is not None else ""
        lines.append(
            f"📊 <b>Günlük Değişim:</b> <code>{html.escape(fmt_pct(q.change_pct))}</code>{html.escape(abs_str)}"
        )
    if q.prev_close is not None:
        lines.append(f"◀️ <b>Önceki Kapanış:</b> <code>{html.escape(fmt_price(q.prev_close, q.currency))}</code>")
    if q.open_price is not None:
        lines.append(f"🔔 <b>Açılış:</b> <code>{html.escape(fmt_price(q.open_price, q.currency))}</code>")
    if q.low is not None and q.high is not None:
        lines.append(
            f"↕️ <b>Gün Aralığı:</b> <code>{html.escape(fmt_price(q.low, q.currency))}</code> – "
            f"<code>{html.escape(fmt_price(q.high, q.currency))}</code>"
        )
    if q.volume_tl:
        lines.append(f"🏦 <b>İşlem Hacmi:</b> <code>{html.escape(fmt_volume_tl(q.volume_tl))}</code>")

    perf_bits: list[str] = []
    if q.week_change_pct is not None:
        perf_bits.append(f"Haftalık: {fmt_pct(q.week_change_pct)}")
    if q.month_change_pct is not None:
        perf_bits.append(f"Aylık: {fmt_pct(q.month_change_pct)}")
    if q.ytd_change_pct is not None:
        perf_bits.append(f"Yılbaşı: {fmt_pct(q.ytd_change_pct)}")
    if perf_bits:
        lines.append("\n📅 <b>Performans:</b> " + html.escape(" | ".join(perf_bits)))

    if q.year_low is not None and q.year_high is not None:
        dist_high = ((q.price - q.year_high) / q.year_high) * 100.0 if q.year_high else 0.0
        lines.append(
            f"🏔 <b>52 Hafta Aralığı:</b> <code>{html.escape(fmt_price(q.year_low, q.currency))}</code> – "
            f"<code>{html.escape(fmt_price(q.year_high, q.currency))}</code> "
            f"(Zirveye {html.escape(fmt_pct(dist_high))})"
        )

    tech_bits: list[str] = []
    if q.rsi is not None:
        tech_bits.append(f"RSI(14): {q.rsi:.1f}")
    if q.tech_signal_tr:
        tech_bits.append(f"Teknik Özet: {q.tech_signal_tr}")
    if tech_bits:
        lines.append("📐 <b>Teknik:</b> " + html.escape(" | ".join(tech_bits)))

    upd = (q.updated_at or datetime.now(ISTANBUL_TZ)).astimezone(ISTANBUL_TZ).strftime(
        "%d.%m.%Y %H:%M:%S TSİ"
    )
    lines.append(
        f"\n<i>Kaynak: {html.escape(q.source)} ({html.escape(q.latency_badge)}) · {upd}</i>"
    )
    lines.append(f"<i>Özel alarm kurmak için: /alarm {html.escape(q.code)} &gt; {int(q.price * 1.02)}</i>")
    return "\n".join(lines)


def format_movers_html(quotes: dict[str, MarketQuote], *, top_n: int = 6) -> str:
    """BIST ve Dünya endekslerinde en çok yükselen & düşenler (/enler)."""
    bist = [q for q in quotes.values() if q.market == "BIST" and q.change_pct is not None]
    glob = [q for q in quotes.values() if q.market == "GLOBAL" and q.change_pct is not None]

    parts: list[str] = ["<b>🔥 GÜNÜN EN ÇOK HAREKET EDEN ENDEKSLERİ</b>"]

    if bist:
        b_sorted = sorted(bist, key=lambda x: x.change_pct or 0.0, reverse=True)
        parts.append("\n<b>🇹🇷 BIST En Çok Yükselenler</b>")
        parts.append(f"<pre>{html.escape(_compact_table_rows(b_sorted[:top_n]))}</pre>")
        parts.append("<b>🇹🇷 BIST En Çok Düşenler</b>")
        parts.append(f"<pre>{html.escape(_compact_table_rows(list(reversed(b_sorted[-top_n:]))))}</pre>")

    if glob:
        g_sorted = sorted(glob, key=lambda x: x.change_pct or 0.0, reverse=True)
        parts.append("\n<b>🌍 Global En Çok Yükselenler</b>")
        parts.append(f"<pre>{html.escape(_compact_table_rows(g_sorted[:5]))}</pre>")
        parts.append("<b>🌍 Global En Çok Düşenler</b>")
        parts.append(f"<pre>{html.escape(_compact_table_rows(list(reversed(g_sorted[-5:]))))}</pre>")

    now_str = datetime.now(ISTANBUL_TZ).strftime("%H:%M:%S TSİ")
    parts.append(f"\n<i>⏱ {now_str} · Toplam {len(bist)} BIST + {len(glob)} Global endeks tarandı</i>")
    return "\n".join(parts)


def format_session_summary_html(
    slot_label: str,
    quotes: dict[str, MarketQuote],
    commentary: MarketCommentary | None,
) -> str:
    """Seans açılış / öğle / kapanış veya /ozet bülteni."""
    now_str = datetime.now(ISTANBUL_TZ).strftime("%d.%m.%Y %H:%M TSİ")
    parts: list[str] = [f"<b>📋 {html.escape(slot_label)}</b>", f"<i>{now_str}</i>"]

    key_bist = [quotes[c] for c in ("XU100", "XU030", "XBANK", "XUSIN", "XUMAL", "XUHIZ", "XUTEK") if c in quotes]
    key_glob = [quotes[c] for c in ("SPX", "NDX", "DJI", "DAX", "FTSE", "NI225", "VIX") if c in quotes]
    key_macro = [quotes[c] for c in ("USDTRY", "EURTRY", "DXY", "GOLD", "BRENT") if c in quotes]

    if key_bist:
        parts.append("\n<b>🇹🇷 Borsa İstanbul</b>")
        parts.append(f"<pre>{html.escape(_compact_table_rows(key_bist))}</pre>")
    if key_glob:
        parts.append("<b>🌍 Dünya Borsaları</b>")
        parts.append(f"<pre>{html.escape(_compact_table_rows(key_glob))}</pre>")
    if key_macro:
        parts.append("<b>💱 Makro &amp; Kur</b>")
        parts.append(f"<pre>{html.escape(_compact_table_rows(key_macro))}</pre>")

    if commentary is not None:
        parts.append(f"\n🧠 <b>{html.escape(commentary.headline)}</b>")
        for b in commentary.bullets:
            parts.append(f"• {html.escape(b)}")
        if commentary.takeaway:
            parts.append(f"\n💡 <b>Özet:</b> {html.escape(commentary.takeaway)}")

    return "\n".join(parts)


def format_qa_html(question: str, result: MarketQAOutput) -> str:
    parts = [
        f"<b>❓ {html.escape(question)}</b>\n",
        html.escape(result.answer),
    ]
    if result.highlights:
        parts.append("")
        for h in result.highlights:
            parts.append(f"• {html.escape(h)}")
    if result.referenced_codes:
        codes = ", ".join(result.referenced_codes[:8])
        parts.append(f"\n<i>Referans: {html.escape(codes)}</i>")
    return "\n".join(parts)


def format_custom_alerts_html(rules: list[CustomAlertRule], quotes: dict[str, MarketQuote]) -> str:
    if not rules:
        return (
            "<b>🎯 Özel Alarmlar</b>\n\n"
            "Aktif özel alarmınız yok.\n\n"
            "<b>Kurulum örnekleri:</b>\n"
            "• <code>/alarm XU100 &gt; 11000</code> (fiyat hedefi)\n"
            "• <code>/alarm XBANK &lt; 13500</code>\n"
            "• <code>/alarm SPX % &gt; 1.5</code> (günlük % hedefi)\n"
            "• <code>/alarm sil 1</code> (alarm silme)"
        )
    lines = ["<b>🎯 Aktif Özel Alarmlarınız</b>\n"]
    for r in rules:
        q = quotes.get(r.code)
        cur = f" (Şu an: {fmt_price(q.price, q.currency)})" if q else ""
        target = f"%{r.threshold:+.2f}" if r.metric == "pct" else fmt_price(r.threshold)
        metric_txt = "Değişim" if r.metric == "pct" else "Fiyat"
        lines.append(
            f"<b>#{r.id}</b> · <code>{html.escape(r.code)}</code> {metric_txt} "
            f"<b>{html.escape(r.operator)} {html.escape(target)}</b>{html.escape(cur)}"
        )
    lines.append("\n<i>Silmek için: /alarm sil &lt;numara&gt;</i>")
    return "\n".join(lines)
