from __future__ import annotations

import asyncio
import html
import logging
import re
from datetime import datetime
from typing import TYPE_CHECKING, Any, Awaitable, Callable
from zoneinfo import ZoneInfo

import httpx

from src.formatter import (
    ALERT_MODE_LABELS,
    format_custom_alerts_html,
    format_group_tables_html,
    format_index_detail_html,
    format_live_ticker_html,
    format_movers_html,
    format_qa_html,
    format_session_summary_html,
)
from src.market_hours import get_session_status
from src.models import GROUP_LABELS, IndexDefinition, MarketQuote
from src.storage import MarketStorage

if TYPE_CHECKING:
    from src.analyzer import MarketAnalyzer
    from src.config import Settings

logger = logging.getLogger(__name__)
ISTANBUL_TZ = ZoneInfo("Europe/Istanbul")

BOT_COMMANDS = [
    {"command": "menu", "description": "Hızlı erişim menüsü ve butonlar"},
    {"command": "canli", "description": "Sabit Canlı Borsa & Dünya Ekranını aç/yenile"},
    {"command": "bist", "description": "BIST 100, BIST 30, Banka ve ana endeksler"},
    {"command": "sektor", "description": "Bankacılık ve tüm BIST sektör endeksleri"},
    {"command": "katilim", "description": "BIST Katılım ve özel/tematik endeksler"},
    {"command": "tum_bist", "description": "İşlem gören tüm BIST endeksleri (62 endeks)"},
    {"command": "global", "description": "ABD, Avrupa, Asya ve dünya endeksleri"},
    {"command": "makro", "description": "Dolar/TL, Euro/TL, DXY, Altın, Brent, ABD10Y"},
    {"command": "endeks", "description": "Tek endeks detayı (ör. /endeks XBANK)"},
    {"command": "enler", "description": "Günün en çok yükselen ve düşen endeksleri"},
    {"command": "ozet", "description": "Gemini AI destekli anlık piyasa özeti"},
    {"command": "alarm", "description": "Özel hedef alarmı (ör. /alarm XU100 > 11000)"},
    {"command": "mod", "description": "Anlık alarm modunu değiştir"},
    {"command": "durum", "description": "Ajan durumu, seanslar ve kaynak sağlığı"},
    {"command": "duraklat", "description": "Otomatik alarmları duraklat"},
    {"command": "devam", "description": "Otomatik alarmları yeniden başlat"},
    {"command": "yardim", "description": "Komut listesi ve kullanım rehberi"},
]

# Kullanıcı doğal dilde veya kısa takma adla endeks sorarsa eşleştirme
CODE_ALIASES: dict[str, str] = {
    "BIST100": "XU100",
    "BIST 100": "XU100",
    "BIST30": "XU030",
    "BIST 30": "XU030",
    "BIST50": "XU050",
    "BIST 50": "XU050",
    "BANKA": "XBANK",
    "BANKACILIK": "XBANK",
    "SINAI": "XUSIN",
    "SINAİ": "XUSIN",
    "MALI": "XUMAL",
    "MALİ": "XUMAL",
    "HIZMET": "XUHIZ",
    "HİZMET": "XUHIZ",
    "TEKNOLOJI": "XUTEK",
    "TEKNOLOJİ": "XUTEK",
    "HOLDING": "XHOLD",
    "HOLDİNG": "XHOLD",
    "HALKA ARZ": "XHARZ",
    "SP500": "SPX",
    "S&P500": "SPX",
    "S&P 500": "SPX",
    "NASDAQ": "NDX",
    "DOW": "DJI",
    "DOW JONES": "DJI",
    "NIKKEI": "NI225",
    "DOLAR": "USDTRY",
    "USD": "USDTRY",
    "EURO": "EURTRY",
    "ALTIN": "GOLD",
    "ONS ALTIN": "GOLD",
    "GUMUS": "SILVER",
    "GÜMÜŞ": "SILVER",
    "PETROL": "BRENT",
}


def live_ticker_keyboard(web_app_url: str = "") -> dict[str, Any]:
    rows: list[list[dict[str, Any]]] = []
    if web_app_url.startswith("https://"):
        rows.append([{"text": "📱 Canlı Ekranı Aç (2 sn Anlık)", "web_app": {"url": web_app_url}}])
    rows.extend(
        [
            [
                {"text": "🔄 Şimdi Yenile", "callback_data": "ticker_refresh"},
                {"text": "🔥 Enler", "callback_data": "show_movers"},
                {"text": "🧠 AI Özet", "callback_data": "show_summary"},
            ],
            [
                {"text": "🇹🇷 BIST Ana", "callback_data": "show_bist"},
                {"text": "🏭 Sektörler", "callback_data": "show_sektor"},
                {"text": "🌍 Global", "callback_data": "show_global"},
            ],
            [
                {"text": "💱 Makro", "callback_data": "show_macro"},
                {"text": "🎯 Alarmlarım", "callback_data": "show_alerts"},
                {"text": "⚙️ Mod", "callback_data": "show_modes"},
            ],
        ]
    )
    return {"inline_keyboard": rows}


def main_menu_keyboard(web_app_url: str = "") -> dict[str, Any]:
    rows: list[list[dict[str, Any]]] = []
    if web_app_url.startswith("https://"):
        rows.append([{"text": "📱 Canlı Borsa Ekranı (2 sn Anlık)", "web_app": {"url": web_app_url}}])
    rows.extend(
        [
            [
                {"text": "📊 Canlı Tablo (Sabit)", "callback_data": "open_live_ticker"},
                {"text": "🧠 AI Piyasa Özeti", "callback_data": "show_summary"},
            ],
            [
                {"text": "🇹🇷 BIST Ana", "callback_data": "show_bist"},
                {"text": "🏭 BIST Sektörler", "callback_data": "show_sektor"},
            ],
            [
                {"text": "🟢 Katılım & Özel", "callback_data": "show_katilim"},
                {"text": "📋 Tüm BIST (62)", "callback_data": "show_tum_bist"},
            ],
            [
                {"text": "🌍 Dünya Endeksleri", "callback_data": "show_global"},
                {"text": "💱 Döviz & Makro", "callback_data": "show_macro"},
            ],
            [
                {"text": "🔥 En Çok Artan/Düşen", "callback_data": "show_movers"},
                {"text": "🎯 Özel Alarmlar", "callback_data": "show_alerts"},
            ],
            [
                {"text": "⚙️ Alarm Modu", "callback_data": "show_modes"},
                {"text": "ℹ️ Sistem Durumu", "callback_data": "show_status"},
            ],
        ]
    )
    return {"inline_keyboard": rows}


def alert_mode_keyboard(current_mode: str) -> dict[str, Any]:
    def _btn(mode_key: str, label: str) -> dict[str, str]:
        prefix = "✅ " if current_mode == mode_key else ""
        return {"text": f"{prefix}{label}", "callback_data": f"mode:{mode_key}"}

    return {
        "inline_keyboard": [
            [_btn("core", "🎯 Ana Endeksler (Önerilen)")],
            [_btn("all", "🔥 Tüm 100+ Endeks")],
            [_btn("critical", "🔴 Sadece Sert Hareketler")],
            [_btn("silent", "🔕 Sessiz (Sadece Canlı Tablo + Özel Alarm)")],
        ]
    }


class TelegramClient:
    """Telegram Bot API istemcisi (mesaj gönderme, canlı mesaj düzenleme, sabitleme, komutlar)."""

    def __init__(self, bot_token: str) -> None:
        self.bot_token = bot_token
        self.base_url = f"https://api.telegram.org/bot{bot_token}"
        self._send_lock = asyncio.Lock()

    async def _post(
        self,
        client: httpx.AsyncClient,
        method: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        resp = await client.post(f"{self.base_url}/{method}", json=payload)
        if resp.status_code == 429:
            data = resp.json()
            retry_after = int(data.get("parameters", {}).get("retry_after", 3))
            logger.warning("Telegram 429 hız limiti (%s), %s sn bekleniyor...", method, retry_after)
            await asyncio.sleep(retry_after + 0.5)
            resp = await client.post(f"{self.base_url}/{method}", json=payload)

        body = resp.json()
        if resp.status_code >= 400 and not body.get("ok"):
            desc = str(body.get("description", resp.text))
            raise RuntimeError(f"Telegram API ({method}) HTTP {resp.status_code}: {desc}")
        if not body.get("ok"):
            raise RuntimeError(f"Telegram API ({method}) hatası: {body}")
        return body

    async def send_message(
        self,
        chat_id: str,
        html_text: str,
        *,
        disable_web_page_preview: bool = True,
        disable_notification: bool = False,
        reply_markup: dict[str, Any] | None = None,
        max_retries: int = 2,
    ) -> int | None:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": html_text[:4090],
            "parse_mode": "HTML",
            "disable_web_page_preview": disable_web_page_preview,
            "disable_notification": disable_notification,
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup

        async with self._send_lock:
            async with httpx.AsyncClient(timeout=15.0) as client:
                for attempt in range(max_retries + 1):
                    try:
                        body = await self._post(client, "sendMessage", payload)
                        await asyncio.sleep(0.55)
                        msg = body.get("result") or {}
                        return int(msg["message_id"]) if "message_id" in msg else None
                    except Exception as exc:
                        if attempt >= max_retries:
                            raise
                        logger.warning(
                            "Telegram sendMessage deneme %d/%d başarısız: %s",
                            attempt + 1,
                            max_retries,
                            exc,
                        )
                        await asyncio.sleep(1.5 * (attempt + 1))
        return None

    async def edit_message_text(
        self,
        chat_id: str,
        message_id: int,
        html_text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
    ) -> bool:
        """
        Var olan mesajı düzenler.
        Mesaj aynıysa True döner; mesaj silinmiş/erişilemiyorsa False döner.
        """
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": html_text[:4090],
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup

        async with self._send_lock:
            async with httpx.AsyncClient(timeout=15.0) as client:
                try:
                    await self._post(client, "editMessageText", payload)
                    return True
                except RuntimeError as exc:
                    msg = str(exc).lower()
                    if "message is not modified" in msg:
                        return True
                    if "message to edit not found" in msg or "message_id_invalid" in msg:
                        return False
                    logger.warning("editMessageText hatası: %s", exc)
                    return True
                except Exception as exc:
                    logger.warning("editMessageText ağ hatası: %s", exc)
                    return True

    async def pin_chat_message(
        self,
        chat_id: str,
        message_id: int,
        *,
        disable_notification: bool = True,
    ) -> None:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                await self._post(
                    client,
                    "pinChatMessage",
                    {
                        "chat_id": chat_id,
                        "message_id": message_id,
                        "disable_notification": disable_notification,
                    },
                )
        except Exception as exc:
            logger.debug("Mesaj sabitlenemedi (yetki kısıtı olabilir): %s", exc)

    async def send_chat_action(self, chat_id: str, action: str = "typing") -> None:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                await client.post(
                    f"{self.base_url}/sendChatAction",
                    json={"chat_id": chat_id, "action": action},
                )
        except Exception:
            pass

    async def answer_callback_query(self, callback_query_id: str, text: str = "") -> None:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                await client.post(
                    f"{self.base_url}/answerCallbackQuery",
                    json={"callback_query_id": callback_query_id, "text": text},
                )
        except Exception:
            pass

    async def set_my_commands(self) -> None:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    f"{self.base_url}/setMyCommands",
                    json={"commands": BOT_COMMANDS},
                )
                resp.raise_for_status()
                logger.info("Telegram bot komut menüsü güncellendi (%d komut).", len(BOT_COMMANDS))
        except Exception as exc:
            logger.warning("setMyCommands çağrısı başarısız: %s", exc)

    async def get_updates(
        self,
        client: httpx.AsyncClient,
        offset: int | None = None,
        timeout: int = 25,
    ) -> list[dict[str, Any]]:
        payload: dict[str, Any] = {
            "timeout": timeout,
            "allowed_updates": ["message", "callback_query"],
        }
        if offset is not None:
            payload["offset"] = offset
        resp = await client.post(
            f"{self.base_url}/getUpdates",
            json=payload,
            timeout=timeout + 10,
        )
        resp.raise_for_status()
        body = resp.json()
        if not body.get("ok"):
            return []
        return body.get("result") or []


async def upsert_live_ticker(
    tg: TelegramClient,
    chat_id: str,
    storage: MarketStorage,
    quotes: dict[str, MarketQuote],
    indices: list[IndexDefinition],
    *,
    default_alert_mode: str,
    web_app_url: str = "",
    force_new: bool = False,
) -> int | None:
    """Sabitlenmiş Canlı Tablo mesajını günceller; yoksa yeni gönderip sabitler."""
    if not quotes:
        return None
    html_text = format_live_ticker_html(
        quotes,
        indices,
        alert_mode=storage.get_alert_mode(default_alert_mode),
        paused=storage.is_paused(),
    )
    keyboard = live_ticker_keyboard(web_app_url)
    existing_id = None if force_new else storage.get_live_ticker_message_id()
    if existing_id is not None:
        ok = await tg.edit_message_text(
            chat_id,
            existing_id,
            html_text,
            reply_markup=keyboard,
        )
        if ok:
            return existing_id

    new_id = await tg.send_message(
        chat_id,
        html_text,
        disable_notification=True,
        reply_markup=keyboard,
    )
    if new_id is not None:
        storage.set_live_ticker_message_id(new_id)
        await tg.pin_chat_message(chat_id, new_id, disable_notification=True)
    return new_id


def _resolve_index_code(raw: str, indices_by_code: dict[str, IndexDefinition]) -> str | None:
    cleaned = raw.strip().upper()
    if not cleaned:
        return None
    if cleaned in indices_by_code:
        return cleaned
    if cleaned in CODE_ALIASES and CODE_ALIASES[cleaned] in indices_by_code:
        return CODE_ALIASES[cleaned]
    # İsim içinde kısmi arama (ör. "banka", "ulaştırma", "nikkei")
    low = raw.strip().lower()
    for code, defn in indices_by_code.items():
        if low in defn.name.lower():
            return code
    return None


def parse_alarm_command(
    args_text: str,
    indices_by_code: dict[str, IndexDefinition],
) -> tuple[str, dict[str, Any]]:
    """
    /alarm komutunu ayrıştırır.
    Dönüş: (action, payload)
      - ("list", {})
      - ("delete", {"id": int})
      - ("add", {"code": str, "metric": "price"|"pct", "operator": ">"|"<", "threshold": float})
      - ("error", {"message": str})
    """
    text = args_text.strip()
    if not text or text.lower() in {"liste", "list"}:
        return "list", {}

    del_match = re.fullmatch(r"(?:sil|delete|del|kaldir|kaldır)\s+#?(\d+)", text, flags=re.IGNORECASE)
    if del_match:
        return "delete", {"id": int(del_match.group(1))}

    # Örnekler: "XU100 > 11000", "XBANK < 13500", "SPX % > 1.5", "XU100 >= 11.200,50"
    m = re.fullmatch(
        r"([A-Za-z0-9_ÇĞİÖŞÜçğıöşü]+)\s*(%)?\s*([<>]=?)\s*([+-]?\d+(?:[.,]\d+)?)\s*(%)?",
        text,
    )
    if not m:
        return "error", {
            "message": (
                "Anlaşılamayan alarm formatı.\n"
                "Örnekler:\n"
                "• <code>/alarm XU100 &gt; 11000</code>\n"
                "• <code>/alarm XBANK &lt; 13500</code>\n"
                "• <code>/alarm SPX % &gt; 1.5</code>\n"
                "• <code>/alarm sil 1</code>"
            )
        }

    raw_code, pct1, op_raw, raw_val, pct2 = m.groups()
    code = _resolve_index_code(raw_code, indices_by_code)
    if not code:
        return "error", {
            "message": f"<code>{html.escape(raw_code)}</code> adında takip edilen bir endeks bulunamadı."
        }

    metric = "pct" if (pct1 or pct2) else "price"
    operator = ">" if op_raw.startswith(">") else "<"
    try:
        threshold = float(raw_val.replace(",", "."))
    except ValueError:
        return "error", {"message": "Geçersiz sayısal eşik değeri."}

    return "add", {
        "code": code,
        "metric": metric,
        "operator": operator,
        "threshold": threshold,
    }


def _help_html() -> str:
    return (
        "<b>📈 Borsa İstanbul &amp; Dünya Endeks Takip Ajanı</b>\n\n"
        "<b>Canlı Ekran &amp; Tablolar:</b>\n"
        "• /canli — Sabitlenen Canlı Özet Tablosunu aç/yenile\n"
        "• /bist — BIST 100, 30, 50 ve ana endeksler\n"
        "• /sektor — Bankacılık (XBANK) ve 28 sektör endeksi\n"
        "• /katilim — BIST Katılım ve tematik/özel endeksler\n"
        "• /tum_bist — İşlem gören tüm 62 BIST endeksi\n"
        "• /global — ABD, Avrupa, Asya ve dünya endeksleri\n"
        "• /makro — Dolar/TL, Euro/TL, DXY, Altın, Brent, ABD 10Y\n"
        "• /enler — Günün en çok yükselen ve düşen endeksleri\n\n"
        "<b>Detay &amp; Yapay Zeka:</b>\n"
        "• /endeks <code>XBANK</code> — Tek endeks detay kartı (direkt <code>XBANK</code> de yazabilirsiniz)\n"
        "• /ozet — Gemini AI destekli anlık piyasa özeti\n"
        "• <i>Sohbete doğrudan soru yazabilirsiniz (ör. \"Bugün hangi BIST sektörleri lider?\")</i>\n\n"
        "<b>Alarmlar &amp; Kontrol:</b>\n"
        "• /alarm — Özel fiyat/% hedefi kur/listele/sil (ör. <code>/alarm XU100 &gt; 11000</code>)\n"
        "• /mod — Anlık alarm hassasiyetini değiştir\n"
        "• /durum — Seans, kaynak sağlığı ve istatistikler\n"
        "• /duraklat · /devam — Otomatik alarmları duraklat/başlat"
    )


async def poll_commands_loop(
    *,
    tg: TelegramClient,
    settings: Settings,
    indices: list[IndexDefinition],
    storage: MarketStorage,
    analyzer: MarketAnalyzer | None,
    refresh_quotes_fn: Callable[[], Awaitable[dict[str, MarketQuote]]],
    stop_event: asyncio.Event,
) -> None:
    """Telegram komutları, inline butonlar ve doğal dil sorularını dinleyen arka plan döngüsü."""
    indices_by_code = {idx.code: idx for idx in indices}
    authorized_chat = settings.telegram_chat_id.strip()
    offset: int | None = None

    async def _get_quotes(force_refresh: bool = False) -> dict[str, MarketQuote]:
        if force_refresh:
            return await refresh_quotes_fn()
        cached = storage.get_latest_quotes()
        return cached if cached else await refresh_quotes_fn()

    async def _send_group(chat_id: str, title: str, group_keys: set[str], sort_by_change: bool = True) -> None:
        quotes = await _get_quotes()
        selected = [quotes[idx.code] for idx in indices if idx.group in group_keys and idx.code in quotes]
        for page in format_group_tables_html(title, selected, sort_by_change=sort_by_change):
            await tg.send_message(chat_id, page)

    async def _send_status(chat_id: str) -> None:
        quotes = storage.get_latest_quotes()
        sess = get_session_status()
        mode = storage.get_alert_mode(settings.alert_mode)
        paused = storage.is_paused()
        last_poll = storage.get_state("last_poll_at") or "Henüz yapılmadı"
        last_stats = storage.get_state("last_fetch_stats") or "-"
        alerts_today = storage.count_alerts_today()
        custom_cnt = len(storage.list_custom_alerts(active_only=True))
        ai_status = f"Aktif ({analyzer.active_model})" if analyzer else "Kapalı (GEMINI_API_KEY yok)"

        text = (
            "<b>ℹ️ Ajan Sistem Durumu</b>\n\n"
            f"• <b>Durum:</b> {'⏸ Duraklatıldı' if paused else '✅ Aktif Çalışıyor'}\n"
            f"• <b>Piyasalar:</b> {html.escape(sess.badge_text())}\n"
            f"• <b>Alarm Modu:</b> {html.escape(ALERT_MODE_LABELS.get(mode, mode))}\n"
            f"• <b>Takip Edilen Endeks:</b> {len(quotes)} / {len(indices)} aktif\n"
            f"• <b>Son Veri Taraması:</b> {html.escape(last_poll)}\n"
            f"• <b>Kaynak Sağlığı:</b> {html.escape(last_stats)}\n"
            f"• <b>Bugünkü Alarmlar:</b> {alerts_today} | <b>Özel Alarmlar:</b> {custom_cnt}\n"
            f"• <b>Yapay Zeka (Gemini):</b> {html.escape(ai_status)}\n"
            f"• <b>Seans Özet Saatleri:</b> {', '.join(settings.summary_times) or 'Kapalı'} TSİ"
        )
        await tg.send_message(chat_id, text, reply_markup=main_menu_keyboard(settings.public_base_url))

    async def _send_summary(chat_id: str) -> None:
        await tg.send_chat_action(chat_id, "typing")
        quotes = await _get_quotes(force_refresh=True)
        commentary = None
        if analyzer is not None and quotes:
            commentary = await analyzer.summarize_market(quotes, slot_label="Anlık Piyasa Özeti")
        html_msg = format_session_summary_html("Anlık BIST & Küresel Piyasa Özeti", quotes, commentary)
        await tg.send_message(chat_id, html_msg)

    async def _handle_action(chat_id: str, action: str) -> None:
        if action == "ticker_refresh":
            quotes = await _get_quotes(force_refresh=True)
            await upsert_live_ticker(
                tg,
                chat_id,
                storage,
                quotes,
                indices,
                default_alert_mode=settings.alert_mode,
                web_app_url=settings.public_base_url,
                force_new=False,
            )
        elif action == "open_live_ticker":
            quotes = await _get_quotes(force_refresh=True)
            await upsert_live_ticker(
                tg,
                chat_id,
                storage,
                quotes,
                indices,
                default_alert_mode=settings.alert_mode,
                web_app_url=settings.public_base_url,
                force_new=True,
            )
        elif action == "show_bist":
            await _send_group(chat_id, GROUP_LABELS["bist_ana"], {"bist_ana"}, sort_by_change=False)
        elif action == "show_sektor":
            await _send_group(chat_id, GROUP_LABELS["bist_sektor"], {"bist_sektor"}, sort_by_change=True)
        elif action == "show_katilim":
            await _send_group(
                chat_id,
                "🟢 BIST Katılım & Tematik Endeksler",
                {"bist_katilim", "bist_ozel"},
                sort_by_change=True,
            )
        elif action == "show_tum_bist":
            await _send_group(
                chat_id,
                "🇹🇷 Tüm Borsa İstanbul Endeksleri",
                {"bist_ana", "bist_sektor", "bist_katilim", "bist_ozel", "bist_sehir"},
                sort_by_change=True,
            )
        elif action == "show_global":
            await _send_group(
                chat_id,
                "🇺🇸 ABD & 🇪🇺 Avrupa Endeksleri",
                {"global_us", "global_eu"},
                sort_by_change=False,
            )
            await _send_group(
                chat_id,
                "🌏 Asya & 🌎 Gelişen Piyasalar",
                {"global_asia", "global_em"},
                sort_by_change=False,
            )
        elif action == "show_macro":
            await _send_group(chat_id, GROUP_LABELS["macro"], {"macro"}, sort_by_change=False)
        elif action == "show_movers":
            quotes = await _get_quotes()
            await tg.send_message(chat_id, format_movers_html(quotes))
        elif action == "show_summary":
            await _send_summary(chat_id)
        elif action == "show_alerts":
            quotes = await _get_quotes()
            rules = storage.list_custom_alerts(active_only=True)
            await tg.send_message(chat_id, format_custom_alerts_html(rules, quotes))
        elif action == "show_modes":
            cur = storage.get_alert_mode(settings.alert_mode)
            await tg.send_message(
                chat_id,
                f"<b>⚙️ Anlık Alarm Modu</b>\nMevcut: {html.escape(ALERT_MODE_LABELS.get(cur, cur))}\n\n"
                "Değiştirmek için aşağıdan seçin:",
                reply_markup=alert_mode_keyboard(cur),
            )
        elif action == "show_status":
            await _send_status(chat_id)
        elif action.startswith("mode:"):
            new_mode = action.split(":", 1)[1]
            if new_mode in ALERT_MODE_LABELS:
                storage.set_alert_mode(new_mode)
                await tg.send_message(
                    chat_id,
                    f"✅ Alarm modu güncellendi:\n<b>{html.escape(ALERT_MODE_LABELS[new_mode])}</b>",
                )

    async with httpx.AsyncClient(timeout=40.0) as poll_client:
        while not stop_event.is_set():
            try:
                updates = await tg.get_updates(poll_client, offset=offset, timeout=20)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("Telegram getUpdates hatası: %s", exc)
                await asyncio.sleep(3.0)
                continue

            for upd in updates:
                offset = int(upd["update_id"]) + 1

                # 1. Inline buton tıklaması
                cb = upd.get("callback_query")
                if cb:
                    cb_id = str(cb["id"])
                    cb_chat_id = str(cb.get("message", {}).get("chat", {}).get("id", ""))
                    if authorized_chat and cb_chat_id != authorized_chat:
                        await tg.answer_callback_query(cb_id, "Yetkisiz sohbet.")
                        continue
                    data = str(cb.get("data") or "")
                    await tg.answer_callback_query(cb_id, "İşleniyor...")
                    try:
                        await _handle_action(cb_chat_id, data)
                    except Exception as exc:
                        logger.exception("Callback işleme hatası (%s): %s", data, exc)
                    continue

                # 2. Metin mesajı / komut
                msg = upd.get("message")
                if not msg or not msg.get("text"):
                    continue
                chat_id = str(msg["chat"]["id"])
                text = str(msg["text"]).strip()

                if authorized_chat and chat_id != authorized_chat:
                    if text.startswith("/start"):
                        await tg.send_message(
                            chat_id,
                            f"Merhaba! Bu sohbetin ID'si: <code>{chat_id}</code>\n"
                            "Bu bot farklı bir TELEGRAM_CHAT_ID için yetkilendirilmiştir.",
                        )
                    continue

                try:
                    parts = text.split(maxsplit=1)
                    cmd = parts[0].split("@")[0].lower()
                    arg = parts[1].strip() if len(parts) > 1 else ""

                    if cmd in {"/start", "/menu"}:
                        await tg.send_message(
                            chat_id,
                            f"<b>📈 Borsa &amp; Dünya Endeks Ajanı</b>\n"
                            f"Sohbet ID: <code>{chat_id}</code> · {len(indices)} endeks takipte.\n\n"
                            "Aşağıdaki butonlardan hızlıca canlı tablo ve raporlara ulaşabilirsiniz:",
                            reply_markup=main_menu_keyboard(settings.public_base_url),
                        )
                    elif cmd in {"/yardim", "/help"}:
                        await tg.send_message(chat_id, _help_html())
                    elif cmd == "/canli":
                        await _handle_action(chat_id, "open_live_ticker")
                    elif cmd == "/bist":
                        await _handle_action(chat_id, "show_bist")
                    elif cmd == "/sektor":
                        await _handle_action(chat_id, "show_sektor")
                    elif cmd == "/katilim":
                        await _handle_action(chat_id, "show_katilim")
                    elif cmd == "/tum_bist":
                        await _handle_action(chat_id, "show_tum_bist")
                    elif cmd == "/global":
                        await _handle_action(chat_id, "show_global")
                    elif cmd == "/makro":
                        await _handle_action(chat_id, "show_macro")
                    elif cmd == "/enler":
                        await _handle_action(chat_id, "show_movers")
                    elif cmd == "/ozet":
                        await _handle_action(chat_id, "show_summary")
                    elif cmd == "/mod":
                        if arg.lower() in ALERT_MODE_LABELS:
                            await _handle_action(chat_id, f"mode:{arg.lower()}")
                        else:
                            await _handle_action(chat_id, "show_modes")
                    elif cmd == "/durum":
                        await _handle_action(chat_id, "show_status")
                    elif cmd == "/duraklat":
                        storage.set_paused(True)
                        await tg.send_message(chat_id, "⏸ Otomatik alarmlar duraklatıldı. Tekrar açmak için: /devam")
                    elif cmd == "/devam":
                        storage.set_paused(False)
                        await tg.send_message(chat_id, "▶️ Otomatik alarmlar yeniden başlatıldı.")
                    elif cmd == "/endeks":
                        if not arg:
                            await tg.send_message(
                                chat_id,
                                "Kullanım: <code>/endeks XU100</code>, <code>/endeks XBANK</code> veya <code>/endeks SPX</code>",
                            )
                        else:
                            code = _resolve_index_code(arg, indices_by_code)
                            if not code:
                                await tg.send_message(
                                    chat_id,
                                    f"<code>{html.escape(arg)}</code> bulunamadı. Tüm kodlar için /tum_bist veya /global yazın.",
                                )
                            else:
                                quotes = await _get_quotes()
                                q = quotes.get(code)
                                if not q:
                                    quotes = await _get_quotes(force_refresh=True)
                                    q = quotes.get(code)
                                if q:
                                    await tg.send_message(chat_id, format_index_detail_html(q))
                                else:
                                    await tg.send_message(chat_id, f"{code} için anlık veri çekilemedi.")
                    elif cmd in {"/alarm", "/alarmlar"}:
                        act, payload = parse_alarm_command(arg, indices_by_code)
                        if act == "list":
                            quotes = await _get_quotes()
                            await tg.send_message(
                                chat_id,
                                format_custom_alerts_html(storage.list_custom_alerts(), quotes),
                            )
                        elif act == "delete":
                            ok = storage.delete_custom_alert(payload["id"])
                            msg_txt = (
                                f"🗑 Alarm #{payload['id']} silindi."
                                if ok
                                else f"#{payload['id']} numaralı alarm bulunamadı."
                            )
                            await tg.send_message(chat_id, msg_txt)
                        elif act == "add":
                            rule = storage.add_custom_alert(**payload)
                            t_str = (
                                f"%{rule.threshold:+.2f}"
                                if rule.metric == "pct"
                                else f"{rule.threshold:,.2f}"
                            )
                            await tg.send_message(
                                chat_id,
                                f"✅ Özel alarm kuruldu (<b>#{rule.id}</b>):\n"
                                f"<code>{rule.code}</code> {rule.operator} <b>{t_str}</b>",
                            )
                        else:
                            await tg.send_message(chat_id, payload["message"])
                    elif not text.startswith("/"):
                        # 1) Doğrudan endeks kodu/takma adı mı yazıldı? (ör. "XBANK", "SPX", "BIST 100")
                        direct_code = _resolve_index_code(text, indices_by_code) if len(text) <= 22 else None
                        if direct_code:
                            quotes = await _get_quotes()
                            q = quotes.get(direct_code)
                            if q:
                                await tg.send_message(chat_id, format_index_detail_html(q))
                                continue

                        # 2) Doğal dil piyasa sorusu -> Gemini QA
                        if analyzer is None:
                            await tg.send_message(
                                chat_id,
                                "Serbest soru-cevap için .env dosyasına <code>GEMINI_API_KEY</code> ekleyin "
                                "veya /bist, /sektor, /global, /endeks komutlarını kullanın.",
                            )
                        else:
                            await tg.send_chat_action(chat_id, "typing")
                            quotes = await _get_quotes()
                            ans = await analyzer.answer_question(text, quotes)
                            if ans:
                                await tg.send_message(chat_id, format_qa_html(text, ans))
                            else:
                                await tg.send_message(
                                    chat_id,
                                    "Şu an yapay zeka yanıtı üretilemedi. Sayısal tablolar için /bist veya /global kullanabilirsiniz.",
                                )
                except Exception as exc:
                    logger.exception("Telegram mesajı işlenirken hata (%s): %s", text, exc)
                    await tg.send_message(chat_id, "İşlem sırasında geçici bir hata oluştu, lütfen tekrar deneyin.")
