from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from src.models import CustomAlertRule, MarketQuote

ISTANBUL_TZ = ZoneInfo("Europe/Istanbul")


def _quote_to_dict(q: MarketQuote) -> dict[str, Any]:
    return {
        "code": q.code,
        "name": q.name,
        "market": q.market,
        "group": q.group,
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
        "tech_rating": q.tech_rating,
        "source": q.source,
        "update_mode": q.update_mode,
        "updated_at": q.updated_at.isoformat() if q.updated_at else None,
        "fetched_at": q.fetched_at.isoformat() if q.fetched_at else None,
        "currency": q.currency,
    }


def _dict_to_quote(d: dict[str, Any]) -> MarketQuote:
    def _parse_dt(val: Any) -> datetime | None:
        if not val or not isinstance(val, str):
            return None
        try:
            return datetime.fromisoformat(val)
        except ValueError:
            return None

    return MarketQuote(
        code=str(d["code"]),
        name=str(d["name"]),
        market=str(d["market"]),
        group=str(d["group"]),
        price=float(d["price"]),
        prev_close=d.get("prev_close"),
        change_abs=d.get("change_abs"),
        change_pct=d.get("change_pct"),
        open_price=d.get("open_price"),
        high=d.get("high"),
        low=d.get("low"),
        volume_tl=d.get("volume_tl"),
        week_change_pct=d.get("week_change_pct"),
        month_change_pct=d.get("month_change_pct"),
        ytd_change_pct=d.get("ytd_change_pct"),
        year_high=d.get("year_high"),
        year_low=d.get("year_low"),
        rsi=d.get("rsi"),
        tech_rating=d.get("tech_rating"),
        source=str(d.get("source") or ""),
        update_mode=str(d.get("update_mode") or ""),
        updated_at=_parse_dt(d.get("updated_at")),
        fetched_at=_parse_dt(d.get("fetched_at")),
        currency=str(d.get("currency") or "Puan"),
    )


class MarketStorage:
    """SQLite tabanlı canlı fiyat, geçmiş snapshot, alarm ve bot durumu deposu."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS latest_quotes (
                    code TEXT PRIMARY KEY,
                    market TEXT NOT NULL,
                    grp TEXT NOT NULL,
                    price REAL NOT NULL,
                    change_pct REAL,
                    payload_json TEXT NOT NULL,
                    updated_epoch REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS quote_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT NOT NULL,
                    price REAL NOT NULL,
                    change_pct REAL,
                    high REAL,
                    low REAL,
                    ts_epoch REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_qh_code_ts ON quote_history (code, ts_epoch);

                CREATE TABLE IF NOT EXISTS alert_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT NOT NULL,
                    alert_type TEXT NOT NULL,
                    bucket TEXT NOT NULL,
                    trading_day TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    headline TEXT NOT NULL,
                    created_epoch REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ah_lookup
                    ON alert_history (code, alert_type, bucket, trading_day);

                CREATE TABLE IF NOT EXISTS custom_alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT NOT NULL,
                    metric TEXT NOT NULL,
                    operator TEXT NOT NULL,
                    threshold REAL NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    triggered_at TEXT
                );

                CREATE TABLE IF NOT EXISTS bot_state (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )

    # --- Bot State ---
    def get_state(self, key: str, default: str | None = None) -> str | None:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM bot_state WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else default

    def set_state(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO bot_state (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    def is_paused(self) -> bool:
        return self.get_state("paused", "0") == "1"

    def set_paused(self, paused: bool) -> None:
        self.set_state("paused", "1" if paused else "0")

    def get_alert_mode(self, default: str = "core") -> str:
        val = (self.get_state("alert_mode") or default).strip().lower()
        return val if val in {"all", "core", "critical", "silent"} else default

    def set_alert_mode(self, mode: str) -> None:
        if mode not in {"all", "core", "critical", "silent"}:
            raise ValueError(f"Geçersiz alarm modu: {mode}")
        self.set_state("alert_mode", mode)

    def get_live_ticker_message_id(self) -> int | None:
        raw = self.get_state("live_ticker_message_id")
        if not raw:
            return None
        try:
            return int(raw)
        except ValueError:
            return None

    def set_live_ticker_message_id(self, message_id: int | None) -> None:
        self.set_state("live_ticker_message_id", "" if message_id is None else str(message_id))

    # --- Quotes & History ---
    def get_latest_quotes(self) -> dict[str, MarketQuote]:
        with self._connect() as conn:
            rows = conn.execute("SELECT code, payload_json FROM latest_quotes").fetchall()
        result: dict[str, MarketQuote] = {}
        for row in rows:
            try:
                result[str(row["code"])] = _dict_to_quote(json.loads(row["payload_json"]))
            except Exception:
                continue
        return result

    def save_quotes(self, quotes: dict[str, MarketQuote], *, now_epoch: float | None = None) -> None:
        if not quotes:
            return
        ts = now_epoch if now_epoch is not None else time.time()
        with self._connect() as conn:
            for q in quotes.values():
                payload = json.dumps(_quote_to_dict(q), ensure_ascii=False)
                conn.execute(
                    """
                    INSERT INTO latest_quotes (code, market, grp, price, change_pct, payload_json, updated_epoch)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(code) DO UPDATE SET
                        market = excluded.market,
                        grp = excluded.grp,
                        price = excluded.price,
                        change_pct = excluded.change_pct,
                        payload_json = excluded.payload_json,
                        updated_epoch = excluded.updated_epoch
                    """,
                    (q.code, q.market, q.group, q.price, q.change_pct, payload, ts),
                )
                conn.execute(
                    """
                    INSERT INTO quote_history (code, price, change_pct, high, low, ts_epoch)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (q.code, q.price, q.change_pct, q.high, q.low, ts),
                )

    def prune_old_history(self, keep_hours: int = 48) -> int:
        cutoff = time.time() - keep_hours * 3600
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM quote_history WHERE ts_epoch < ?", (cutoff,))
            return cur.rowcount

    def get_reference_price_in_window(
        self,
        code: str,
        window_minutes: int,
        *,
        now_epoch: float | None = None,
    ) -> tuple[float, float] | None:
        """
        Son `window_minutes` dakika içindeki en eski (referans) fiyat ve yaşını (dk) döner.
        Örn. 15 dakikalık pencere içinde fiyatın nereden nereye hareket ettiğini ölçer.
        """
        now_ts = now_epoch if now_epoch is not None else time.time()
        window_start = now_ts - window_minutes * 60
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT price, ts_epoch
                FROM quote_history
                WHERE code = ? AND ts_epoch >= ? AND ts_epoch < ?
                ORDER BY ts_epoch ASC
                LIMIT 1
                """,
                (code, window_start, now_ts - 1.0),
            ).fetchone()
        if not row:
            return None
        age_minutes = max(1.0, (now_ts - float(row["ts_epoch"])) / 60.0)
        return float(row["price"]), age_minutes

    # --- Alert History & Cooldowns ---
    def has_alert_for_day(self, code: str, alert_type: str, bucket: str, trading_day: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM alert_history
                WHERE code = ? AND alert_type = ? AND bucket = ? AND trading_day = ?
                LIMIT 1
                """,
                (code, alert_type, bucket, trading_day),
            ).fetchone()
            return row is not None

    def last_alert_epoch(self, code: str, alert_type: str | None = None) -> float | None:
        with self._connect() as conn:
            if alert_type is None:
                row = conn.execute(
                    """
                    SELECT created_epoch FROM alert_history
                    WHERE code = ?
                    ORDER BY created_epoch DESC
                    LIMIT 1
                    """,
                    (code,),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT created_epoch FROM alert_history
                    WHERE code = ? AND alert_type = ?
                    ORDER BY created_epoch DESC
                    LIMIT 1
                    """,
                    (code, alert_type),
                ).fetchone()
            return float(row["created_epoch"]) if row else None

    def record_alert(
        self,
        *,
        code: str,
        alert_type: str,
        bucket: str,
        trading_day: str,
        severity: str,
        headline: str,
        now_epoch: float | None = None,
    ) -> None:
        ts = now_epoch if now_epoch is not None else time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO alert_history
                    (code, alert_type, bucket, trading_day, severity, headline, created_epoch)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (code, alert_type, bucket, trading_day, severity, headline, ts),
            )

    def get_recent_alerts(self, limit: int = 10) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT code, alert_type, severity, headline, created_epoch
                FROM alert_history
                ORDER BY created_epoch DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def count_alerts_today(self, trading_day: str | None = None) -> int:
        day = trading_day or datetime.now(ISTANBUL_TZ).strftime("%Y-%m-%d")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM alert_history WHERE trading_day = ?",
                (day,),
            ).fetchone()
            return int(row["cnt"]) if row else 0

    # --- Custom Alerts (/alarm) ---
    def add_custom_alert(
        self,
        *,
        code: str,
        metric: str,
        operator: str,
        threshold: float,
    ) -> CustomAlertRule:
        now_str = datetime.now(ISTANBUL_TZ).strftime("%Y-%m-%d %H:%M TSİ")
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO custom_alerts (code, metric, operator, threshold, active, created_at)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (code.upper(), metric, operator, threshold, now_str),
            )
            rule_id = int(cur.lastrowid or 0)
        return CustomAlertRule(
            id=rule_id,
            code=code.upper(),
            metric=metric,
            operator=operator,
            threshold=threshold,
            created_at=now_str,
            active=True,
        )

    def list_custom_alerts(self, *, active_only: bool = True) -> list[CustomAlertRule]:
        query = "SELECT * FROM custom_alerts"
        if active_only:
            query += " WHERE active = 1"
        query += " ORDER BY id ASC"
        with self._connect() as conn:
            rows = conn.execute(query).fetchall()
        return [
            CustomAlertRule(
                id=int(r["id"]),
                code=str(r["code"]),
                metric=str(r["metric"]),
                operator=str(r["operator"]),
                threshold=float(r["threshold"]),
                created_at=str(r["created_at"]),
                active=bool(r["active"]),
            )
            for r in rows
        ]

    def delete_custom_alert(self, rule_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM custom_alerts WHERE id = ?", (rule_id,))
            return cur.rowcount > 0

    def deactivate_custom_alert(self, rule_id: int) -> None:
        now_str = datetime.now(ISTANBUL_TZ).strftime("%Y-%m-%d %H:%M TSİ")
        with self._connect() as conn:
            conn.execute(
                "UPDATE custom_alerts SET active = 0, triggered_at = ? WHERE id = ?",
                (now_str, rule_id),
            )
