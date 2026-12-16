from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

import yaml
from dotenv import load_dotenv

from src.models import IndexDefinition

BASE_DIR = Path(__file__).resolve().parent.parent


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "evet", "on"}


def _parse_int(value: str | None, default: int, minimum: int = 1) -> int:
    if value is None or not value.strip():
        return default
    try:
        return max(minimum, int(value.strip()))
    except ValueError:
        return default


def _parse_float(value: str | None, default: float, minimum: float = 0.05) -> float:
    if value is None or not value.strip():
        return default
    try:
        return max(minimum, float(value.strip().replace(",", ".")))
    except ValueError:
        return default


def _parse_float_tuple(value: str | None, default: tuple[float, ...]) -> tuple[float, ...]:
    if not value or not value.strip():
        return default
    parsed: list[float] = []
    for part in value.split(","):
        s = part.strip()
        if not s:
            continue
        try:
            v = float(s)
            if v > 0:
                parsed.append(v)
        except ValueError:
            continue
    return tuple(sorted(set(parsed))) if parsed else default


@dataclass(frozen=True)
class Settings:
    """Uygulama yapılandırma ayarları."""

    telegram_bot_token: str
    telegram_chat_id: str
    gemini_api_key: str
    gemini_model: str
    gemini_fallback_models: tuple[str, ...]
    ai_commentary_enabled: bool
    poll_interval_seconds: int
    off_hours_poll_seconds: int
    live_ticker_enabled: bool
    live_ticker_update_seconds: int
    live_ticker_heartbeat_seconds: int
    public_base_url: str
    alert_mode: str  # all | core | critical | silent
    spike_threshold_pct: float
    spike_window_minutes: int
    daily_milestones_pct: tuple[float, ...]
    alert_cooldown_minutes: int
    breakout_min_daily_pct: float
    summary_times: tuple[str, ...]
    db_path: Path
    indices_path: Path
    log_level: str

    def require_telegram(self) -> None:
        if not self.telegram_bot_token:
            raise ValueError(
                "TELEGRAM_BOT_TOKEN ayarlı değil. Lütfen @BotFather'dan aldığınız token'ı .env dosyasına ekleyin."
            )
        if not self.telegram_chat_id:
            raise ValueError(
                "TELEGRAM_CHAT_ID ayarlı değil. Lütfen sohbet ID'nizi .env dosyasına ekleyin."
            )


def load_settings(env_path: Path | None = None) -> Settings:
    """Ortam değişkenlerini (.env dahil) yükler."""
    target_env = env_path or (BASE_DIR / ".env")
    if target_env.exists():
        load_dotenv(dotenv_path=target_env, override=False)
    else:
        load_dotenv(override=False)

    raw_db = Path(os.getenv("DB_PATH", "data/market_agent.db"))
    db_path = raw_db if raw_db.is_absolute() else (BASE_DIR / raw_db)

    raw_indices = Path(os.getenv("INDICES_PATH", "config/indices.yaml"))
    indices_path = raw_indices if raw_indices.is_absolute() else (BASE_DIR / raw_indices)

    alert_mode = os.getenv("ALERT_MODE", "core").strip().lower()
    if alert_mode not in {"all", "core", "critical", "silent"}:
        alert_mode = "core"

    raw_summary = os.getenv("SUMMARY_TIMES", "10:05,13:30,18:15,23:15")
    summary_times = tuple(
        part.strip()
        for part in raw_summary.split(",")
        if re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", part.strip())
    )

    default_fallbacks = "gemini-3.1-flash-lite,gemini-3.7-flash,gemini-3.6-flash,gemini-3.5-flash,gemini-3.8-flash"
    raw_fallbacks = os.getenv("GEMINI_FALLBACK_MODELS", default_fallbacks)
    fallback_models = tuple(p.strip() for p in raw_fallbacks.split(",") if p.strip())

    public_base_url = (
        os.getenv("PUBLIC_BASE_URL")
        or os.getenv("RENDER_EXTERNAL_URL")
        or ""
    ).strip().rstrip("/")

    return Settings(
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
        or "gemini-3.5-flash-lite",
        gemini_fallback_models=fallback_models,
        ai_commentary_enabled=_parse_bool(os.getenv("AI_COMMENTARY_ENABLED"), True),
        poll_interval_seconds=_parse_int(os.getenv("POLL_INTERVAL_SECONDS"), 45, minimum=15),
        off_hours_poll_seconds=_parse_int(os.getenv("OFF_HOURS_POLL_SECONDS"), 300, minimum=60),
        live_ticker_enabled=_parse_bool(os.getenv("LIVE_TICKER_ENABLED"), True),
        live_ticker_update_seconds=_parse_int(
            os.getenv("LIVE_TICKER_UPDATE_SECONDS"), 8, minimum=5
        ),
        live_ticker_heartbeat_seconds=_parse_int(
            os.getenv("LIVE_TICKER_HEARTBEAT_SECONDS"), 60, minimum=15
        ),
        public_base_url=public_base_url,
        alert_mode=alert_mode,
        spike_threshold_pct=_parse_float(os.getenv("SPIKE_THRESHOLD_PCT"), 1.0, minimum=0.1),
        spike_window_minutes=_parse_int(os.getenv("SPIKE_WINDOW_MINUTES"), 15, minimum=1),
        daily_milestones_pct=_parse_float_tuple(
            os.getenv("DAILY_MILESTONES_PCT"), (1.5, 3.0, 5.0, 7.5)
        ),
        alert_cooldown_minutes=_parse_int(os.getenv("ALERT_COOLDOWN_MINUTES"), 20, minimum=1),
        breakout_min_daily_pct=_parse_float(
            os.getenv("BREAKOUT_MIN_DAILY_PCT"), 1.5, minimum=0.2
        ),
        summary_times=summary_times,
        db_path=db_path,
        indices_path=indices_path,
        log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO",
    )


def load_indices(path: Path, include_disabled: bool = False) -> list[IndexDefinition]:
    """YAML kataloğundan takip edilecek endeksleri yükler."""
    if not path.exists():
        raise FileNotFoundError(f"Endeks katalog dosyası bulunamadı: {path}")

    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}

    raw_list = data.get("indices", [])
    result: list[IndexDefinition] = []
    seen_codes: set[str] = set()
    for entry in raw_list:
        enabled = bool(entry.get("enabled", True))
        if not include_disabled and not enabled:
            continue
        code = str(entry["code"]).strip().upper()
        if code in seen_codes:
            continue
        seen_codes.add(code)
        result.append(
            IndexDefinition(
                code=code,
                name=str(entry["name"]).strip(),
                market=str(entry.get("market", "BIST")).strip().upper(),
                group=str(entry.get("group", "bist_sektor")).strip(),
                currency=str(entry.get("currency", "Puan")).strip(),
                core=bool(entry.get("core", False)),
                ticker_featured=bool(entry.get("ticker_featured", False)),
                isyatirim_code=(str(entry["isyatirim_code"]).strip() if entry.get("isyatirim_code") else None),
                tv_symbol=(str(entry["tv_symbol"]).strip() if entry.get("tv_symbol") else None),
                yahoo_symbol=(str(entry["yahoo_symbol"]).strip() if entry.get("yahoo_symbol") else None),
                enabled=enabled,
            )
        )
    return result
