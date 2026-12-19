# 🚀 FutureWallet – MVP Dokümanı (PocketBase + FastAPI + OpenRouter)

> **Sürüm:** 2.0
> **Mimari:** PocketBase (DB/Auth) + FastAPI (Hesaplama) + OpenRouter (LLM)
> **Tarih:** Kasım 2026
> **Uygulama Durumu (2026-11-17):** Sprint 1–4 ve tüm kalan maddeler tamamlandı: API + web arayüzü (PB JWT giriş dahil) gerçek PocketBase v0.40.6 üzerinde 101/101 test ve canlı tarayıcı E2E ile doğrulandı (ayrıntı `TODO.md` v5). Kapanan son tur: dinamik USD/TRY `currency` (value-series + Monte Carlo + web seçici bağlama), EXPIRED job'ının uçtan uca PB testi (iki sessiz hatayı buldu ve düzeltti), shadow-create karar sahipliği ve PB record ID girdi doğrulaması; ek turda PB şema-bütünlüğü denetimi (makro `source`/`is_estimate` kolonları migration ile, ölü şema-dışı yazımlar temizlendi).

---

## 1. Ürün Özeti & Vizyon

**FutureWallet**, yatırımcıların portföylerini sadece anlık fiyatlarla değil; **tarihsel zaman yolculuğu (Time-Travel)**, **enflasyondan arındırılmış satın alma gücü**, **karar psikoanalizi (Decision Journaling)** ve **AI/Monte Carlo stres testleri** ile yönetmelerini sağlayan yeni nesil bir **Finansal Karar Destek ve Öğrenme Platformudur**.

Piyasadaki geleneksel varlık takip uygulamalarından farklı olarak FutureWallet; *"Şu an ne kadarım var?"* sorusunun ötesine geçerek *"Bu kararı neden aldım?"*, *"Satmasaydım ne olurdu?"*, *"Enflasyona karşı gerçek satın alma gücüm ne durumda?"* ve *"Makro şoklarda portföyüm nasıl tepki verir?"* sorularına yanıt verir.

### Piyasadaki Uygulamalardan Farkı

1. **Reel Büyüme (Inflation-Adjusted Worth):** Portföyü nominal değerinin yanı sıra TÜİK TÜFE ve US CPI, Gram Altın ve S&P 500 bazında reel satın alma gücüyle ölçer.
2. **Karar Günlüğü (Decision Journaling & Sentiment):** Alım/satım kararlarındaki psikolojiyi (FOMO, Panik, Stratejik vb.) kaydeder ve 3/6 ay sonra AI destekli kararlılık retrospektifi sunar.
3. **Gölge Portföy (Counterfactual Engine):** "O hisseyi satmayıp tutsaydım ne olurdu?" sorusunu paralel bir gölge portföy ile yanıtlar.
4. **Makro Simülasyon (Stress Testing & Monte Carlo):** Faiz artışı, kur şoku veya küresel durgunluk gibi makro senaryolar altında portföy risk haritasını çıkarır.

---

## 2. Temel Hedefler & Kullanıcı İhtiyaçları

1. **Tarihsel Zaman Yolculuğu (Time-Travel Valuation):** Geçmiş belirli bir tarihteki portföy bileşiminin, hedef tarihteki veya bugünkü fiyatlarla net değerini ve P&L değişimini anlık hesaplamak.
2. **Yatırım Karar Günlüğü & Duygu Analizi (Decision Journal & Post-Mortem):** Alınan stratejik kararları gerekçesi, hedef vadeleri ve duygu durumu (FOMO, Analiz, Panik vb.) ile kaydetmek; AI ile geçmiş kararların retrospektif değerlendirmesini yapmak.
3. **Gölge Portföy & "Ne Olurdu?" Motoru (Counterfactual Engine):** Erken satılan veya alınmaktan vazgeçilen varlıkların "gölge portföyünü" paralel takip ederek kararların fırsat maliyetini ölçmek.
4. **Reel Satın Alma Gücü & Multi-Benchmark:** Portföyü nominal TRY/USD cinsinden değil; Gram/Ons Altın, S&P 500, TÜİK TÜFE ve US CPI verileriyle arındırarak gerçek satın alma gücü artış/azalışını ölçmek.
5. **Dinamik Stres Testi & AI Senaryo Motoru:** Monte Carlo simülasyonları ve LLM desteği ile makroekonomik şok senaryolarında (TCMB faiz değişimi, Fed kararları, emtia şokları) portföyün direnç haritasını çıkarmak.

---

## 3. MVP Özellik Kapsamı & Modül Detayları

### 3.1. Modül 1: Tarihsel Portföy Değerleme & İşlem Defteri (Ledger Engine)

* **Event-Sourcing Muhasebe Yapısı:** Tüm işlemler (Alım, Satım, Temettü, Nakit Akışı) zaman damgalı `Event` olarak PocketBase `transactions` koleksiyonunda tutulur.
* **Nakit Modeli (v8 P4 — Model A):** BUY, `CASH` kovasından maliyet + komisyon düşer; SELL, hasılata eksi komisyon kadar `CASH` ekler. Gerçekleşmiş K/Z ayrıca tutulmaz; snapshot'taki `CASH` pozisyonu gerçekleşen tüm nakit akışını taşır. Portföy değeri = sembol pozisyonları + nakit. (Göç gerekmez; hesaplamadan türetilir.)
* **Time-Travel Motoru:** Seçilen $T_{\text{başlangıç}}$ tarihindeki portföy snapshot'ı otomatik hesaplanır ve $T_{\text{hedef}}$ tarihindeki fiyatlarla değerlenir.
* **Fiyat Servisi:** `price_service.py` — yfinance, ccxt ve PocketBase `price_history` cache'ini birleştirir.

### 3.2. Modül 2: Karar Günlüğü & AI Retrospektifi (Decision Journaling)

* **Karar Kaydı:**
  * Karar Tarihi & Varlık / İşlem Tipi.
  * **Karar Gerekçesi** (Metin alanı, max 5000 karakter).
  * **Duygu Durumu Tag'leri:** `FOMO`, `STRATEGIC`, `PANIC`, `DIVIDEND`, `OPPORTUNITY`.
  * Hedef Fiyat & Beklenen Vade.
* **AI Post-Mortem (Karar Değerlendirme):** Vade sonunda OpenRouter LLM, kararın arkasındaki gerekçe ile piyasa gerçekleşmesini karşılaştırıp kullanıcıya Türkçe öğrenme notu sunar (*"FOMO kaynaklı alımlarınız ortalama %-12 kaybettirdi"*).
* **DELETE /api/decisions/{id}:** Kararı fiziksel olarak siler (bağlı gölge pozisyonlar da silinir).
* **GET /api/decisions/stats:** Sentiment ve action bazında karar istatistikleri (ortalama getiri, hedef tutma oranı).
* **Otomatik EXPIRED akışı:** Zamanlayıcı (APScheduler) ile vadesi geçmiş OPEN kararlar otomatik olarak EXPIRED yapılır ve outcome alanları doldurulur.

### 3.3. Modül 3: Gölge Portföy Motoru (Counterfactual / What-If Engine)

* **Karşılaştırmalı Takip:** Kullanıcının sattığı veya almayı düşünüp vazgeçtiği pozisyonlar "Gölge Portföy" olarak kaydedilir.
* **Otomatik Gölge Oluşturma:** Karar oluşturulduğunda (özellikle SELL işlemiyle ilişkili bir karar varsa) otomatik olarak `HELD_INSTEAD` gölge pozisyonu oluşturulur; kullanıcı manuel olarak `BOUGHT_INSTEAD` gölge pozisyonu da ekleyebilir.
* **API:** POST/GET/DELETE `/api/counterfactual/shadow-positions` uç noktaları; `GET /api/counterfactual?decision_id=` ile kıyaslama.
* **Fırsat Maliyeti Hesabı:** Gerçek Portföy Getirisi vs. Gölge Portföy Getirisi kıyası ile karar doğruluğu test edilir.

### 3.4. Modül 4: Reel Satın Alma Gücü & Multi-Benchmark

* **Nominal vs. Reel Getiri:** TÜİK TÜFE ve US CPI verileriyle enflasyondan arındırılmış net getiri (Real Return).
* **Varlık Sepet Katsayısı:** Portföyün Gram Altın, S&P 500 ve konut fiyat endeksi (EVDS) cinsinden değişimi; kira endeksi Faz 2.

### 3.5. Modül 5: Monte Carlo & AI Senaryo Motoru

* **Monte Carlo Simülasyonu:** Geçmiş volatilite ve korelasyon verilerine dayanarak 10.000 olasılıksal 3, 6 ve 12 aylık portföy değerleme dağılımları (GBM temsili ile drift düzeltmeli varyans düzeltmesi).
* **API:** GET `/api/simulation/monte-carlo` → histogram (40 kutu), p5/p50/p95 değerleri, `currency` alanı.
* **POST /api/simulation/stress-test:** Makro şok senaryoları altında portföy risk dağılımları (p5/p50/p95).
* **POST /api/simulation/narrative:** Simülasyon sonucu → Türkçe AI risk anlatısı.
* **Makro Stres Testleri:** Faiz artışı, faiz indirimi, döviz şoku ve küresel durgunluk senaryoları.
* **AI Risk Anlatısı:** Karmaşık sayısal simülasyon çıktılarını sade Türkçe metin ve risk tavsiyelerine dönüştüren LLM entegrasyonu.

---

## 4. Mimari Yapı & Veri Katmanı

```text
FutureWallet/
├── api/
│   └── app.py                  # FastAPI REST Uç Noktaları
├── services/
│   ├── pb.py                   # PocketBase SDK sarmalayıcıları (admin/user client, CRUD, client.filter)
│   ├── ledger_service.py       # Event-Sourcing İşlem ve Snapshot Motoru
│   ├── benchmark_service.py    # Altın, SP500, TÜFE (EVDS/FRED) Entegrasyonu
│   ├── decision_service.py     # Karar Günlüğü & Post-Mortem Analizörü
│   ├── counterfactual_service.py # Gölge Portföy / What-If Motoru
│   ├── simulation_service.py   # Monte Carlo & Stres Testi Engine
│   ├── ai_service.py           # OpenRouter LLM Karar Yorumlama & Senaryo Anlatısı
│   ├── price_service.py        # yfinance, ccxt, PB price_history cache birleştirici
│   ├── multi_asset_manager.py  # Sembol başına fiyat/veri yönetimi (varlık sınıfı bazlı)
│   ├── asset_types.py          # guess_asset_type tek doğruluk kaynağı
│   └── enums.py                # TransactionType / Sentiment tek enum kaynağı
├── pb_migrations/              # PB şema + erişim kuralları migration'ları (6 koleksiyon)
├── web_app/                    # Web Arayüzü & Dashboard Components (HTML5 + Jinja2 + Chart.js + JavaScript)
└── docker-compose.yml          # PocketBase + FastAPI container tanımları
```
### Sistem Mimarisi

```text
--------------------------------------------------------+
|                     Frontend (Web UI)                  |
|         HTML5 + Jinja2 + Chart.js + JavaScript         |
---------------------------+----------------------------+
                            |
                            v
-----------------------+        +-----------------------+
|  PocketBase Server    |        |  FastAPI Backend      |
|  - REST API & WebSockets       |  - Ledger & Snapshot  |
|  - Auth & RLS         |<------>|  - Real Valuation     |
|  - PocketBase Storage |        |  - Monte Carlo & VaR  |
-----------------------+        |  - OpenRouter AI      |
                                 +-----------+-----------+
                                             |
                                             v
                                 +-----------------------+
                                 |  OpenRouter Provider  |
                                 |  (Claude/Gemini/DS)   |
                                 +-----------------------+
```

### Kod Yapısı (v8 P7)

```text
api/
  app.py            → uygulama fabrikası, güvenlik header'ları (CSP connect-src 'self'), /health
  dependencies.py   → auth (cookie+Bearer), CSRF, rate-limit bağımlılıkları, get_client_ip (TEK)
  schemas.py        → Pydantic şemalar + SYMBOL_PATTERN/PB_ID_PATTERN/Currency/Step (TEK doğruluk kaynağı)
  exceptions.py     → merkezi hata handler'ları (errors.py sınıflarına bağlı)
  routers/          → auth, transactions, decisions, portfolio, simulation(+counterfactual), web
services/           → ledger, decision, ai, price, benchmark, simulation, counterfactual,
                      pb, rate_limit, scheduler, enums, errors, multi_asset_manager
config.py           → TÜM env tanımları (.env.example/docker-compose/README ile birebir senkron)
web_app/            → Jinja2 templates + static (UI yalnız same-origin /api/* çağırır)
```

### API Yüzeyi

| Önek | Uçlar |
|---|---|
| `/api/auth` | `POST login`, `POST logout`, `GET me` |
| `/api/transactions` | `GET list(tipli filtre)`, `POST create`, `GET {id}`, `DELETE {id}` (void) |
| `/api/decisions` | `GET list`, `POST`, `GET/PUT/DELETE {id}`, `POST {id}/close`, `GET {id}/target-check`, `POST {id}/evaluate`, `POST {id}/retrospective`, `GET stats` |
| `/api/portfolio` | `GET snapshot`, `GET value-series`, `POST time-travel`, `POST real-valuation`, `POST benchmark`, `GET market-prices` |
| `/api/simulation` | `GET monte-carlo`, `POST stress-test`, `POST narrative` |
| `/api/counterfactual` | `POST shadow-positions`, `GET shadow-positions`, `DELETE shadow-positions/{id}`, `GET compare` |
| `/web` | `GET /`, `/login`, `/decisions/new` |
| kök | `GET /health` (PB yoklaması; `pb: ok|down`, down→503) |

Tarayıcı→sunucu trafiği YALNIZ kendi origin'inedir; PocketBase ve OpenRouter çağrıları sunucu tarafındadır (v8 P7).


## 5.5. VaR/CVaR Tanımı ve Ufku

* **VaR (Value at Risk):** `losses = initial - final_values` (pozitif = kayıp). `var_95` = losses'in %95 percentile'ı (en kötü %5 senaryolar), `var_99` = %99 percentile. Negatif VaR → o güven düzeyinde kayıp yok (kazanç).
* **CVaR (Conditional VaR):** VaR'ı aşan kayıpların ortalaması. `cvar_95` = VaR 95%'ten büyük kayıpların ort.; `cvar_99` = VaR 99%'dan büyük kayıpların ort.
* **Ufuk (Horizon):** Simülasyon gün sayısı (`days`, vars. 252 = 1 yıl). Monte Carlo `risk` nesnesinde `definition`: "loss-based, positive = loss, horizon = days".
* **Monte Carlo çıktı alanları:** `var_95`, `var_99`, `cvar_95`, `cvar_99`, `var_95_pct`, `var_99_pct`, `definition`.


## 5.6. Zamanlayıcı Job'ları (APScheduler)

| Job ID | Sıklık | Açıklama | Koşul |
|--------|--------|----------|-------|
| `expire_decisions` | 24 saat | Vadesi geçmiş OPEN kararları EXPIRED yap, outcome alanlarını doldur | `ENABLE_SCHEDULER=true` |
| `refresh_macro` | 24 saat | EVDS/FRED/yfinance makro verilerini çekip `macro_data` koleksiyonuna yaz | `ENABLE_SCHEDULER=true` |
| `auto_retrospective` | 24 saat | EXPIRED ve `ai_retrospective` boş kararlar için AI retrospektifi üret | `AUTO_RETROSPECTIVE=true` & `ENABLE_SCHEDULER=true` |

> **Not:** Çok worker (`WEB_CONCURRENCY>1`) ortamında yalnızca `SCHEDULER_LEADER=true` süreçte çalışır; `AUTO_RETROSPECTIVE` varsayılan `false` (opsiyonel).


## 5. PocketBase Veri Modeli (Collections)

### 5.1. `transactions` (İşlem Defteri)

| Alan | Tip | Açıklama |
|------|-----|----------|
| `id` | Text (PB default) | PK |
| `user` | Relation (users) | Sahip kullanıcı |
| `asset_symbol` | Text | Örn: `THYAO.IS`, `BTC/USDT`, `GC=F` |
| `type` | Select | `BUY`, `SELL`, `DIVIDEND`, `CASH_IN`, `CASH_OUT` |
| `quantity` | Number | İşlem miktarı |
| `price` | Number | Birim fiyat |
| `fee` | Number | İşlem ücreti |
| `timestamp` | DateTime | İşlem zaman damgası |
| `voided` | Bool | İptal/soft-delete kaydı |

### 5.2. `decisions` (Karar Günlüğü)

| Alan | Tip | Açıklama |
|------|-----|----------|
| `id` | Text | PK |
| `user` | Relation (users) | Sahip kullanıcı |
| `asset_symbol` | Text | Karar verilen varlık |
| `action` | Select | `BUY`, `SELL`, `HOLD` |
| `sentiment` | Select | `FOMO`, `PANIC`, `STRATEGIC`, `DIVIDEND`, `OPPORTUNITY` |
| `rationale` | Text | Karar gerekçesi (max 5000 karakter) |
| `target_price` | Number | Hedef fiyat (opsiyonel) |
| `target_date` | DateTime | Hedef vade (opsiyonel) |
| `status` | Select | `OPEN`, `EXPIRED`, `REVIEWED`, `CLOSED` |
| `ai_retrospective` | Text | AI Post-Mortem notu |
| `outcome_return_pct` | Number | Gerçekleşen getiri % |
| `decision_date` | DateTime | Karar tarihi (geçmiş olabilir) |
| `outcome_price` | Number | Vade tarihi fiyatı (opsiyonel) |
| `target_hit` | Bool | Hedef gerçekleşti mi (opsiyonel) |

### 5.3. `shadow_portfolios` (Gölge Portföy)

| Alan | Tip | Açıklama |
|------|-----|----------|
| `id` | Text | PK |
| `decision` | Relation (decisions) | Kaynağını aldığı karar |
| `asset_symbol` | Text | Gölge pozisyon varlığı |
| `shadow_type` | Select | `HELD_INSTEAD`, `BOUGHT_INSTEAD` |
| `entry_price` | Number | Giriş fiyatı |
| `quantity` | Number | Miktar |
| `entry_date` | DateTime | Başlangıç tarihi |
| `exit_date` | DateTime | Çıkış tarihi (opsiyonel) |
| `asset_type` | Text | Varlık türü (opsiyonel) |

### 5.4. `macro_data` & `price_history`

\* **macro_data:** Tarihsel TÜFE/CPI serileri (`date`, `gold_try_gram`, `gold_usd`, `sp500`, `tr_cpi`, `us_cpi`, `housing_index`, `source`, `is_estimate`).
* **price_history:** Varlık sembollerinin günlük/tarihsel fiyat önbellekleri (cache).

---

## 6. AI Servis Entegrasyonu (OpenRouter)

* **Provider:** OpenRouter (`https://openrouter.ai/api/v1`)
* **Modeller:** `OPENROUTER_MODELS` ortam değişkeni ile yapılandırılır (virgülle ayrılmış). Örnek: `anthropic/claude-3.5-sonnet,google/gemini-2.0-flash-001,deepseek/deepseek-r1` — **sabit varsayılan yok, env ile ayarlanır**.
* **Fallback Zinciri:** `OPENROUTER_MODELS` listesindeki sıra kullanılır; birincil model yanıt vermediğinde otomatik ikincil modele geçiş.
* **Güvenlik Güvencesi:** Kullanıcı notları `<user_input>` etiketleri içinde verilerek prompt injection engellenir.
* **Hız Sınırı:** Kullanıcı başına dakika/gün limitleri (env: `AI_MINUTE_LIMIT_PER_USER`, `AI_DAILY_LIMIT_PER_USER`); 429 + `Retry-After`.
* **Hata Semantiği:** Sağlayıcı hatası → 502 "AI sağlayıcısı geçici olarak yanıt vermedi"; yapılandırma eksik → 503 "AI servisi kullanılabilir değil"; sağlayıcı yanıtı/anahtar **istemciye sızdırılmaz** (loglarda maske + 300 char kırpma).

---

## 7. MVP Geliştirme Yol Haritası

| Aşama / Sprint | Görev Tanımı | Tahmini Süre |
| :--- | :--- | :--- |
| **Sprint 1** ✅ | **Güvenlik, Altyapı & PocketBase Geçişi:** Auth/JWT katmanı, CSP/ALLOWED_ORIGINS, PB koleksiyon şemaları, SQLAlchemy → PB senkron Client migrasyonu, docker-compose tanımları, asset_symbol regex doğrulaması (Pydantic field_validator). *(web UI innerHTML→textContent temizliği Sprint 4/P14'te tamamlandı.)* | 1 Hafta |
| **Sprint 2** ✅ | **Reel Değerleme, Benchmark & Gölge Portföy:** Fiyat servisi (yfinance + ccxt + PB cache), time-travel endpoint, EVDS/TÜFE entegrasyonu, Gram Altın formülü, benchmark endpoint, gölge portföy otomatik oluşturma (karar anında HELD_INSTEAD/BOUGHT_INSTEAD), POST/GET/DELETE shadow-positions endpoint'leri, fırsat maliyeti hesabı. | 1 Hafta |
| **Sprint 3** ✅ | **OpenRouter AI & Makro Simülasyon:** OpenRouter client (fallback zinciri: `OPENROUTER_MODELS` env değişkeni ile yapılandırılır, örn. claude-3.5-sonnet → gemini-2.0-flash → deepseek-r1), model fallback, karar retrospektifi endpoint, Monte Carlo (drift düzeltmeli GBM), histogram (40 kutu), POST /api/simulation/stress-test, POST /api/simulation/narrative, AI risk anlatısı endpoint. | 1 Hafta |
| **Sprint 4** ✅ | **Web Arayüzü & Yayına Hazırlık:** requirements kilidi + pip-audit + Docker; PB login akışı, histogram çizgileri ve CSP temizliği (P14) canlı tarayıcı E2E ile doğrulandı; USD/TRY para birimi seçicisi Monte Carlo API `currency` alanına dinamik bağlı (P9). | 1 Hafta |
---

## 8. Bilinen Sınırlar / Faz 2

Aşağıdaki konular MVP kapsamı **dışındadır** ve **Faz 2'ye** planlanmıştır:

| Konu | Durum | Not |
|---|---|---|
| **ENAG TÜFE** | Faz 2 / Kapsam Dışı | TÜİK'in resmi TÜFE verisi kapsar; ENAG'ın resmi bir API'si olmadığı için kullanıcı yüklemeli opsiyonel seri olarak düşünülebilir. |
| **Ev/Kira Katsayısı** | Faz 2 | EVDS konut fiyat endeksi (`housing_index`) eklendi; kira endeksi ayrı bir seri olarak Faz 2'de ele alınacak (EVDS konut fiyat endeksi serisiyle). |
| **VaR/CVaR** | Monte Carlo'da eklendi (v5 P1) | Risk metrikleri (`var_95`, `var_99`, `cvar_95`, `cvar_99`) Monte Carlo çıktısına eklendi; UI kartlarında gösteriliyor. |
| **Çok Worker Dağıtım** | Faz 2 | `WEB_CONCURRENCY>1` zamanlayıcı ve hız sınırı (AI, value-series) tek leader şartı gerektirir; Paylaşımlı Redis/DB ile merkezi rate limit gerekir. |
| **Otomatik Retrospektif** | Yapılandırma hazır (v5 P6) | `AUTO_RETROSPECTIVE=true` iken scheduler job çalışır; varsayılan `false` (opsiyonel). |

---

## 9. Lisans

MIT License — Detaylar için `LICENSE.md` dosyasına bakınız.
