from __future__ import annotations

import math
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from src.config import Settings
from src.models import AlertEvent, CustomAlertRule, IndexDefinition, MarketQuote
from src.storage import MarketStorage

ISTANBUL_TZ = ZoneInfo("Europe/Istanbul")

# VIX gibi doğal oynaklığı çok yüksek endekslerde spam'i önlemek için eşik çarpanı
VOLATILITY_MULTIPLIER: dict[str, float] = {
    "VIX": 3.0,
    "XSPOR": 1.6,
    "XHARZ": 1.4,
    "BRENT": 1.5,
    "SILVER": 1.5,
}


def _format_num(value: float, decimals: int = 2) -> str:
    return f"{value:,.{decimals}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def _rule_matches(rule: CustomAlertRule, quote: MarketQuote) -> bool:
    if rule.metric == "price":
        val = quote.price
    elif rule.metric == "pct":
        if quote.change_pct is None:
            return False
        val = quote.change_pct
    else:
        return False

    if rule.operator == ">":
        return val >= rule.threshold
    if rule.operator == "<":
        return val <= rule.threshold
    return False


class AlertEngine:
    """
    Akıllı piyasa alarm motoru:
      1. Kullanıcı özel fiyat / yüzde hedef alarmları (/alarm)
      2. Kısa vadeli ani sıçrama / düşüş (son N dakikada Δ%)
      3. Günlük % değişim basamak kırılımları (±1.5%, ±3%, ±5%, ±7.5%)
      4. Gün içi yeni zirve / dip kırılımı
      5. 52 haftalık (yıllık) zirve / dip kırılımı
    Spam koruması: ilk çalıştırma sessiz baz oluşturma + endeks bazlı cooldown + günlük basamak kilidi.
    """

    def __init__(self, settings: Settings, storage: MarketStorage) -> None:
        self.settings = settings
        self.storage = storage

    def evaluate(
        self,
        *,
        indices_by_code: dict[str, IndexDefinition],
        previous_quotes: dict[str, MarketQuote],
        current_quotes: dict[str, MarketQuote],
        alert_mode: str,
        now_epoch: float | None = None,
        trading_day: str | None = None,
    ) -> list[AlertEvent]:
        now_ts = now_epoch if now_epoch is not None else time.time()
        day = trading_day or datetime.now(ISTANBUL_TZ).strftime("%Y-%m-%d")
        events: list[AlertEvent] = []

        # 1. Kullanıcı özel alarmları — sessiz modda bile çalışır
        for rule in self.storage.list_custom_alerts(active_only=True):
            quote = current_quotes.get(rule.code)
            if quote is None:
                continue
            if _rule_matches(rule, quote):
                metric_label = "Fiyat" if rule.metric == "price" else "Günlük Değişim"
                op_text = "üzerine çıktı" if rule.operator == ">" else "altına indi"
                thresh_str = (
                    f"%{rule.threshold:+.2f}" if rule.metric == "pct" else _format_num(rule.threshold)
                )
                events.append(
                    AlertEvent(
                        code=quote.code,
                        name=quote.name,
                        market=quote.market,
                        group=quote.group,
                        alert_type="custom",
                        severity="critical",
                        headline=f"🎯 Özel Alarm: {quote.name} ({quote.code}) hedefe ulaştı!",
                        detail=f"{metric_label} {thresh_str} {op_text}.",
                        quote=quote,
                        custom_alert_id=rule.id,
                    )
                )
                self.storage.deactivate_custom_alert(rule.id)

        if alert_mode == "silent":
            return events

        # İlk kurulum / soğuk başlangıçta (önceki kayıt yoksa) otomatik alarmları tetikleme; baz oluştur
        if not previous_quotes:
            return events

        mode_mult = 1.8 if alert_mode == "critical" else 1.0
        cooldown_sec = self.settings.alert_cooldown_minutes * 60

        for code, quote in current_quotes.items():
            defn = indices_by_code.get(code)
            if defn is None:
                continue
            if alert_mode in {"core", "critical"} and not defn.core:
                continue

            prev = previous_quotes.get(code)
            if prev is None:
                continue
            # Fiyat değişmediyse (kapalı piyasa veya aynı tick) otomatik alarm üretme
            if math.isclose(quote.price, prev.price, rel_tol=1e-7, abs_tol=1e-7):
                continue

            vol_mult = VOLATILITY_MULTIPLIER.get(code, 1.0) * mode_mult
            fired_for_code = False

            # --- A. Kısa vadeli ani sıçrama / düşüş (Spike) ---
            ref = self.storage.get_reference_price_in_window(
                code,
                self.settings.spike_window_minutes,
                now_epoch=now_ts,
            )
            if ref is not None:
                ref_price, age_min = ref
                if ref_price > 0:
                    delta_pct = ((quote.price - ref_price) / ref_price) * 100.0
                    spike_limit = self.settings.spike_threshold_pct * vol_mult
                    if abs(delta_pct) >= spike_limit:
                        direction = "spike_up" if delta_pct > 0 else "spike_down"
                        last_ep = self.storage.last_alert_epoch(code, direction)
                        if last_ep is None or (now_ts - last_ep) >= cooldown_sec:
                            verb = "hızla yükseldi" if delta_pct > 0 else "sert geri çekildi"
                            arrow = "🚀" if delta_pct > 0 else "🔻"
                            sev = "critical" if abs(delta_pct) >= spike_limit * 1.6 else "warning"
                            events.append(
                                AlertEvent(
                                    code=code,
                                    name=quote.name,
                                    market=quote.market,
                                    group=quote.group,
                                    alert_type=direction,
                                    severity=sev,
                                    headline=f"{arrow} Ani Hareket: {quote.name} ({code}) {delta_pct:+.2f}%",
                                    detail=(
                                        f"Son ~{int(round(age_min))} dakikada {verb} "
                                        f"({_format_num(ref_price)} → {_format_num(quote.price)})."
                                    ),
                                    quote=quote,
                                    delta_pct=delta_pct,
                                    window_minutes=int(round(age_min)),
                                )
                            )
                            self.storage.record_alert(
                                code=code,
                                alert_type=direction,
                                bucket=f"spike_{int(abs(delta_pct) * 10)}",
                                trading_day=day,
                                severity=sev,
                                headline=f"{code} {delta_pct:+.2f}%",
                                now_epoch=now_ts,
                            )
                            fired_for_code = True

            # --- B. Günlük % Değişim Basamak Kırılımı ---
            if quote.change_pct is not None:
                abs_chg = abs(quote.change_pct)
                scaled_milestones = [round(m * vol_mult, 2) for m in self.settings.daily_milestones_pct]
                crossed = [m for m in scaled_milestones if abs_chg >= m]
                if crossed:
                    top_level = max(crossed)
                    direction = "milestone_up" if quote.change_pct > 0 else "milestone_down"
                    bucket = f"{top_level:.2f}"
                    if not self.storage.has_alert_for_day(code, direction, bucket, day):
                        if not fired_for_code:
                            arrow = "📈" if quote.change_pct > 0 else "📉"
                            dir_word = "artış" if quote.change_pct > 0 else "düşüş"
                            sev = "critical" if top_level >= scaled_milestones[min(1, len(scaled_milestones) - 1)] else "warning"
                            events.append(
                                AlertEvent(
                                    code=code,
                                    name=quote.name,
                                    market=quote.market,
                                    group=quote.group,
                                    alert_type=direction,
                                    severity=sev,
                                    headline=f"{arrow} Eşik Kırılımı: {quote.name} ({code}) %{quote.change_pct:+.2f}",
                                    detail=f"Günlük %{top_level:.1f} {dir_word} eşiği aşıldı.",
                                    quote=quote,
                                )
                            )
                            fired_for_code = True
                        # Alt basamakları da işaretle ki geri çekilip tekrar çıkarken eski basamaklar çalmasın
                        for lv in crossed:
                            self.storage.record_alert(
                                code=code,
                                alert_type=direction,
                                bucket=f"{lv:.2f}",
                                trading_day=day,
                                severity="info",
                                headline=f"{code} %{quote.change_pct:+.2f}",
                                now_epoch=now_ts,
                            )

            # --- C. 52 Haftalık (Yıllık) Zirve / Dip Kırılımı ---
            if not fired_for_code and quote.year_high and prev.price < quote.year_high <= quote.price:
                if not self.storage.has_alert_for_day(code, "year_high", "52w", day):
                    events.append(
                        AlertEvent(
                            code=code,
                            name=quote.name,
                            market=quote.market,
                            group=quote.group,
                            alert_type="year_high",
                            severity="critical",
                            headline=f"🏆 Yıllık Zirve: {quote.name} ({code}) 52 Haftanın En Yükseğinde!",
                            detail=f"Yıllık zirve ({_format_num(quote.year_high)}) yukarı kırıldı.",
                            quote=quote,
                        )
                    )
                    self.storage.record_alert(
                        code=code,
                        alert_type="year_high",
                        bucket="52w",
                        trading_day=day,
                        severity="critical",
                        headline=f"{code} 52W High",
                        now_epoch=now_ts,
                    )
                    fired_for_code = True
            elif not fired_for_code and quote.year_low and prev.price > quote.year_low >= quote.price:
                if not self.storage.has_alert_for_day(code, "year_low", "52w", day):
                    events.append(
                        AlertEvent(
                            code=code,
                            name=quote.name,
                            market=quote.market,
                            group=quote.group,
                            alert_type="year_low",
                            severity="critical",
                            headline=f"⚠️ Yıllık Dip: {quote.name} ({code}) 52 Haftanın En Düşüğünde!",
                            detail=f"Yıllık dip ({_format_num(quote.year_low)}) aşağı kırıldı.",
                            quote=quote,
                        )
                    )
                    self.storage.record_alert(
                        code=code,
                        alert_type="year_low",
                        bucket="52w",
                        trading_day=day,
                        severity="critical",
                        headline=f"{code} 52W Low",
                        now_epoch=now_ts,
                    )
                    fired_for_code = True

            # --- D. Gün İçi Yeni Zirve / Dip Kırılımı ---
            min_brk = self.settings.breakout_min_daily_pct * vol_mult
            last_any_ep = self.storage.last_alert_epoch(code, None)
            within_symbol_cooldown = (
                last_any_ep is not None and (now_ts - last_any_ep) < cooldown_sec
            )
            if (
                not fired_for_code
                and not within_symbol_cooldown
                and quote.change_pct is not None
                and abs(quote.change_pct) >= min_brk
            ):
                if (
                    quote.high
                    and prev.high
                    and quote.high > prev.high
                    and quote.change_pct > 0
                    and quote.price >= quote.high * 0.999
                ):
                    last_ep = self.storage.last_alert_epoch(code, "day_high")
                    if last_ep is None or (now_ts - last_ep) >= cooldown_sec * 2:
                        events.append(
                            AlertEvent(
                                code=code,
                                name=quote.name,
                                market=quote.market,
                                group=quote.group,
                                alert_type="day_high",
                                severity="info",
                                headline=f"⬆️ Gün İçi Yeni Zirve: {quote.name} ({code})",
                                detail=(
                                    f"Gün içi zirve yenilendi: {_format_num(prev.high)} → "
                                    f"{_format_num(quote.high)} (Günlük %{quote.change_pct:+.2f})."
                                ),
                                quote=quote,
                            )
                        )
                        self.storage.record_alert(
                            code=code,
                            alert_type="day_high",
                            bucket="intraday",
                            trading_day=day,
                            severity="info",
                            headline=f"{code} Day High",
                            now_epoch=now_ts,
                        )
                elif (
                    quote.low
                    and prev.low
                    and quote.low < prev.low
                    and quote.change_pct < 0
                    and quote.price <= quote.low * 1.001
                ):
                    last_ep = self.storage.last_alert_epoch(code, "day_low")
                    if last_ep is None or (now_ts - last_ep) >= cooldown_sec * 2:
                        events.append(
                            AlertEvent(
                                code=code,
                                name=quote.name,
                                market=quote.market,
                                group=quote.group,
                                alert_type="day_low",
                                severity="info",
                                headline=f"⬇️ Gün İçi Yeni Dip: {quote.name} ({code})",
                                detail=(
                                    f"Gün içi dip yenilendi: {_format_num(prev.low)} → "
                                    f"{_format_num(quote.low)} (Günlük %{quote.change_pct:+.2f})."
                                ),
                                quote=quote,
                            )
                        )
                        self.storage.record_alert(
                            code=code,
                            alert_type="day_low",
                            bucket="intraday",
                            trading_day=day,
                            severity="info",
                            headline=f"{code} Day Low",
                            now_epoch=now_ts,
                        )

        return events
