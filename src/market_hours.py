from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time
from zoneinfo import ZoneInfo

ISTANBUL_TZ = ZoneInfo("Europe/Istanbul")
NEW_YORK_TZ = ZoneInfo("America/New_York")
BERLIN_TZ = ZoneInfo("Europe/Berlin")
TOKYO_TZ = ZoneInfo("Asia/Tokyo")


@dataclass(frozen=True)
class SessionStatus:
    """Küresel ve yerel borsaların anlık seans durumu."""

    bist_open: bool
    eu_open: bool
    us_open: bool
    asia_open: bool

    @property
    def any_major_open(self) -> bool:
        return self.bist_open or self.eu_open or self.us_open or self.asia_open

    def badge_text(self) -> str:
        active: list[str] = []
        if self.bist_open:
            active.append("🇹🇷 BIST")
        if self.eu_open:
            active.append("🇪🇺 Avrupa")
        if self.us_open:
            active.append("🇺🇸 ABD")
        if self.asia_open:
            active.append("🌏 Asya")
        if not active:
            return "🌙 Seans Dışı (Kapalı)"
        return "🟢 Açık: " + " · ".join(active)


def _in_weekday_window(now_utc: datetime, tz: ZoneInfo, start: time, end: time) -> bool:
    local = now_utc.astimezone(tz)
    if local.weekday() >= 5:  # Cumartesi=5, Pazar=6
        return False
    cur = local.time()
    return start <= cur <= end


def get_session_status(now: datetime | None = None) -> SessionStatus:
    """Verilen (veya mevcut) zamana göre BIST, Avrupa, ABD ve Asya seans durumunu döner."""
    ref = now or datetime.now(ISTANBUL_TZ)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=ISTANBUL_TZ)

    return SessionStatus(
        # BIST: 09:55 teorik eşleşme -> 18:12 kapanış seansı sonu (TSİ)
        bist_open=_in_weekday_window(ref, ISTANBUL_TZ, time(9, 55), time(18, 12)),
        # Avrupa (DAX/CAC/FTSE): 09:00 -> 17:35 CET/CEST
        eu_open=_in_weekday_window(ref, BERLIN_TZ, time(9, 0), time(17, 35)),
        # ABD (NYSE/NASDAQ): 09:30 -> 16:05 EST/EDT
        us_open=_in_weekday_window(ref, NEW_YORK_TZ, time(9, 30), time(16, 5)),
        # Asya (Tokyo/Hong Kong): 09:00 -> 16:00 JST
        asia_open=_in_weekday_window(ref, TOKYO_TZ, time(9, 0), time(16, 0)),
    )


def get_istanbul_now() -> datetime:
    return datetime.now(ISTANBUL_TZ)
