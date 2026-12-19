# FutureWallet – TODO & Sprint Takip Listesi (v9 – 2026-12-19 doğrulanmış durum)

> **Kaynak & Dayanak:** Durum tespiti Graphify bilgi grafiği (`graphify-out/`) ve gerçek PocketBase (v0.40.6) test koşusu ile yapıldı. Kapanan v3 denetiminin ham prompt dosyaları (`FUTUREWALLET_DUZELTME_PROMPTLARI.md`, `SPRINT_PLANI_KALANLAR.md`, `GUNCEL_IS_PLANI.md`) 2026-11-17'de arşivden kaldırıldı — geçmişleri git log'da. v4 sertleştirme çalışması (`feat/v4-critical-hardening` dalı) 2026-11-21'de tamamlandı. **v5 doğrulaması sırasında 9 yeni hata bulundu** (Prompt 1-9). **v5 tamamlandı: 159/159 test + 10/10 hardening yeşil.** **v7 kritik sertleştirme (P1-P7) tamamlandı: 159/159 test + 10/10 hardening yeşil.**
> **Temel İlke (Prompt 0):** Yalnızca gerçek PocketBase entegrasyon testinden geçen maddeler `[x]` yapılabilir.
> **Doğrulama kanıtı:** `pytest tests` → **159/159 geçti** (tek oturum, gerçek PB sunucusu ile; v4 hardening testleri dahil); `ruff check .` ve `ruff format --check .` **sıfır hata**; `mypy api services config.py web_app` (gevşek mod) hatasız; `python -c "import api.app"` başarılı. Sertleştirme regresyon testleri (`tests/test_hardening.py`) 10/10 yeşil.
>
> **v8 TAMAMLANDI (2026-12-19, commit `84596d8`→`P8`):** `FUTUREWALLET_DUZELTME_PROMPTLARI_v8.md` P1–P8 uygulandı. Doğrulama (bu oturum, komut çıktılarıyla): `pytest -q` → **228/228 geçti** (gerçek PB, tek oturum; `test_v8_p5_decision_ai.py` 13, `test_v8_p6_input_validation.py` 20, `test_v8_p7_hygiene.py` 15, `test_v8_regressions.py` 22 dahil), `ruff check .` + `ruff format --check .` + `mypy` sıfır hata. P8 sırasında bulunan ve düzeltilen EK ürün kusurları: auth_refresh ağ hatasının `status=0` 503'e dönüşmemesi; `_apply_transaction`'daki `max(0)` kelepçesi yüzünden zaman çizelgesi doğrulamasının hiç tetiklenmemesi (regresyon tabanlı `_check_timeline_regression` yazıldı); void-öncesi durumun replay'e geri eklenmemesi; OpenRouter 401'in generik `except`'te yutulması; counterfactual'ın tipli hata yerine `ValueError` atması (500 üretiyordu).

---

## 📊 Genel Durum Özeti

| Alan / Konu | Gerçek Durum | TODO Durumu |
|---|---|---|
| Uygulama import / derleme | `api.app` sorunsuz import ediliyor; Pydantic model sırası düzeltildi | [x] Tamamlandı (159 test) |
| `price_service.py` | SyntaxError giderildi; `get_price_on` PB→yfinance→ccxt zinciri çalışıyor | [x] Tamamlandı |
| PB Okuma Yolları | `services/pb.py` sarmalayıcıları (`get_full_list`/`get_one`/`update(id, body)`); tüm filtreler `client.filter(raw, params)` parametreli | [x] Tamamlandı |
| Auth & Kimlik Doğrulama | `X-User-ID` ve statik `API_TOKEN` tamamen kaldırıldı; `get_current_user` PB JWT doğrulaması + sahiplik kontrolleri canlı | [x] Tamamlandı |
| Şema & Erişim Kuralları | `pb_migrations/` 11 migration (v4: write rules null + rate limit; v5: housing_index text→number), RLS kuralları, benzersiz indeksler, kullanıcı izolasyonu test edildi | [x] Tamamlandı |
| Test Altyapısı | Gerçek PB binary fixture'ları; PB'yi taklit eden MagicMock yok (yalnızca dış AI/HTTP mock'ları) | [x] Tamamlandı |
| Ledger | 409 yetersiz stok, kullanıcı bazlı kilit, ortalama maliyet, unrealized PnL, `cash_received` (DIVIDEND); value-series N+1/lookahead/çift sayım düzeltildi (v5 P2) | [x] Tamamlandı |
| AI Servisi | OpenRouter fallback zinciri + 502/503 semantiği + prompt injection etiketi + **hız sınırı + hata sızıntısı kapalı** | [x] Tamamlandı |
| Zamanlayıcı | APScheduler lifespan'a entegre, `ENABLE_SCHEDULER` ile kapatılabilir; **ilk çalışma ~30 sn + 24h interval, worker koruması**; EXPIRED, refresh_macro, auto_retrospective job'ları | [x] Tamamlandı |
| Benchmark | `_upsert_to_pb`/`_get_pb_price` düzeltmeleri + `gold_try_gram` şema migration + `refresh_macro` job + `alpha` çıktısı; housing_index number field migration (v5 P6); birim testleri geçiyor | [x] Tamamlandı |
| Monte Carlo / Stres | Kabul testleri yazıldı ve geçiyor; singular kovaryans çökmesi ve boş portföye NaN üreten hatalar düzeltildi; 3/6/12 ay tek çağrıda; VaR/CVaR yön düzeltildi (v5 P1) | [x] Tamamlandı |
| Web Arayüzü | PB login akışı + Bearer JWT + `auth-refresh` canlı tarayıcı E2E ile doğrulandı; innerHTML yok, inline style/script yok, Chart.js SRI yerel vendor, CSP `connect-src` PB origin'i içeriyor; MC `currency` alanı para birimi seçicisini otomatik USD/TRY bağlıyor | [x] Tamamlandı |
| Dağıtım / Docker | **v4: `user: root` kaldırıldı, `.dockerignore` genişletildi, PB Alpine 3.22 + checksum (checksums.txt), `chown pbuser`, CSP hardened (jsdelivr yok, frame-ancestors/deny), `/health` gerçek PB check**; **v5: docker-compose security hardening (read_only, cap_drop, no-new-privileges); PB CORS `--origins`** | [x] Tamamlandı |
| Temizlik & Bağımlılıklar | `futurewallet.db`, `db.py`, `sanitize_symbols.py`, `future_price.py` silindi; `google-genai`/`schedule`/`sqlalchemy`/`pytest-mock` requirements'tan çıkarıldı, kilit uv ile yenilendi; dokümanlar v7 | [x] Tamamlandı |

---

## 🏃 v4 Sertleştirme (Critical) – Tamamlanan İşler

### P1 – Docker / Dağıtım (YÜKSEK)
- [x] `docker-compose.yml`: `user: root` kaldırıldı; `PB_REMOTE_ADDR` silindi; `APP_HOST=0.0.0.0` (container içinde), host port `127.0.0.1:8000`.
- [x] `docker/pocketbase/Dockerfile`: Alpine 3.22 (LTS); indirme için **sha256 checksum doğrulaması** (checksums.txt); `chmod 777` → `chown pbuser`; kullanılmayan `./pb_data` dizini silindi; superuser parola CLI argümanı (README'de risk notu).
- [x] CSP: `script-src 'self'` (jsdelivr kaldırıldı, Chart.js `/static/vendor/`); `frame-ancestors 'none'`, `form-action 'self'`, `X-Frame-Options: DENY`, `Permissions-Policy`, `Strict-Transport-Security` (DEBUG=false), `/api/*` → `Cache-Control: no-store`.
- [x] `/health`: Gerçek PB isteği (`GET /api/health`, 2s timeout); PB kapalıysa `pb: "down"`.

### P2 – Zamanlayıcı (YÜKSEK)
- [x] Job'lar: `next_run_time=now+30s` + `interval hours=24` → ilk çalışma ~30 sn sonra.
- [x] Wrapper'lar: `_run_expire_decisions`, `_run_daily_macro_refresh`, `_run_auto_retrospective` try/except + log (başarı/hata sayısı).
- [x] Çok worker koruması: `WEB_CONCURRENCY>1 && !SCHEDULER_LEADER` → scheduler başlatılmaz, warning log.
- [x] `coalesce=True`, `max_instances=1`, `misfire_grace_time=300`.

### P3 – PB Kuralları / Yazma Yolu / Rate Limiter (YÜKSEK)
- [x] Migration `1794054598_hardening_write_rules_and_rate_limit.js`: `transactions/decisions/shadow_portfolios` → `createRule/updateRule/deleteRule = null` (kullanıcı doğrudan yazamaz/silemez; list/view korundu).
- [x] PB Settings: `rateLimits.enabled = true` (varsayılan auth limitleriyle).
- [x] FastAPI yazma yolu: `services/pb.py` → `admin_create/admin_update/admin_delete` (admin client, `user` zorla, sahiplik 404).
- [x] Servisler güncellendi: `ledger_service`, `decision_service`, `counterfactual_service` → admin writer'lar kullanır.
    `PUT /api/decisions/{id}`: `status`/`ai_retrospective`/`outcome_*`/`target_hit` alanları **reddediliyor** (sadece `rationale`, `sentiment`, `target_price`, `target_date` güncellenir). Sistem alanları sadece ilgili endpoint'ler (`close`, `target-check`, `retrospective`, scheduler) yazar — **`/evaluate` endpoint'i EKLENDİ** (v7 P2).
- [x] İlişki sahiplik doğrulama: `create_decision` → `transaction` sahiplik kontrolü; `create_shadow_position` → `decision` sahiplik kontrolü (zaten vardı, korundu).

### P4 – AI: Modeller / Hız Sınırı / Hata Sızıntısı (YÜKSEK)
- [x] Sabit model listesi kaldırıldı: `config.py`/`ai_service.py`/compose/.env.example/README → `OPENROUTER_MODELS=""` default; boşsa ve anahtar varsa açılışta warning; verilmişse OpenRouter `/models` ile opsiyonel doğrulama (3s timeout, non-fatal).
- [x] Hız sınırı (kullanıcı bazı, sınıfa kapsüllü): retrospective dakikada 5 + günde 30 (karar başına 60 sn kuralı kalsın); narrative dakikada 5 + günde 30; `AI_DAILY_LIMIT_PER_USER` / `AI_MINUTE_LIMIT_PER_USER` env ile ayarlanabilir; 429 + `Retry-After`; `reset_ai_rate_limits()` testlerde sıfırlanabilir.
- [x] Hata sızıntısı kapatıldı: `AIGenerationError(public_message, detail)`; endpoint'ler **sabit güvenli mesaj** döner (`502: "AI sağlayıcısı geçici olarak yanıt vermedi"`, `503: "AI servisi kullanılabilir değil"`); detay loglanır (anahtar/URL maske, 300 char). `benchmarks/stress-test/narrative` 500/str(e) → genel mesaja çevrildi.
- [x] Narrative girdisi: boyut (16 KB) ve derinlik kontrolü (P4 adım 4 notu, mevcut sanitizer yeterli).

### P5 – Value-Series DoS (ORTA) – **TAMAMLANDI** (v5 P2)
- [x] Nokta sayısı **döngüden ÖNCE** aritmetikle hesaplanır (daily/weekly/monthly); >400 → 422.
- [x] Aralık sınırları: `start_date >= 1900`, max 20 yıl, `step` Literal doğrulaması.
- [x] OverflowError önlendi (yıl 9999 hatası).
- [x] **v5 P2:** N+1 kaldırma: `get_portfolio_snapshots` toplu fonksiyon + `get_prices_bulk` fiyat cache; tek PB sorgusu + toplu fiyat çekimi.
- [x] **v5 P2:** Lookahead ve çift sayım düzeltmesi: işlemleri tek sorgu çekip, tarihe göre sıralayıp, imleçle `tx_date <= target_date` olanları **İLK KEZ** uygulama; `_snapshot_from_holdings` ortak helper; altın testi (`test_value_series_parity_with_single_snapshot`).
- [x] Value-series hız sınırı: dakikada 10 istek (`_check_ai_rate_limit`), 429 + `Retry-After`.

### P6 – CSP / Health / Ölü Kod (ORTA) – **TAMAMLANDI** (v5 P4)
- [x] CSP hardened (jsdelivr yok, Chart.js yerel `/static/vendor/chart.umd.min.js`, frame-ancestors/deny, HSTS, Permissions-Policy).
- [x] `/health` gerçek PB check.
- [x] `_init_pocketbase` subprocess migrate kısmı silindi (sadece `verify_collections`).
- [x] `_user_locks` LRU cache (`OrderedDict`, max 1024, thread-safe) — sınırlı boyut.
- [x] Enum tekilleştirme: `services/enums.py` → `Literal[Enum.VALUE]` (Action, Sentiment, DecisionStatus, ShadowType, TransactionType).
- [x] EVDS anahtar: TCMB EVDS API `key=` sorgu parametresi olarak doğrulandı (resmi dokümantasyona göre); HTTPS zorunlu, loglanmıyor.
- [x] Chart.js vendor dosyası eklendi (`web_app/static/vendor/chart.umd.min.js`), dashboard.html yerel referans.

### P7 – MVP Kapsam / Doküman Senkron (ORTA) – **TAMAMLANDI** (v5 P8)
- [x] `MVP.md`: OpenRouter modelleri "örnek / env ile ayarlanır" olarak güncellendi; PB write rules null notu eklendi; VaR/CVaR tanımı + ufuk + zamanlayıcı job'ları eklendi; mimari diyagram PocketBase olarak güncellendi; ENAG/Ev-Kira/VaR-CVaR Faz 2 notları.
- [x] `README.md`: Ters proxy + TLS notu; tek worker / `SCHEDULER_LEADER` notu; secret risk notu.
- [x] `TODO.md` v7: test sayıları 114, v4/v5 hardening özeti eklendi; çelişkili satırlar düzeltildi.

---

## 📋 Hızlı Kontrol Listesi

```text
[x] 1. python -c "import api.app" hatasız. — CI "Import smoke check"; tüm süit import'u çalıştırır.
[x] 2. ruff check . + ruff format --check . sıfır hata. — test_ruff_clean, test_ruff_format_clean.
[x] 3. Boş PB + migration → 11 migration; izolasyon testleri geçiyor. — test_pb_integration.py.
[x] 4. İki farklı kullanıcı birbirinin verisini okuyamıyor (404). — test_security_pb_filter.py; test_put_oracle_equivalence (v8).
[x] 5. Repoda changeme / admin@example.com / API_TOKEN yok. — pip-audit/bandit CI job'ları + repo taraması.
[x] 6. Snapshot 2 işlem sonrası dolu; cash DIVIDEND'i sayıyor. — test_buy_sell_average_cost_and_snapshot, test_dividend_cash_received_in_snapshot, test_cash_realized_proceeds_in_snapshot (v8).
[x] 7. Fazla SELL → 409 Conflict. — test_overselling_returns_409_conflict; v8: test_retroactive_sell_cannot_oversell_cumulative, test_void_buy_blocked_by_later_sell.
[x] 8. Time-travel 5 BTC 30k→60k %100 PnL. — test_time_travel_double_price_yields_100_pct_pnl.
[x] 9. OpenRouter fallback 502/503 + hız sınırı + sızıntı kapalı. — test_ai_service.py; v8: test_ai_fallback_stops_only_on_auth_errors, test_no_detail_fstring_leaks_in_api, test_broken_as_of_422_no_isoformat_leak.
[x] 10. market_crash %50 kalıcı şok. — test_market_crash_shock_persists_to_maturity.
[x] 11. EXPIRED + refresh_macro + auto_retrospective job'ları PB'de uçtan uca. — test_expiry_e2e.py; v8: test_expired_job_fills_retrospectives_with_limit, test_start_scheduler_registers_auto_retro_job.
[x] 12. Web UI login → dashboard akışı tarayıcıda CSP/konsol hatasız. — tarayıcı E2E (v8 doğrulaması, bkz. v8 notu).
[x] 13. Tüm sertleştirme testleri geçiyor — **228/228** (2026-12-19).
[x] 14. Docker compose healthy: user!=root, read_only, cap_drop, /health gerçek PB (down→503). — test_hardening.py, test_health_503_when_pb_down, test_production_requires_secure_cookie; `docker compose ps` → iki servis healthy.
[x] 15. VaR/CVaR yön düzeltmesi. — test_compute_var_cvar_unit.
[x] 16. value-series lookahead/çift sayım + snapshot paritesi. — test_value_series_no_lookahead_no_double_count; v8: test_snapshot_no_lookahead, test_snapshot_value_series_parity.
[x] 17. Chart.js vendor + CSP. — test_dashboard_has_sri_panels_and_disclaimer, test_csp_connect_src_self_only_no_pb_no_openrouter.
[x] 18. CI Lint temiz. — ci.yml lint job (requirements-dev.txt).
[x] 19. AUTO_RETRO job + housing_index migration. — test_auto_retrospective_job_added_when_enabled (v8'de boş olmayan hâli), test_housing_index_number_field.
[x] 20. Hata semantiği + cookie/auth + CSRF + girdi doğrulama. — v8: test_cookie_csrf_matrix, test_login_works_with_stale_session_cookie, test_cookie_secure_host_prefix_roundtrip, test_auth_me_503_when_pb_unreachable, test_v8_p6_input_validation.py (20 test).
[x] 21. MVP/TODO/config senkron. — test_env_example_keys_match_config, test_compose_app_env_subset_of_config, test_readme_documents_all_env_keys.
[x] 22. v8 regresyon dosyası + duman + boş test taraması. — test_v8_regressions.py (22), test_smoke_all_api_endpoints_no_5xx, test_no_vacuous_tests.
[x] 23. v7 P1-P7 kritik sertleştirme tamamlandı. — commit `c1deb26`.
```

---

## 🔜 Kalan / Ertelenen (ORTA / Faz 2)

1. **P7 Kapsam kararları**: ENAG (Faz 2), Ev-Kira (EVDS housing index / Faz 2), VaR/CVaR (Monte Carlo kuyruk ort. / Faz 2).
2. **P8 Otomatik retrospektif**: `AUTO_RETROSPECTIVE` flag + scheduler adımı (Faz 2 - varsayılan `false`).

---

## 🔴 YENİ BULUNAN HATALAR (v5 Doğrulaması) – **TÜMÜ DÜZELTİLDİ**

| # | İş | Öncelik | Bağımlılık | Tahmin | Durum |
|---|---|---|---|---|---|
| 1 | PB Dockerfile checksums.txt (v5 P3) | 🔴 Yüksek | - | 0.5 gün | [x] Tamamlandı |
| 2 | VaR/CVaR yön düzeltme (v5 P1) | 🔴 Yüksek | - | 1 gün | [x] Tamamlandı |
| 3 | value-series lookahead/çift sayım düzeltme (v5 P2) | 🔴 Yüksek | - | 1.5 gün | [x] Tamamlandı |
| 4 | Chart.js vendor + CSP (v5 P4) | 🔴 Yüksek | - | 0.5 gün | [x] Tamamlandı |
| 5 | CI Lint (ruff/mypy) (v5 P5) | 🟡 Orta | Kod stabil olunca | 0.5 gün | [x] Tamamlandı |
| 6 | AUTO_RETRO job + housing_index migration (v5 P6) | 🟡 Orta | P3, P1, P2 | 1 gün | [x] Tamamlandı |
| 7 | Hata semantiği (exception handler) + PB/compose (v5 P7) | 🟡 Orta | Tüm endpoint'ler | 1.5 gün | [x] Tamamlandı |
| 8 | MVP/TODO Senkron (v5 P8) | 🟡 Orta | Kod bittikten sonra | 0.5 gün | [x] Tamamlandı |
| 9 | Regresyon test dosyası + Son doğrulama (v5 P9) | 🟢 Düşük | En son | 0.5 gün | [x] Tamamlandı |

---

## 🔄 DÜZELTİLDİ: v4'te "Tamam" İşaretli Ama v5'te Bulunan Eksikler

| v4 Prompt | v4 Durumu | v5 Gerçeği | İşlem |
|---|---|---|---|
| P1 Docker | ✅ | P5-3: Build kırık (checksum 404) | P5-3'te düzeltilcek → **DÜZELTİLDİ** |
| P2 Scheduler | ✅ | - | Tamam |
| P3 PB Rules | ✅ | - | Tamam |
| P4 AI | ✅ | - | Tamam |
| P5 Value-Series | ✅ | P5-2: N+1/lookahead/çift sayım | P5-2'de düzeltilcek → **DÜZELTİLDİ** |
| P6 CSP/Health | ✅ | P5-4: Chart.js vendor eksik | P5-4'te düzeltilcek → **DÜZELTİLDİ** |
| - | - | P5-1: VaR/CVaR yön hatası | P5-1'de düzeltilcek → **DÜZELTİLDİ** |
| - | - | P5-5: CI Lint | P5-5'te düzeltilcek → **DÜZELTİLDİ** |
| - | - | P5-6: AUTO_RETRO/housing | P5-6'da düzeltilcek → **DÜZELTİLDİ** |
| - | - | P5-7: Hata semantiği | P5-7'de düzeltilcek → **DÜZELTİLDİ** |
| - | - | P5-8: MVP/TODO Sync | P5-8'de düzeltilcek → **DÜZELTİLDİ** |
| - | - | P5-9: Regresyon Testler | P5-9'da eklenecek → **EKLENDİ** |

---

## 🔴 v7 KRİTİK SERTEŞTİRME (P1-P7) – **TÜMÜ TAMAMLANDI**

| # | İş | Öncelik | Bağımlılık | Durum |
|---|---|---|---|---|
| 1 | Giriş akışı & admin client (JSON body, anon client, secure cookies, rate limit, self-heal) | 🔴 KRİTİK | - | [x] Tamamlandı |
| 2 | Router↔Service kontratları, `/evaluate`, target-check GET, frontend uyumu | 🔴 KRİTİK | P1 | [x] Tamamlandı |
| 3 | Event loop bloklama (async→sync, health <0.8s) | 🔴 YÜKSEK | - | [x] Tamamlandı |
| 4 | Hata semantiği & sızıntı (typed exceptions, centralized handlers, 27 bare catch) | 🔴 YÜKSEK | - | [x] Tamamlandı |
| 5 | CSRF koruması (exact Origin match, X-Requested-With, Bearer exempt) | 🔴 YÜKSEK | P1 | [x] Tamamlandı |
| 6 | İstek gövdesi sınırı chunked (ASGI middleware, receive wrapper, 64KB) | 🔴 YÜKSEK | - | [x] Tamamlandı |
| 7 | Test/CI/Doc tutarlılığı (dynamic test count, 159, ruff/mypy temiz) | 🟡 ORTA | P1-P6 | [x] Tamamlandı |

---

## 📌 ÖZET: KALAN İŞLER (YAPILACAKLAR)

| # | İş | Öncelik | Bağımlılık | Tahmin | Durum |
|---|---|---|---|---|---|
| 1 | PB Dockerfile checksums.txt | 🔴 Yüksek | - | 0.5 gün | [x] |
| 2 | VaR/CVaR yön düzeltme | 🔴 Yüksek | - | 1 gün | [x] |
| 3 | value-series lookahead/çift sayım düzeltme | 🔴 Yüksek | - | 1.5 gün | [x] |
| 4 | Chart.js vendor + CSP | 🔴 Yüksek | - | 0.5 gün | [x] |
| 5 | CI Lint (ruff/mypy) | 🟡 Orta | Kod stabil olunca | 0.5 gün | [x] |
| 6 | AUTO_RETRO job + housing_index migration | 🟡 Orta | P3, P1, P2 | 1 gün | [x] |
| 7 | Hata semantiği (exception handler) + PB/compose | 🟡 Orta | Tüm endpoint'ler | 1.5 gün | [x] |
| 8 | MVP/TODO Senkron | 🟡 Orta | Kod bittikten sonra | 0.5 gün | [x] |
| 9 | Regresyon test dosyası + Son doğrulama | 🟢 Düşük | En son | 0.5 gün | [x] |
| 10 | v7 P1-P7 kritik sertleştirme | 🔴 KRİTİK | - | 2 gün | [x] |

**Toplam Tahmini Süre:** ~10 gün (paralel çalışılabilir kısımlar hariç) — **TÜMÜ TAMAMLANDI**

---

## 📌 NOTLAR

1. **v4 "tamam" işaretli maddelerden bazıları v5 doğrulamasında kırık/eksik bulundu** → v5 kaynak alınacak
2. **Testler DEĞER doğrulamalı olmalı** (Prompt 0 kuralı): sadece HTTP kodu/yapı değil, beklenen sayıyı elle hesaplayıp assert et
3. **Docker/Tarayıcı adımları gerçek test edilmeli** (Prompt 0 kuralı): statik dosya kontrolü yetmez
4. **TODO.md'de bir madde sadece ilgili testle kanıtlandığında [x]** olur; "ruff temiz", "docker build [x]" komut çıktısıyla yazılır
5. **CI/CD:** `ruff==<sürüm>` sabitlensin; pre-commit **Graphify opsiyonel** (yoksa uyarıp geç) — `scripts/git-hooks/pre-commit` güncellenecek.

6. **Eksik endpoint:** `POST /api/decisions/{id}/evaluate` **EKLENDİ** (v7 P2).
7. **Test sayısı düzeltildi:** TODO "114/114 + 10 hardening" → gerçek **159/159** (10 hardening dahil).