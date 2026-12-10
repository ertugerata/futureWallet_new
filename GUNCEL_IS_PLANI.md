# FutureWallet – Güncel İş Planı (2026-12-10)

> **Kaynak:** `MVP.md`, `TODO.md` (v7), `FUTUREWALLET_DUZELTME_PROMPTLARI_v7.md`
> **Durum:** Sprint 1-4 ✅, v4 Sertleştirme ✅, v5 Doğrulama (9 hata) ✅ — **114/114 test + 10/10 hardening yeşil**
> **Son Doğrulama:** `pytest tests` → 114/114 geçti; `ruff check .` + `ruff format --check .` sıfır hata; `mypy api services config.py web_app` hatasız; `python -c "import api.app"` başarılı.

---

## ✅ TAMAMLANAN — MVP Çekirdek (Sprint 1-4 + v4 + v5)

| Alan | Durum | Kanıt |
|------|-------|-------|
| Auth/JWT + PB geçişi | ✅ | 114 test geçiyor |
| Fiyat servisi (yfinance+ccxt+PB cache) + time-travel | ✅ | Benchmark testleri yeşil |
| EVDS/TÜFE + Gram Altın formülü | ✅ | `housing_index` number field migration (v5 P6) |
| Gölge Portföy (held/bought instead) | ✅ | CRUD endpoint testleri geçiyor |
| OpenRouter AI (fallback zinciri, hız sınırı, hata gizleme) | ✅ | 502/503 semantiği, 429 + Retry-After |
| Monte Carlo (GBM drift düzeltmeli) + VaR/CVaR | ✅ | Yön hatası düzeltildi (v5 P1) |
| Stres testi + AI risk anlatısı | ✅ | Histogram 40 kutu, 3/6/12 ay tek çağrı |
| Web UI: PB login (HttpOnly cookie), Bearer JWT, CSP hardened | ✅ | Canlı tarayıcı E2E doğrulandı |
| Docker: non-root, checksum doğrulamalı PB, CSP, `/health` real PB check | ✅ | Security hardening (read_only, cap_drop, no-new-privileges) |
| Zamanlayıcı: EXPIRED, refresh_macro, auto_retrospective (leader korumalı) | ✅ | İlk çalışma ~30 sn, 24h interval |
| Value-series: N+1/lookahead/çift sayım düzeltildi | ✅ | Toplu PB sorgusu + fiyat cache (v5 P2) |
| CI Lint (ruff/mypy) temiz | ✅ | v5 P5 |
| Hata semantiği: exception handler, PB/compose sertleştirme | ✅ | v5 P7 |
| MVP/TODO senkronize | ✅ | v5 P8 |
| Regresyon test dosyası + son doğrulama | ✅ | v5 P9 |

---

## 📋 Faz 2 — Kalan İşler (MVP Kapsamı Dışı)

| # | Konu | Öncelik | Açıklama | Bağımlılık |
|---|------|---------|----------|------------|
| 1 | **ENAG TÜFE** | Düşük | TÜİK resmi TÜFE verisi; ENAG resmi API yok → kullanıcı yüklemeli opsiyonel seri | PocketBase `macro_data` collection'a `enag_cpi` alanı eklenebilir |
| 2 | **Ev/Kira Katsayısı** | Düşük | EVDS `housing_index` eklendi (v5 P6); kira endeksi ayrı seri olarak Faz 2 | EVDS konut fiyat endeksi serisiyle aynı pattern |
| 3 | **Çok Worker Dağıtım** | Orta | `WEB_CONCURRENCY>1` zamanlayıcı + hız sınırı tek leader şartı; Paylaşımlı Redis/DB ile merkezi rate limit gerekir | `SCHEDULER_LEADER` env, Redis backend |
| 4 | **Otomatik Retrospektif** | Düşük | `AUTO_RETROSPECTIVE=true` iken scheduler job çalışır; varsayılan `false` | v5 P6 migration hazır, job implementasyonu var |

---

## 🔧 Teknik Borç / İyileştirme (İsteğe Bağlı)

| # | Konu | Not |
|---|------|-----|
| 1 | API modülerleştirme tamamlandı (`api/routers/`) | `api/app.py` ~250 satır; router'lar: auth, transactions, decisions, portfolio, simulation, web |
| 2 | Asset tipi çözümleyici merkezi (`services/asset_types.py`) | `guess_asset_type`, `normalize_symbol`, `get_asset_currency` tek otorite |
| 3 | Frontend form birleştirildi (`web_app/static/decision_form.js`) | Modal + sayfa formu tek modül |
| 4 | UTC yardımcıları (`services/utils.py`) | `utc_now()`, `utc_today()`, `parse_optional_positive_float()` |
| 5 | PB admin auto-reauth + retry wrapper | `services/pb.py`: sync/async, exponential backoff, kilit mekanizması |

---

## 🚫 Yapılmayacak / Kaldırılan

- `X-User-ID`, statik `API_TOKEN` → **Kaldırıldı** (PB JWT + HttpOnly cookie)
- `futurewallet.db`, `db.py`, `sanitize_symbols.py`, `future_price.py` → **Silindi**
- `google-genai`, `schedule`, `sqlalchemy`, `pytest-mock` → **Requirements'tan çıkarıldı**
- Eski plan dosyaları (`FUTUREWALLET_DUZELTME_PROMPTLARI.md`, `SPRINT_PLANI_KALANLAR.md`, eski `GUNCEL_IS_PLANI.md`) → **Arşivlendi / Git log'da**

---

## ✅ Kabul Kriterleri (Definition of Done)

```text
[ ] pytest tests                    → 114/114 yeşil
[ ] ruff check . + ruff format      → 0 hata
[ ] mypy api services config web_app → hatasız (gevşek mod)
[ ] python -c "import api.app"      → başarılı
[ ] Docker compose build + up       → user!=root, CSP hardened, /health real PB check
[ ] Canlı tarayıcı E2E login        → HttpOnly cookie, CSP/konsol hatasız dashboard
```

---

## 📌 Notlar

1. **Tüm v5 hataları düzeltilmiş durumda** — bu plan sadece Faz 2 genişletmelerini ve isteğe bağlı iyileştirmeleri içerir.
2. **Test sayısı sabitlenmemiştir** — yeni test eklendiğinde sayı artar; `pytest -q` çıktısı referanstır.
3. **Faz 2 başlangıcı:** Çok worker dağıtımı (Redis merkezi rate limit) en yüksek ROI'lidir; diğerleri kullanıcı talebine göre.