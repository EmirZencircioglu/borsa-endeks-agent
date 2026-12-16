from __future__ import annotations

import asyncio
import logging
from typing import TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel

from src.models import AlertEvent, MarketCommentary, MarketQAOutput, MarketQuote

logger = logging.getLogger(__name__)
TModel = TypeVar("TModel", bound=BaseModel)

ALERT_SYSTEM_PROMPT = """Sen Borsa İstanbul (BIST) ve küresel hisse senedi endekslerini takip eden kıdemli bir piyasa analistisin.
Görevin, gerçekleşen bir endeks hareketini YALIN, KISA ve ANLAŞILIR Türkçe ile 2-3 cümlede yorumlamaktır.

Kurallar:
- Yalnızca sana verilen sayısal piyasa verilerini kullan; veri dışından haber, sebep veya rakam ASLA uydurma.
- Hareketin piyasa geneliyle (ör. BIST 100 / XBANK / ABD / Avrupa / VIX / DXY) uyumunu veya ayrışmasını net biçimde vurgula.
- Karmaşık jargon kullanma; yatırım tavsiyesi ("al", "sat", "tut") verme.
- En fazla 280 karakterlik tek, akıcı bir paragraf yaz."""

SUMMARY_SYSTEM_PROMPT = """Sen Türkiye (Borsa İstanbul) ve küresel piyasaları özetleyen deneyimli bir piyasa editörüsün.
Görevin, verilen anlık endeks ve makro tablosundan 30 saniyede okunacak yalın bir piyasa özeti üretmektir.

Kurallar:
- Sadece verilen rakamlara dayan; tablo dışından hiçbir veri, haber veya iddia uydurma.
- `headline`: Kısa, net başlık (en fazla 85 karakter).
- `bullets`: 3-4 kısa madde (BIST ana tablo & öne çıkan sektörler, ABD/Avrupa/Asya görünümü, VIX/kur/emtia havası).
- `takeaway`: Genel risk iştahını özetleyen tek, anlaşılır cümle.
- Yatırım tavsiyesi ("al", "sat", "tut") verme."""

QA_SYSTEM_PROMPT = """Sen Borsa İstanbul'un tüm endekslerini ve dünya borsalarını anlık takip eden bir piyasa asistanısın.
Görevin, kullanıcının sorusunu SADECE sana verilen güncel endeks verilerine dayanarak yalın Türkçeyle yanıtlamaktır.

Kurallar:
- Yalnızca verilen verilerdeki fiyatları, yüzdeleri, hacimleri ve RSI/teknik değerleri kullan. Olmayan hiçbir bilgi veya haber uydurma.
- Sorulan endeks veride yoksa bunu açıkça belirt.
- Yatırım tavsiyesi ("al", "sat", "tut") verme."""


def _format_macro_line(q: MarketQuote) -> str:
    p = f"{q.price:.4f}" if q.price < 10 else f"{q.price:.2f}"
    chg = f"{q.change_pct:+.2f}%" if q.change_pct is not None else "-"
    return f"{q.code} ({q.name}): {p} ({chg})"


def build_snapshot_context(quotes: dict[str, MarketQuote], *, include_all_bist: bool = False) -> str:
    """Gemini için hatasız formatlanmış tam piyasa özeti."""
    bist = [q for q in quotes.values() if q.market == "BIST" and q.change_pct is not None]
    glob = [q for q in quotes.values() if q.market == "GLOBAL" and q.change_pct is not None]
    macro = [q for q in quotes.values() if q.market == "MACRO" and q.change_pct is not None]

    lines: list[str] = ["=== BIST ENDEKSLERİ ==="]
    if include_all_bist:
        for q in sorted(bist, key=lambda x: x.code):
            vol = f" | Hacim:{q.volume_tl / 1e9:.1f}MlrTL" if q.volume_tl else ""
            lines.append(f"{q.code} ({q.name}): {q.price:.2f} ({q.change_pct:+.2f}%){vol}")
    else:
        for code in ["XU100", "XU030", "XU050", "XBANK", "XUSIN", "XUMAL", "XUHIZ", "XUTEK", "XHOLD", "XULAS", "XELKT", "XHARZ"]:
            q = quotes.get(code)
            if q:
                vol = f" | Hacim:{q.volume_tl / 1e9:.1f}MlrTL" if q.volume_tl else ""
                rsi = f" | RSI:{q.rsi:.0f}" if q.rsi is not None else ""
                chg = f"{q.change_pct:+.2f}%" if q.change_pct is not None else "-"
                lines.append(f"{q.code} ({q.name}): {q.price:.2f} ({chg}){vol}{rsi}")
        if bist:
            sorted_bist = sorted(bist, key=lambda x: x.change_pct or 0.0, reverse=True)
            lines.append(
                "BIST En Çok Yükselen 5: "
                + ", ".join(f"{q.code}({q.name}) {q.change_pct:+.2f}%" for q in sorted_bist[:5])
            )
            lines.append(
                "BIST En Çok Düşen 5: "
                + ", ".join(f"{q.code}({q.name}) {q.change_pct:+.2f}%" for q in sorted_bist[-5:])
            )

    lines.append("\n=== DÜNYA ENDEKSLERİ ===")
    for q in glob:
        rsi = f" | RSI:{q.rsi:.0f}" if q.rsi is not None else ""
        lines.append(f"{q.code} ({q.name}): {q.price:.2f} ({q.change_pct:+.2f}%){rsi}")

    lines.append("\n=== MAKRO & KUR ===")
    for q in macro:
        lines.append(_format_macro_line(q))

    return "\n".join(lines)


class MarketAnalyzer:
    """Gemini API ile sert hareket yorumu, seans özeti ve serbest piyasa soru-cevabı üretir."""

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.5-flash-lite",
        fallback_models: tuple[str, ...] = (),
    ) -> None:
        self.client = genai.Client(api_key=api_key)
        ordered: list[str] = []
        for m in (model, *fallback_models):
            name = m.strip()
            if name and name not in ordered:
                ordered.append(name)
        self.models = ordered or ["gemini-3.5-flash-lite"]
        self._active_model = self.models[0]

    @property
    def active_model(self) -> str:
        return self._active_model

    async def _generate_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.25,
    ) -> str | None:
        last_err: Exception | None = None
        for model_name in self.models:
            try:
                resp = await asyncio.to_thread(
                    self.client.models.generate_content,
                    model=model_name,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        temperature=temperature,
                    ),
                )
                text = (resp.text or "").strip()
                if text:
                    self._active_model = model_name
                    return text
            except Exception as exc:
                last_err = exc
                logger.warning("Gemini (%s) metin üretimi başarısız: %s", model_name, exc)
        if last_err:
            logger.error("Tüm Gemini modelleri başarısız oldu: %s", last_err)
        return None

    async def _generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: type[TModel],
        temperature: float = 0.2,
    ) -> TModel | None:
        last_err: Exception | None = None
        for model_name in self.models:
            try:
                resp = await asyncio.to_thread(
                    self.client.models.generate_content,
                    model=model_name,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        response_mime_type="application/json",
                        response_schema=schema,
                        temperature=temperature,
                    ),
                )
                if getattr(resp, "parsed", None) is not None:
                    self._active_model = model_name
                    return resp.parsed
                raw = (resp.text or "").strip()
                if raw:
                    self._active_model = model_name
                    return schema.model_validate_json(raw)
            except Exception as exc:
                last_err = exc
                logger.warning("Gemini (%s) yapısal yanıt başarısız: %s", model_name, exc)
        if last_err:
            logger.error("Tüm Gemini modelleri yapısal yanıtta başarısız: %s", last_err)
        return None

    async def comment_on_alert(
        self,
        event: AlertEvent,
        all_quotes: dict[str, MarketQuote],
    ) -> str | None:
        """Sert hareket alarmı için kısa bağlamsal piyasa yorumu üretir."""
        q = event.quote
        peers = ["XU100", "XU030", "XBANK", "XUSIN", "SPX", "NDX", "DAX", "VIX", "USDTRY", "DXY"]
        peer_lines = []
        for c in peers:
            pq = all_quotes.get(c)
            if pq and pq.change_pct is not None:
                peer_lines.append(f"{pq.code}: {pq.price:.2f} ({pq.change_pct:+.2f}%)")

        prompt = (
            f"Alarm: {event.headline}\n"
            f"Detay: {event.detail}\n"
            f"Endeks: {q.name} ({q.code}) | Fiyat: {q.price:.2f} | "
            f"Günlük: {q.change_pct:+.2f}% " if q.change_pct is not None else f"Endeks: {q.name} ({q.code}) | Fiyat: {q.price:.2f} "
        )
        if q.high and q.low:
            prompt += f"| Gün Aralığı: {q.low:.2f}-{q.high:.2f} "
        if q.volume_tl:
            prompt += f"| Hacim: {q.volume_tl / 1e9:.1f} Milyar TL "
        if q.rsi is not None:
            prompt += f"| RSI: {q.rsi:.1f} "
        prompt += "\n\nDiğer Referans Piyasalar:\n" + ", ".join(peer_lines)
        return await self._generate_text(system_prompt=ALERT_SYSTEM_PROMPT, user_prompt=prompt)

    async def summarize_market(
        self,
        quotes: dict[str, MarketQuote],
        *,
        slot_label: str = "Anlık Piyasa Özeti",
    ) -> MarketCommentary | None:
        """Seans özeti veya /ozet komutu için yapısal Gemini piyasa özeti üretir."""
        context = build_snapshot_context(quotes, include_all_bist=False)
        prompt = f"Bülten Türü: {slot_label}\n\nGüncel Veriler:\n{context}"
        return await self._generate_structured(
            system_prompt=SUMMARY_SYSTEM_PROMPT,
            user_prompt=prompt,
            schema=MarketCommentary,
        )

    async def answer_question(
        self,
        question: str,
        quotes: dict[str, MarketQuote],
    ) -> MarketQAOutput | None:
        """Telegram'dan sorulan serbest piyasa sorularını canlı verilerle yanıtlar."""
        context = build_snapshot_context(quotes, include_all_bist=True)
        prompt = f"Kullanıcı Sorusu: {question}\n\nAnlık Piyasa Verileri:\n{context}"
        return await self._generate_structured(
            system_prompt=QA_SYSTEM_PROMPT,
            user_prompt=prompt,
            schema=MarketQAOutput,
        )
