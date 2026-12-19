# 🚀 FutureWallet
![Tests](https://img.shields.io/badge/Tests-159%20passed%20%2B%2010%20hardening-brightgreen)
![Python](https://img.shields.io/badge/Python-3.11+-blue)
![License](https://img.shields.io/badge/License-MIT-green)

> **Bireysel Yatırımcılar İçin Akıllı Portföy, Karar Günlüğü ve Makro Simülasyon Sistemi**
FutureWallet, geleneksel portföy takip uygulamalarının ötesine geçerek yatırımcıların **karar alma süreçlerini**, **reel satın alma güçlerini** ve **geleceğe yönelik makro senaryolarını** takip etmelerini sağlayan açık kaynaklı bir karar destek platformudur.

---

## 🌟 Neden FutureWallet? (Piyasa Farkı)

Piyasadaki uygulamalar yalnızca *"Şu an ne kadar paranız var?"* sorusuna yanıt verir. FutureWallet ise şu 4 kritik soruya yanıt vermek için tasarlanmıştır:

1. **Reel Büyüme:** Portföyüm enflasyona (TÜİK/US CPI), Altına veya S&P 500'e karşı gerçekten değer kazandı mı?
2. **Karar Günlüğü:** Bu alım/satım kararını verirken ne düşünüyordum? Psikolojik faktörler (FOMO, Panik vb.) performansımı nasıl etkiledi?
3. **Alternatif Senaryolar (What-If):** O hisseyi satmayıp tutsaydım veya Altın yerine S&P 500 alsaydım şu an ne durumdaydım?
4. **Gelecek Simülasyonu:** Enflasyon, faiz veya kur şoklarında portföyümün risk ve getiri dağılımı (Monte Carlo + AI) ne olur?

---

## ✨ Temel Özellikler

- 📜 **Event Sourcing & İşlem Defteri (Ledger):** Tüm alım, satım, temettü ve nakit hareketlerinin zaman damgalı kaydı. İstenen geçmiş tarihe dönük anlık portföy snapshot'ı alma.
- 📓 **Karar Günlüğü (Decision Journal):** İşlem anında strateji notu ve duygu durumu kaydı (FOMO, STRATEGIC, PANIC, DIVIDEND, OPPORTUNITY). Vade sonunda AI destekli karar retrospektifi (Post-Mortem).
- 📉 **Reel Değerleme & Benchmark Engine:** TÜİK TÜFE, US CPI, Gram Altın, S&P 500 ve **Konut Fiyat Endeksi (EVDS)** ile enflasyondan arındırılmış reel getiri ve alpha analizi.
- 🔀 **Gölge Portföy (Counterfactual Engine):** Alınmayan (BOUGHT_INSTEAD) veya erken satılan (HELD_INSTEAD) kararların alternatif senaryolarla fırsat maliyeti takibi.
- 🎲 **Monte Carlo & Makro Stres Testi Motoru:** Varlık korelasyonlu geometrik Brownian hareketi (GBM), makro şok senaryoları (faiz, kur şoku, piyasa çöküşü) ve LLM destekli durum analizi. `currency` çıktısı varlık tabanına göre dinamik (BIST/TL → TRY, kripto/ABD/emtia → USD; karışık sepette çoğunluk). **VaR/CVaR (95/99) risk metrikleri** Monte Carlo çıktısında dahil.

---

## 🛠 Mimari ve Teknoloji Yığını

Projenin hedef mimarisi üç ana katmandan oluşur:

- **Veritabanı & Kimlik Doğrulama:** [PocketBase v0.40.6](https://pocketbase.io/) (SQLite tabanlı, yerleşik auth, rule-based erişim denetimi ve migration desteği)
- **Hesaplama Motoru & REST API:** Python 3.11+, FastAPI, Pydantic v2, Uvicorn
- **Finansal Analiz & Simülasyon:** NumPy, Pandas
- **Zamanlama:** APScheduler (lifespan içinde; `ENABLE_SCHEDULER=false` ile kapatılabilir) — job'lar:
  - vadesi geçmiş OPEN kararları EXPIRED yapma + outcome doldurma (`auto_close_expired_decisions`)
  - 24s makro veri yenileme (`refresh_macro`)
  - **otomatik retrospektif** (`auto_retrospective`, `AUTO_RETROSPECTIVE=true` iken)
- **AI & Doğal Dil Yorumlama:** OpenRouter API (Fallback zinciri: Claude, Gemini, DeepSeek)
- **Piyasa Verisi:** yfinance, ccxt, TCMB EVDS API, FRED API
- **Web Arayüzü:** HTML5, Jinja2, Chart.js, Vanilla JS — PB JWT giriş akışı, CSP temizliği ve `innerHTML`-siz DOM render (P14) canlı tarayıcı E2E ile doğrulandı; USD/TRY para birimi seçicisi API `currency` alanına dinamik bağlı

---

## 🚀 Hızlı Başlangıç

### Gereksinimler

- Python 3.11 veya üzeri
- PocketBase v0.40.6
- Git

### Yerel Kurulum (Manuel)

1. **Depoyu klonlayın:**
   ```bash
   git clone https://github.com/ertugerata/futureWallet_new.git
   cd futureWallet_new
   ```

2. **PocketBase'i kurun ve başlatın:**
   PocketBase v0.40.6 binary'sini indirin ve ayrı bir terminalde, **repo kökünde** çalıştırın:
   ```bash
   curl -sL -o pb.zip https://github.com/pocketbase/pocketbase/releases/download/v0.40.6/pocketbase_0.40.6_linux_amd64.zip && unzip pb.zip
   ./pocketbase --dir ./pb_data superuser upsert 'superuser@sirket.local' 'GucluParola123!'
   ./pocketbase serve --dir ./pb_data --http 127.0.0.1:8080
   ```

   Port `8080`, `POCKETBASE_URL` varsayımıyla (`http://localhost:8080`) birebir eşleşir. Repo kökünde koşulduğunda `pb_migrations/` otomatik uygulanır; sonucunda 6 koleksiyon (`users`, `transactions`, `decisions`, `shadow_portfolios`, `macro_data`, `price_history`) oluşur — API bunu açılışta ayrıca doğrular (`/health` → `pb: ok|down`).

3. **Python sanal ortamı kurun ve bağımlılıkları yükleyin** (repo kuralı: `uv` — `bin/uv` gitignore'dadır; yoksa kurun):
   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh   # uv yoksa
   uv venv
   uv pip install -r requirements.txt
   ```

4. **Çevre değişkenlerini ayarlayın:**
   ```bash
   cp .env.example .env
   # POCKETBASE_EMAIL + POCKETBASE_PASSWORD zorunlu (.env.example'da boş bırakılır);
   # POCKETBASE_URL yalnız farklı port/host için; AI için OPENROUTER_API_KEY opsiyonel
   ```

5. **Uygulamayı başlatın:**
   ```bash
   uvicorn api.app:app --host 127.0.0.1 --port 8000 --reload
   ```

6. **Erişim:**
   - Web Arayüzü: [http://127.0.0.1:8000/web/](http://127.0.0.1:8000/web/)
   - API Dokümantasyonu (Swagger): [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) — yalnızca `DEBUG=true` iken açıktır
   - Sistem Sağlık Kontrolü: [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health) (`pb: ok|down` alanıyla)

---

## 🔐 Yapılandırma (Environment Variables)

Hassas anahtarlar ve ortam değişkenleri `.env` dosyası üzerinden yapılandırılır:

| Değişken | Açıklama | Varsayılan | Zorunlu mu? |
|---|---|---|---|
| `POCKETBASE_URL` | PocketBase sunucu URL'si (servis→PB) | `http://localhost:8080` | Hayır (compose bunu ağ içi değere sabitler) |
| `POCKETBASE_EMAIL` | PocketBase superuser e-postası | - | **Evet** (eksikse `config.py` RuntimeError) |
| `POCKETBASE_PASSWORD` | PocketBase superuser parolası | - | **Evet** (eksikse `config.py` RuntimeError) |
| `ALLOWED_ORIGINS` | CORS izinli origin listesi (virgüllü) | `""` (yalnızca same-origin) | Hayır |
| `ALLOWED_HOSTS` | İzinli HTTP Host başlıkları | `localhost,127.0.0.1` | Hayır |
| `OPENROUTER_API_KEY` | OpenRouter API anahtarı | `""` | AI özellikleri için (yoksa AI uçları 503) |
| `OPENROUTER_BASE_URL` | OpenRouter temel adresi | `https://openrouter.ai/api/v1` | Hayır |
| `OPENROUTER_MODELS` | Model fallback zinciri (virgüllü; boşsa AI uçları 503) | `""` | Hayır |
| `ENABLE_SCHEDULER` | APScheduler açık/kapalı | `true` | Hayır |
| `SCHEDULER_LEADER` | `WEB_CONCURRENCY>1` iken scheduler'ı başlatan tek worker | `true` | Hayır |
| `WEB_CONCURRENCY` | Worker sayısı (>1 ise scheduler yalnız leader'da; rate limiter süreç bazlı) | `1` | Hayır |
| `TCMB_API_KEY` | TCMB EVDS API anahtarı | `""` | TÜFE benchmark için |
| `FRED_API_KEY` | FRED API anahtarı | `""` | US CPI benchmark için |
| `AUTO_RETROSPECTIVE` | Otomatik retrospektif aktif/pasif (EXPIRED kararlar için) | `false` | Hayır |
| `AUTO_RETROSPECTIVE_DAILY_LIMIT` | Otomatik retrospektif günlük kullanıcı limiti | `10` | Hayır |
| `APP_HOST` / `APP_PORT` | Uvicorn bind hedefi (`uvicorn` CLI kullanılıyorsa CLI geçerli) | `127.0.0.1` / `8000` | Hayır |
| `APP_ENV` | Ortam; `production` iken `COOKIE_SECURE=false` **açılışta hata** | `development` | Hayır |
| `COOKIE_SECURE` | Oturum çerezi Secure bayrağı (true → `__Host-fw_session`) | `false` | Hayır |
| `DEBUG` | `/docs` açınlığı + HSTS atlaması | `false` | Hayır |
| `TRUSTED_PROXIES` | Güvenilen proxy IP/CIDR listesi (XFF okuma izni) | `""` | Hayır |
| `LOGIN_RATE_LIMIT_PER_MINUTE` | Login limiti (IP+identity başına/dk) | `5` | Hayır |
| `LOGIN_IP_MINUTE_LIMIT` | Login limiti (yalnız IP başına/dk) | `20` | Hayır |
| `LOGIN_GLOBAL_MINUTE_LIMIT` | Login global limit (dk) | `100` | Hayır |
| `AI_DAILY_LIMIT_PER_USER` / `AI_MINUTE_LIMIT_PER_USER` | AI uçları günlük/dk limiti | `30` / `5` | Hayır |
| `VALUE_SERIES_MINUTE_LIMIT` / `VALUE_SERIES_DAILY_LIMIT` | value-series uç limiti | `10` / `100` | Hayır |
| `SIMULATION_MINUTE_LIMIT` / `SIMULATION_DAILY_LIMIT` | monte-carlo + stress-test limiti | `6` / `60` | Hayır |
| `NARRATIVE_MINUTE_LIMIT` / `NARRATIVE_DAILY_LIMIT` | narrative uç limiti | `5` / `30` | Hayır |

> **Fail-Closed Güvenlik Notu:** `POCKETBASE_EMAIL`/`POCKETBASE_PASSWORD` boşsa uygulama import aşamasında RuntimeError ile başlar.

---

## 🔐 Kimlik Doğrulama

Statik API token **yoktur**. Tüm `/api/*` uçları PocketBase kullanıcı JWT'si ister:

```bash
# 1. Kullanıcı oluşturun (PB admin veya kayıt) ve token alın:
curl -X POST $POCKETBASE_URL/api/collections/users/auth-with-password \
  -H 'Content-Type: application/json' \
  -d '{"identity":"user@sirket.local","password":"Parola123!"}'

# 2. API çağrılarında taşıyın:
curl -H "Authorization: Bearer <token>" http://127.0.0.1:8000/api/portfolio/snapshot
```

Sunucu token'ı `users/auth_refresh` ile doğrular (geçersiz/süresi dolmuş → 401); tüm veri erişimi PB erişim kuralları ve uygulama tarafı sahiplik kontrolleriyle kullanıcı bazında izole edilir (başkasının kaynağı → 404). PB record ID'leri uç girişinde `^[a-z0-9]{15}$` formatında doğrulanır — biçimsiz ID path/query/body'de servise inmeden 422 döner.

> **Not: PB JWT sunucuda iptal edilemez.** PocketBase JWT'leri stateless'tir; sunucu tarafında blacklist/revocation mekanizması yoktur. Çıkış yapıldığında (`/api/auth/logout`) yalnızca HttpOnly cookie temizlenir; JWT kendi `exp` süresi dolana kadar geçerli kalır. Güvenlik için PB token ömrünü (PB admin panelinde) kısaltmayı düşünün (örn. 15-30 dk). Logout sonrası token hırsızlığı riskini azaltmak için kısa TTL önerilir.
---

## 🐳 Docker Compose ile Çalıştırma

En kolay ve izole kurulum yolu Docker Compose kullanmaktır.

```bash
# 1. Ortam dosyasını oluşturun
cp .env.example .env

# 2. .env içinde şifre ve anahtarları düzenleyin
# 3. Servisleri derleyin ve ayağa kaldırın
docker compose up -d --build
```

### Konteyner Mimarisi

- `pocketbase`: PocketBase v0.40.6 servisi. **Host'a port yayını yoktur** (yalnız compose ağı içinden `pocketbase:8090`; UI artık PB'ye doğrudan gitmez — v8 P7). Veritabanı verisi adlandırılmış Docker volume'ünde (`pb_data`) kalıcı saklanır; migration'lar imajla gelir. **CORS `--origins` flag** ile sadece izinli origin'lere izin verir (`PB_ALLOWED_ORIGINS` env ile ayarlanır).
- `futurewallet`: FastAPI hesaplama servisi (`127.0.0.1:8000:8000`). Servis→PB trafiği ağ-internal `POCKETBASE_URL=http://pocketbase:8090`. Tüm tarayıcı trafiği aynı origin'e (`/api/*`, `/health`) gider; CSP `connect-src 'self'`. Uvicorn container içinde `0.0.0.0:8000`'e bind olur (port yayını host'ta yalnız `127.0.0.1`'e bağlıdır).

**Güvenlik Sertleştirme (v5 P7):**
- `pocketbase`: `cap_drop: [ALL]`, `security_opt: [no-new-privileges:true]`
- `futurewallet`: `read_only: true`, `tmpfs: [/tmp]`, `cap_drop: [ALL]`, `security_opt: [no-new-privileges:true]`

Günlükleri takip etmek için:
```bash
docker compose logs -f futurewallet
```

Kapatmak için:
```bash
docker compose down
```

---

## 🧪 Test ve Kalite Kontrolleri

Proje kurallarına göre (`TODO.md` Temel İlke, Prompt 0):
- Kod değişiklikleri **gerçek PocketBase v0.40.6** instance'ına karşı doğrulanmalıdır.
- MagicMock veya sahte in-memory SQLite veritabanı PocketBase entegrasyonu için kanıt sayılmaz.

```bash
# Statik kod analizi ve lint
ruff check .
ruff format --check .

# Tip denetimi (gevşek mod)
mypy api services config.py web_app

# Testleri çalıştırma (PocketBase binary'si tests/conftest.py tarafından
# otomatik indirilir ve pb_bin/ içinde önbelleklenir) — mevcut durum: 159 passed + 10 hardening
pytest -q

# Hardening regresyon testleri
pytest tests/test_hardening.py -q

# v5 regresyon testleri (P1-P9 kapsamında)
pytest tests/test_v5_regressions.py -q
```

CI (`.github/workflows/ci.yml`) bu adımların tamamını + ayrı `python -c "import api.app"` duman adımı, `pip-audit` ve docker build'i koşar.

### Mevcut Test Durumu
```
pytest -q              → 159 passed, 19 warnings
ruff check .           → 0 hata
ruff format --check .  → 43 files already formatted
mypy api services...   → Success: no issues found
```

---

## 🔒 Çoklu Worker (WEB_CONCURRENCY > 1) Uyarısı

FutureWallet şu anda süreç içi `threading.Lock` ile kullanıcı bazlı kilitleme yapar (`services/ledger_service.py:_get_user_lock`). Bu tek worker (`WEB_CONCURRENCY=1`) için yeterlidir.

**`WEB_CONCURRENCY > 1` (Gunicorn çoklu worker) ile üretimda çalışırken:**
- Süreç içi kilitler işlemler arası paylaşılmaz → kontrol-sonra-yaz yarışı riski (add_transaction, void_transaction)
- Rate limiter sözlükleri (`services/rate_limit.py`) süreç başına yinelenir → limitler bypass edilebilir

**Faz 2 için gerekenler:**
- Dağıtık kilit: Redis tabanlı `SETNX`/`Redlock` (Redis `redis-py` + `redis-lock` veya `redis-py` native)
- Merkezi rate limiter: Redis sorted sets (sliding window) veya token bucket
- PB koleksiyonu için `user` alanı unique index + `filter` atomikliği yeterli ama uygulamaköprüsü kilitlenmeli

Şimdilik **tek worker** (`WEB_CONCURRENCY=1`, `SCHEDULER_LEADER=true`) ile çalıştırın. `docker-compose.yml` bu durumu varsayılan olarak sağlar.

---

## 🔴 v7 Kritik Sertleştirme Özeti (P1-P7 Tamamlandı)

| Phase | Konu | Durum |
|-------|------|-------|
| **P1** | Giriş akışı & admin client kirlenmesi (JSON body, anon client, secure cookies, rate limit, self-heal) | ✅ |
| **P2** | Router↔Service kontratları, eksik `/evaluate`, target-check GET, frontend uyumu | ✅ |
| **P3** | Event loop bloklama (async→sync handlers, health check <0.8s) | ✅ |
| **P4** | Hata semantiği & sızıntı önleme (typed exceptions, centralized handlers, 27 bare catch düzeltildi) | ✅ |
| **P5** | CSRF koruması (exact Origin match, X-Requested-With, Bearer exempt, all write routers) | ✅ |
| **P6** | İstek gövdesi sınırı chunked (ASGI middleware, receive() wrapper, 64KB limit) | ✅ |
| **P7** | Test/CI/Doc tutarlılığı (dynamic test count, TODO.md 159, ruff/mypy temiz) | ✅ |

**Toplam:** 159 test + 10 hardening — hepsi yeşil.

---

## ⚠️ Yasal Uyarı

> **Bu platform ve yazılım yatırım tavsiyesi niteliğinde değildir.**

FutureWallet, yalnızca bireysel yatırımcıların kendi karar süreçlerini ve portföy hareketlerini takip etmelerini kolaylaştırmak amacıyla tasarlanmış bir **karar destek** aracıdır.

Sistem tarafından sunulan:
- Portföy snapshot'ları ve getiri hesaplamaları,
- Enflasyondan arındırılmış reel değerlemeler,
- Monte Carlo olasılık dağılımları ve stres testi simülasyonları,
- AI destekli karar retrospektifleri ve piyasa risk anlatıları

geçmiş verilere ve varsayımsal matematiksel modellere dayanır. Gelecekteki getirileri garanti etmez. Yatırım kararlarınızı vermeden önce lisanslı finansal danışmanlardan profesyonel destek alınız.

---

## 📚 Dokümantasyon ve Referanslar

- **MVP.md** — Ürün vizyonu, mimari, veri modeli, sprint planı, bilinen sınırlar (Faz 2)
- **TODO.md** — Sprint takip listesi, hızlı kontrol listesi, v4/v5/v7 hardening özeti
- **docs/agents/** — Agent kuralları (issue-tracker, domain, triage-labels)
- **docs/archive/** — Eski prompt dosyaları (v4/v5/v7) ve iş planları (referans)
- **docs/plans/** — Sprint planlama notları

---

## 🏷️ v5 Sertleştirme Özeti (Tamamlandı)

| Prompt | Konu | Durum |
|--------|------|-------|
| P5-1 | VaR/CVaR yön hatası (loss-based, percentile 95/99) | ✅ |
| P5-2 | value-series lookahead/çift sayım düzeltme + golden test | ✅ |
| P5-3 | PB Dockerfile checksums.txt (sha256 doğrulama) | ✅ |
| P5-4 | Chart.js yerel vendor + CSP `script-src 'self'` | ✅ |
| P5-5 | CI Lint (ruff/mypy) temiz | ✅ |
| P5-6 | AUTO_RETROSPECTIVE scheduler job + housing_index NumberField migration | ✅ |
| P5-7 | Exception handlers + PB CORS `--origins` + docker-compose security hardening | ✅ |
| P5-8 | MVP.md / TODO.md v7 senkronize | ✅ |
| P5-9 | Regresyon test dosyası (`tests/test_v5_regressions.py`) | ✅ |

**Toplam:** 159 test + 10 hardening — hepsi yeşil.