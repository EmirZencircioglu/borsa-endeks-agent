# Borsa İstanbul & Dünya Endeksleri Canlı Takip ve Alarm Ajanı

Borsa İstanbul'da işlem gören **62 BIST endeksini** (BIST 100, BIST 30, BIST 50, Bankacılık `XBANK`, Likit Banka `XLBNK`, tüm sektörler, Katılım, Temettü, Halka Arz ve şehir endeksleri), **32 önemli dünya endeksini** (ABD, Avrupa, Asya-Pasifik, Gelişen Piyasalar) ve **8 küresel makro/kur göstergesini** (Dolar/TL, Euro/TL, DXY, ABD 10Y, Altın, Gümüş, Brent, EUR/USD) ücretli veri API'si gerektirmeden takip eden, Telegram'da **sabit canlı ekran (Live Ticker)** güncelleyen, sert hareketlerde **anlık alarm** atan ve **Gemini AI** ile yalın Türkçe piyasa yorumu sunan Python ajanı.

---

## Veri Kaynakları (Çok Kaynaklı & Otomatik Yedekli)

Ücretli Borsa İstanbul lisans API'sine ihtiyaç duymadan en hızlı ve en kapsamlı ücretsiz açık kaynak veri akışlarını birleştirir:

1. **İş Yatırım (`OneEndeks` JSON API) — BIST Birincil Kaynağı:**
   - İşlem gören **62 BIST endeksinin tamamını** paralel olarak ~1-2 saniyede çeker.
   - Son fiyat, önceki kapanış, gün içi en yüksek/en düşük, **TL işlem hacmi**, haftalık/aylık/yılbaşı getirileri ve 52 haftalık zirve/dip verilerini döndürür.
2. **TradingView Global Scanner API — Dünya Endeksleri & Teknik Analiz:**
   - Tek bir hızlı POST isteğiyle tüm ABD, Avrupa, Asya, Gelişen Piyasalar ve makro göstergeleri çeker.
   - Russell 2000, VIX, FTSE 100, Euro Stoxx 50, FTSE MIB, Nikkei 225, Hang Seng, KOSPI, DXY, ABD 10Y, Altın, Gümüş ve Döviz kurlarında **canlı (`streaming`)** veri sunar.
   - BIST ana endekslerine de **RSI(14)** ve **TradingView Teknik Özeti** (Güçlü Al / Al / Nötr / Sat / Güçlü Sat) ekler.
3. **Yahoo Finance (`v8 chart` API) — Tamamlayıcı ve Otomatik Failover:**
   - ASX 200, TAIEX, Brent Petrol verilerini sağlar ve diğer kaynaklardan biri geçici olarak yanıt vermezse otomatik yedek olarak devreye girer.

> **Not (BIST Gecikme Bilgisi):** Borsa İstanbul'un yasal veri yayın kuralları gereği ücretsiz web kaynaklarındaki BIST verileri zaman zaman 15 dakika gecikmeli yayınlanabilir; mimari modüler olduğu için ileride ücretli/lisanslı bir BIST sağlayıcı (`src/providers/` altında) kolayca eklenebilir.

---

## Öne Çıkan Özellikler

- **Telegram Sabit Canlı Ekran (Live Ticker):** Tek bir sabitlenmiş mesajı belirli aralıklarla (`LIVE_TICKER_UPDATE_SECONDS=60`) yerinde güncelleyerek sohbeti kirletmeden canlı borsa ekranı sunar; altındaki **🔄 Şimdi Yenile** butonuyla anında güncellenebilir.
- **5 Katmanlı Akıllı Alarm Motoru:**
  1. **Ani Kısa Vadeli Sıçrama / Düşüş:** Son 15 dakikada `±%1,0` üzeri ani hareket.
  2. **Günlük Basamak Kırılımı:** `±%1,5`, `±%3,0`, `±%5,0`, `±%7,5` eşik geçişleri (gün başına 1 kez).
  3. **Gün İçi Yeni Zirve / Dip Kırılımı.**
  4. **52 Haftalık (Yıllık) Zirve / Dip Kırılımı.**
  5. **Özel Hedef Alarmları (`/alarm`):** Örn. `/alarm XU100 > 11000` veya `/alarm XBANK % < -2`.
- **Akıllı Seans Yönetimi:** BIST, Avrupa, ABD ve Asya seans saatlerini otomatik izler; piyasalar açıkken hızlı (45 sn), kapalıyken sakin (300 sn) tarama yapar.
- **Zamanlanmış Seans Özetleri:** Hafta içi `10:05` (BIST Açılış), `13:30` (Gün Ortası), `18:15` (BIST Kapanış) ve `23:15` (ABD & Küresel Kapanış) TSİ saatlerinde otomatik özet bülten.
- **Gemini AI Piyasa Yorumu & Soru-Cevap:** Sert hareket alarmlarında ve seans özetlerinde yalın Türkçe yorum üretir; sohbete doğrudan *"Bugün hangi BIST sektörleri öne çıktı?"* veya *"XBANK"* yazarak yanıt alabilirsiniz.

---

## Kurulum (Yerel - Windows)

### 1. Sanal Ortam ve Bağımlılıklar
```powershell
cd Borsa_Endeks_Takip_Agent
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Yapılandırma (`.env`)
```powershell
Copy-Item .env.example .env
```
`.env` dosyasına şu anahtarları ekleyin:
- `TELEGRAM_BOT_TOKEN`: Telegram `@BotFather` üzerinden `/newbot` ile alınır.
- `TELEGRAM_CHAT_ID`: Bota `/start` yazarak veya `@userinfobot` üzerinden öğrenebilirsiniz.
- `GEMINI_API_KEY`: Google AI Studio'dan (<https://aistudio.google.com/apikey>) alınır *(isteğe bağlı; boş bırakılırsa ajan tüm fiyat/alarm/canlı ekran özellikleriyle çalışmaya devam eder)*.

### 3. Canlı Veri Testi ve Önizleme
Tüm 102 endeksin canlı veri döndürdüğünü doğrulayın:
```powershell
python -m src.main --check-sources
```

Telegram'a mesaj atmadan Canlı Tablo (Live Ticker) önizlemesini görün:
```powershell
python -m src.main --ticker-preview
```

Tek seferlik kuru çalışma (dry-run):
```powershell
python -m src.main --dry-run --once
```

### 4. Ajanı 7/24 Çalıştırma
```powershell
python -m src.main
```

---

## Telegram Komutları

- `/menu` — Tıklanabilir hızlı erişim butonları
- `/canli` — Sabitlenen Canlı Borsa & Dünya Ekranını aç / yenile
- `/bist` — BIST 100, BIST 30, BIST 50 ve ana endeksler
- `/sektor` — Bankacılık (`XBANK`, `XLBNK`) ve 28 sektör endeksi
- `/katilim` — BIST Katılım ve tematik/özel endeksler (`XHARZ`, `XTM25`, `XUSRD` vb.)
- `/tum_bist` — Borsa İstanbul'da işlem gören 62 endeksin tamamı
- `/global` — ABD, Avrupa, Asya-Pasifik ve Gelişen Piyasalar (32 endeks)
- `/makro` — Dolar/TL, Euro/TL, DXY, ABD 10Y, Ons Altın, Gümüş, Brent, EUR/USD
- `/endeks <KOD>` — Tek endeks detay kartı (ör. `/endeks XBANK`, `/endeks SPX` veya doğrudan `XBANK` yazın)
- `/enler` — Günün en çok yükselen ve düşen BIST & Global endeksleri
- `/ozet` — Gemini AI destekli anlık piyasa özeti
- `/alarm` — Özel hedef alarmı ekle/listele/sil (ör. `/alarm XU100 > 11000`, `/alarm XBANK % > 2`, `/alarm sil 1`)
- `/mod` — Anlık alarm hassasiyetini değiştir (`core`, `all`, `critical`, `silent`)
- `/durum` — Seans durumu, kaynak sağlığı ve istatistikler
- `/duraklat` / `/devam` — Otomatik alarmları duraklat / başlat

---

## Buluta Taşıma (Ücretsiz 7/24 — Render.com)

Proje `Dockerfile`, `render.yaml` ve dahili `/health` HTTP sunucusu ile **Render.com Ücretsiz (Free) Web Service** planına doğrudan hazırdır:

1. Projeyi kendi GitHub hesabınıza yeni bir repo olarak yükleyin (`.env` ve `data/` `.gitignore` ile hariçtir).
2. [Render.com](https://render.com) → **New +** → **Blueprint** (veya **Web Service**) seçip GitHub deponuzu bağlayın.
   - **Blueprint** seçerseniz `render.yaml` otomatik okunur (`Docker`, `Free`, `Frankfurt`, `/health`).
   - **Web Service** seçerseniz: Runtime `Docker`, Instance Type `Free`, Health Check Path `/health`.
3. **Environment Variables** bölümüne şu anahtarları ekleyin:
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
   - `GEMINI_API_KEY` *(isteğe bağlı)*
4. **Ücretsiz Planda Uykuyu Engelleme (Önemli):** Render Free Web Service 15 dakika HTTP isteği almazsa uyku moduna geçer. Bunu önlemek için ücretsiz [UptimeRobot](https://uptimerobot.com) veya [cron-job.org](https://cron-job.org) üzerinden Render servis URL'nize (`https://<servis-adiniz>.onrender.com/health`) her **5 dakikada bir** GET/HEAD isteği tanımlayın.

*(İsteğe bağlı olarak proje `railway.toml` ile Railway üzerinde de çalışabilir.)*
