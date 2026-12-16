from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


GROUP_LABELS: dict[str, str] = {
    "bist_ana": "🇹🇷 BIST Ana Endeksler",
    "bist_sektor": "🏭 BIST Banka & Sektör Endeksleri",
    "bist_katilim": "🟢 BIST Katılım Endeksleri",
    "bist_ozel": "⭐ BIST Tematik & Özel Endeksler",
    "bist_sehir": "🏙️ BIST Şehir Endeksleri",
    "global_us": "🇺🇸 ABD Endeksleri",
    "global_eu": "🇪🇺 Avrupa Endeksleri",
    "global_asia": "🌏 Asya-Pasifik Endeksleri",
    "global_em": "🌎 Diğer Dünya & Gelişen Piyasalar",
    "macro": "💱 Döviz, Emtia & Makro Göstergeler",
}


@dataclass(frozen=True)
class IndexDefinition:
    """YAML kataloğundan yüklenen tek bir endeks veya gösterge tanımı."""

    code: str
    name: str
    market: str  # BIST | GLOBAL | MACRO
    group: str
    currency: str = "Puan"
    core: bool = False
    ticker_featured: bool = False
    isyatirim_code: str | None = None
    tv_symbol: str | None = None
    yahoo_symbol: str | None = None
    enabled: bool = True


@dataclass
class MarketQuote:
    """Bir endeks için tek bir anlık fiyat/durum kaydı."""

    code: str
    name: str
    market: str
    group: str
    price: float
    prev_close: float | None = None
    change_abs: float | None = None
    change_pct: float | None = None
    open_price: float | None = None
    high: float | None = None
    low: float | None = None
    volume_tl: float | None = None
    week_change_pct: float | None = None
    month_change_pct: float | None = None
    ytd_change_pct: float | None = None
    year_high: float | None = None
    year_low: float | None = None
    rsi: float | None = None
    tech_rating: float | None = None  # TradingView Recommend.All (-1 .. +1)
    source: str = ""
    update_mode: str = ""  # streaming | delayed_15m | isyatirim | yahoo
    updated_at: datetime | None = None
    fetched_at: datetime | None = None
    currency: str = "Puan"

    @property
    def tech_signal_tr(self) -> str | None:
        if self.tech_rating is None:
            return None
        if self.tech_rating >= 0.5:
            return "Güçlü Al"
        if self.tech_rating >= 0.1:
            return "Al"
        if self.tech_rating <= -0.5:
            return "Güçlü Sat"
        if self.tech_rating <= -0.1:
            return "Sat"
        return "Nötr"

    @property
    def latency_badge(self) -> str:
        mode = (self.update_mode or "").lower()
        if mode == "streaming":
            return "Canlı"
        if "delayed" in mode or "isyatirim" in mode:
            return "Piyasa Akışı"
        return self.source or "Veri"


@dataclass
class AlertEvent:
    """Alarm motorunun ürettiği anlık bildirim olayı."""

    code: str
    name: str
    market: str
    group: str
    alert_type: str  # spike_up | spike_down | milestone_up | milestone_down | day_high | day_low | year_high | year_low | custom
    severity: Literal["info", "warning", "critical"]
    headline: str
    detail: str
    quote: MarketQuote
    delta_pct: float | None = None
    window_minutes: int | None = None
    custom_alert_id: int | None = None
    ai_commentary: str | None = None


@dataclass
class CustomAlertRule:
    """Kullanıcının /alarm komutuyla tanımladığı özel hedef alarmı."""

    id: int
    code: str
    metric: str  # price | pct
    operator: str  # > | <
    threshold: float
    created_at: str
    active: bool = True


class MarketCommentary(BaseModel):
    """Gemini API tarafından üretilen kısa ve yalın piyasa yorumu şeması."""

    headline: str = Field(
        description="En fazla 90 karakterlik sade ve net başlık."
    )
    bullets: list[str] = Field(
        default_factory=list,
        description="Verilen endeks rakamlarına dayalı 2-4 kısa, jargonsuz madde.",
    )
    takeaway: str = Field(
        description="Piyasa havasını özetleyen tek, anlaşılır cümle (yatırım tavsiyesi içermez)."
    )


class MarketQAOutput(BaseModel):
    """Telegram serbest soru-cevap yanıt şeması."""

    answer: str = Field(
        description="Sadece verilen canlı endeks verilerine dayalı yalın Türkçe yanıt."
    )
    highlights: list[str] = Field(
        default_factory=list,
        description="Öne çıkan 1-4 sayısal veri maddesi.",
    )
    referenced_codes: list[str] = Field(
        default_factory=list,
        description="Yanıtta bahsedilen endeks kodları (ör. XU100, XBANK, SPX).",
    )
