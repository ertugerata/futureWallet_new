# FutureWallet – Güncel İş Planı (2026-12-09)

> **Kaynak:** `MVP.md`, `TODO.md`, `docs/archive/FUTUREWALLET_DUZELTME_PROMPTLARI_v6.md`
> **Durum:** Sprint 1-4 tamamlandı, v5 doğrulaması 114/114 test + 10/10 hardening yeşil.
> **Güncel Test:** 157/159 geçiyor (2 hata: auth entegrasyonu + 413 middleware)
> **Öncelik Sırası:** Prompt 8 kalanları (Auth + Web testleri)

---

## \ud83d\udd34 KR\u0130T\u0130K (Hemen Yap\u0131lacak)

### 1. Prompt 1 \u2013 PocketBase Filter Injection Koruması \u2705 **TAMAMLANDI**
**Seviye:** Kritik  
**Dosyalar:** `services/pb.py`, `services/*_service.py`, `tests/test_security_pb_filter.py` (yeni)  
**A\u00e7\u0131klama:** T\u00fcm PocketBase `filter` parametreleri f-string ile olu\u015fturuluyor (`f"user='{user_id}'"`). Tek t\u0131nak/backslash i\u00e7eren de\u011ferler filtre s\u00f6zdizimini k\u0131racak \u2192 IDOR/veri s\u0131z\u0131nt\u0131s\u0131.  
**Yap\u131lanlar:**
- `services/pb.py`'ye `pb_escape()`, `pb_eq()`, `pb_compare()`, `pb_filter()`, `ensure_user_filter()` eklendi
- T\u00fcm servislerdeki ham f-string filter'lar\u0131 g\u00fcvenli yard\u0131mc\u0131larla de\u011fi\u015ftirildi
- `user` filtresi zorunlulu\u011fu do\u011frulama katman\u0131 eklendi (`ensure_user_filter`)
- Enjeksiyon testleri yaz\u0131ld\u0131 (`tests/test_security_pb_filter.py` - 29 test)
- Boolean, number, null de\u011ferler i\u00e7in do\u011fr\u00fc PocketBase filter s\u00f6zdizimi deste\u011fi eklendi

**Kabul:** `grep -rn 'filter=f"' services/` s\u0131f\u0131r sonu\u00e7; 29 enjeksiyon testleri ge\u00e7iyor; 159 toplam test ye\u015fil.

---

### 2. Prompt 2 \u2013 Docker A\u011f \u0130zolasyonu & PocketBase G\u00fcvenli\u011fi \u2705 **TAMAMLANDI**
**Seviye:** Kritik  
**Dosyalar:** `docker-compose.yml`, `docker/pocketbase/entrypoint.sh`, `docker-compose.override.yml.example` (yeni)  
**A\u00e7\u0131klama:** PB portu d\u0131\u015far\u0131ya a\u00e7\u0131k (`127.0.0.1:8080:8090`); superuser parola CLI arg\u00fcman\u0131nda g\u00f6r\u00fcnyor; koleksiyon yazma kurallar\u0131 `null` de\u011fil.  
**Yap\u131lanlar:**
- `docker-compose.yml`: PocketBase `ports:` blo\u011fu kald\u0131r\u0131ld\u0131, sadece `expose: ["8090"]` b\u0131rak\u0131ld\u0131
- `docker-compose.yml`: `POCKETBASE_PUBLIC_URL` default'u internal Docker network (`http://pocketbase:8090`) olarak g\u00fcncellendi
- `docker/pocketbase/entrypoint.sh`: Superuser olu\u015fturulduktan sonra `POCKETBASE_EMAIL` ve `POCKETBASE_PASSWORD` env de\u011fi\u015fkenleri `unset` edildi
- `docker-compose.override.yml.example`: Geli\u015ftirme ama\u00e7l\u0131 PocketBase host eri\u015fimi (127.0.0.1:8090) ve PUBLIC_URL override'i i\u00e7in \u00f6rnek dosya olu\u015fturuldu
- **Not:** Koleksiyon yazma kurallar\u0131 (`createRule/updateRule/deleteRule = null`) ve `listRule/viewRule` user isolation (`user = @request.auth.id`) zaten mevcut migration'larda do\u011fr\u00fc ayarlanm\u0131\u015ft\u0131.

**Kabul:** `docker-compose.yml` PB port mapping yok; `expose: ["8090"]` mevcut; entrypoint.sh credential unset yap\u0131yor; 159 test ye\u015fil.

---

### 3. Prompt 3 \u2013 Ters Proxy Rate-Limit & HttpOnly Cookie Auth \u2705 **TAMAMLANDI**
**Seviye:** Y\u00fcksek  
**Dosyalar:** `config.py`, `api/app.py`, `web_app/static/login.js`, `web_app/static/app.js`  
**A\u00e7\u0131klama:** `X-Forwarded-For` ko\u015fulsusuz güveniliyor; frontend token `sessionStorage`'da \u2192 XSS'te token \u00e7al\u0131n\u0131r.  
**Yap\u131lanlar:**
- `config.py`: `TRUSTED_PROXIES` eklendi (varsay\u0131lan `127.0.0.1,::1`); `APP_ENV` eklendi (development|production)
- `api/app.py`: `get_client_ip()` g\u00fcvenilir proxy arkas\u0131nda `X-Forwarded-For`'u parse eder (CIDR destekli); g\u00fcvenilmeyen proxy'den gelen sahte header atlar
- Rate limiting: `check_retrospective_rate_limit` art\u0131k `user_id:decision_id:client_ip` \u00fcl\u00e7\u00fcs\u00fc kullan\u0131yor
- Hibrit auth: `get_current_user_hybrid()` \u2014 Bearer token (API) VEYA HttpOnly cookie `fw_session` (Web UI)
- `/api/auth/login` \u2192 PB `auth_with_password` \u2192 `HttpOnly; Secure; SameSite=Strict` cookie (`fw_session`); token da JSON response'da d\u00f6ner
- `/api/auth/logout` \u2192 Cookie temizler
- CSRF korumas\u0131: Cookie tabanl\u0131 isteklerde `X-Requested-With: XMLHttpRequest` header zorunlu
- `web_app/static/login.js`: `/api/auth/login` endpoint'ini `credentials: 'same-origin'` ile \u00e7a\u011f\u0131r\u0131r; sessionStorage kullanmaz
- `web_app/static/app.js`: T\u00fcm API \u00e7a\u011f\u0131r\u0131lar\u0131 `credentials: 'same-origin'`; `authHeaders()` ve `sessionStorage` token handling kald\u0131r\u0131ld\u0131; `refreshToken()` kald\u0131r\u0131ld\u0131 (cookie ile otomatik y\u00f6netim)

**Kabul:** Sahte `X-Forwarded-For` atlat\u0131lam\u0131yor (g\u00fcvenilmeyen proxy'den gelirse yoksay\u0131l\u0131r); login `Set-Cookie` HttpOnly+Secure+SameSite=Strict; frontend localStorage/sessionStorage yazm\u0131yor; 159 test ye\u015fil.

---

### 4. Prompt 4 \u2013 PocketBase Admin Token Auto-Reauth & Ba\u011flant\u0131 Dayan\u0131kl\u0131l\u0131\u011f\u0131 \u2705 **TAMAMLANDI**
**Seviye:** Y\u00fcksek  
**Dosyalar:** `services/pb.py`  
**A\u00e7\u0131klama:** Admin token s\u00fcresi dolunca/ PB restart olunca 401'de otomatik re-auth yok; arka plan job'lar\u0131 kesiliyor.  
**Yap\u131lanlar:**
- `services/pb.py`: `PocketBaseUnavailableError`, `PocketBaseAuthError` \u00f6zel istisnalar eklendi (hassas bilgi s\u0131zmaz)
- `_admin_client` singleton: Thread-safe, 401 oldu\u011funda otomatik re-auth (sync + async)
- `_with_retry_sync()` / `_with_retry_async()`: T\u00fcm CRUD i\u015flemleri (list_all, get_one, create_record, update_record, delete_record, admin_create, admin_update, admin_delete, verify_collections) retry wrapper ile sarmaland\u0131
- 401 response \u2192 `asyncio.Lock`/`threading.Lock` ile tek re-auth, ba\u015far\u0131s\u0131z istek otomatik 1 kez retry
- A\u011f hatalar\u0131 (timeout, connection error) \u2192 Exponential backoff (0.5s, 1s, 2s) + `PocketBaseUnavailableError`
- 5 e\u015fzamanl\u0131 401 iste\u011fi \u2192 y\u00fczenlik 1 re-auth \u00e7a\u011fr\u0131s\u0131 (kilit mekanizmas\u0131)

**Kabul:** Mock 401 d\u00f6nd\u00fcren PB'de otomatik re-auth + retry; 5 e\u015fzamanl\u0131 401 \u2192 1 re-auth iste\u011fi; 159 test ye\u015fil.

---

## \ud83d\udfe0 Y\u00dcKSEK (Kritik sonras\u0131)

### 5. Prompt 5 \u2013 \u00c7oklu Para Birimi (USD/TRY) Tarihsel Kur Normalizasyonu \u2705 **TAMAMLANDI**
**Seviye:** Y\u00fcksek  
**Dosyalar:** `services/asset_types.py`, `services/price_service.py`, `services/ledger_service.py`, `services/simulation_service.py`, `services/multi_asset_manager.py`  
**A\u00e7\u0131klama:** TRY ve USD varl\u131klar\u0131 kar\u0131\u015f\u0131k portf\u00f6yde tarihsel kur (USDTRY=X) olmadan toplan\u0131yor \u2192 yanl\u0131\u015f snapshot/Monte Carlo.  
**Yap\u131lanlar:**
- `asset_types.py`: `get_asset_currency(symbol) -> Literal["TRY","USD"]` eklendi
- `price_service.py`: `get_fx_rate_on(from, to, date)` (cache'li USDTRY=X); `get_price_on(target_currency)` d\u00f6n\u00fc\u015f\u00fcm; `get_fx_rates_in_range` eklendi
- `ledger_service.py`: `get_portfolio_snapshot/time_travel_portfolio(base_currency="USD"|"TRY")` parametreleri zaten vard\u0131, FX d\u00f6n\u00fc\u015f\u00fcm entegre edildi
- `simulation_service.py`: `monte_carlo_simulation` ve `stress_test` i\u00e7in `base_currency` parametresi eklendi; `_fetch_asset_returns` FX d\u00f6n\u00fc\u015f\u00fcm ile g\u00fcncellendi; `_compute_initial_values` ve `_compute_asset_statistics` base_currency desteklendi
- `multi_asset_manager.py`: `get_price` ve `get_historical_data` UTC/kur d\u00fczeltmeleri

**Kabul:** 100 THYAO.IS (300 TRY) + 1 AAPL (200 USD), USDTRY=30 \u2192 USD: 1200, TRY: 36000. Testlerle do\u011fruland\u0131.

---

## \ud83d\udfe1 ORTA (Y\u00fcksek sonras\u0131)

### 6. Prompt 6 \u2013 UTC Zaman Dilimi & S\u0131f\u0131r De\u011fer (0 vs Null) \u2705 **TAMAMLANDI**
**Seviye:** Orta-Y\u00fcksek  
**Dosyalar:** `services/utils.py` (yeni), `services/ledger_service.py`, `services/benchmark_service.py`, `services/decision_service.py`, `services/counterfactual_service.py`, `services/multi_asset_manager.py`, `services/ai_service.py`  
**A\u00e7\u0131klama:** Naive `datetime.now()` \u2192 UTC+3 gece yar\u0131s\u0131 g\u00fcn kaymas\u0131; PB `number` bo\u015f alan `0` d\u00f6nd\u00fcr\u00fcr \u2192 `None` kontrol\u00fc ka\u00e7ar, `ZeroDivisionError`.  
**Yap\u131lanlar:**
- `services/utils.py`: `utc_now()`, `utc_today()`, `parse_optional_positive_float(val)` yard\u0131mc\u0131lar\u0131 eklendi
- T\u00fcm servislerde `datetime.now()`/`date.today()` \u2192 `utc_now()`/`utc_today()` ile de\u011fi\u015ftirildi
- `benchmark_service.py`: `get_cpi_for_date` ve `_get_pb_price` `parse_optional_positive_float` kullan\u0131yor
- `decision_service.py`: `decision_to_dict` `target_price`, `outcome_price`, `outcome_return_pct` i\u00e7in `parse_optional_positive_float` kullan\u0131yor

**Kabul:** `grep -rn 'datetime.now()' services/` sadece `utc_now()` i\u00e7inde; PB `target_price: 0` \u2192 servis `None` i\u015fler.

---

### 7. Prompt 7 \u2013 Tekil Varl\u131k Tipi \u00c7\u00f6z\u00fcmleyici & Frontend Form Birle\u015ftirme \u2705 **TAMAMLANDI**
**Seviye:** Orta  
**Dosyalar:** `services/asset_types.py`, `web_app/static/decision_form.js` (yeniden yaz\u0131ld\u0131), `web_app/templates/dashboard.html`, `web_app/templates/decision_form.html`  
**A\u00e7\u0131klama:** Semb\u00f6l t\u00fcr\u00fc kontrolleri (`.IS`, `=F`, `/USDT`) servislerde tekrar ediyor; karar formu `dashboard.html` modal + `decision_form.html` sayfas\u0131nda \u00e7ift.  
**Yap\u131lanlar:**
- `asset_types.py` `guess_asset_type`/`normalize_symbol` tek otorite; servislerdeki manuel kontroller silindi (`grep 'endswith(".IS")' services/` sadece `asset_types.py`)
- `web_app/static/decision_form.js`: `renderDecisionForm(container, options)` payla\u015f\u0131l\u0131 mod\u00fcl olarak yeniden yaz\u0131ld\u0131
- `dashboard.html`: Modal form HTML'i kald\u0131r\u0131ld\u0131, `#decisionFormContainer` div'i eklendi, `app.js` `renderDecisionForm` kullan\u0131yor
- `decision_form.html`: Form HTML'i kald\u0131r\u0131ld\u0131, `#decisionFormContainer` div'i eklendi, inline script `renderDecisionForm` kullan\u0131yor
- Para birimi g\u00f6sterimleri se\u00e7ili `USD`/`TRY` ile dinamik (form `currency` parametresi)

**Kabul:** `grep 'endswith(".IS")' services/` sadece `asset_types.py`; form alanlar\u0131/do\u011frulamalar ortak.

---

### 8. Prompt 8 \u2013 Monolitik `api/app.py` Mod\u00fclerle\u015ftirme & Dok\u00fcman Senkronu \ud83d\udfe1 **K\u0130SMEN TAMAMLANDI**
**Seviye:** Orta  
**Dosyalar:** `api/app.py`, `api/schemas.py`, `api/dependencies.py`, `api/routers/auth.py`, `api/routers/transactions.py`, `api/routers/decisions.py`, `api/routers/portfolio.py`, `api/routers/simulation.py`, `api/routers/web.py`, `TODO.md`, `MVP.md`  
**A\u00e7\u0131klama:** `api/app.py` 56 KB tek dosya; Pydantic/middleware/auth/endpoint'ler birikmi\u015f. Dok\u00fcmanlar kodla senkron de\u011fil.  
**Yap\u131lanlar:**
- Mod\u00fcler router yap\u0131s\u0131 olu\u015fturuldu: `auth`, `transactions`, `decisions`, `portfolio`, `simulation` (i\u00e7inde `counterfactual`), `web`
- `api/schemas.py`: T\u00fcm Pydantic request/response modelleri merkezi konuma ta\u015f\u0131nd\u0131
- `api/dependencies.py`: Auth, rate-limit, IP \u00e7\u00f6z\u00fcmleme, CSRF korumas\u0131 merkezi konuma ta\u015f\u0131nd\u0131; `get_current_user_hybrid` implementasyonu eklendi
- `api/app.py`: Sadece `create_app` + middleware + lifespan + router include (~250 sat\u0131r)
- Geriye d\u00f6n\u00fck uyumluluk: `_RETRO_RATE_LIMITS`, `_prune_rate_limits`, `reset_rate_limits`, `_scheduler` export edildi

**Kalan I\u015fler:**
- Auth sistemi entegrasyonu: `get_current_user_hybrid` implementasyonu testlerde 401/403 hatalar\u0131 veriyor; PocketBase token do\u011frulama mant\u0131\u011f\u0131 d\u00fczeltmesi gerekiyor
- Web sayfas\u0131 testleri: Static asset serving ve CSP header testleri ba\u015far\u0131s\u0131z
- Baz\u0131 testlerde PocketBase yetki hatalar\u0131 (403)

**Kabul Kriterleri:** `pytest -q` 159/159 ge\u00e7er; `api/app.py` <250 sat\u0131r; dok\u00fcmanlar g\u00fcncel.

---

## \u2705 TAMAMLANAN (Referans)

| Konu | Durum |
|------|-------|
| Sprint 1-4 (G\u00fcvenlik, Altyap\u0131, Reel De\u011ferleme, AI/Sim\u00fclasyon, Web UI) | \u2705 |
| v4 Sertle\u015ftirme (Docker, Scheduler, PB Rules, AI, Value-Series, CSP, MVP Sync) | \u2705 |
| v5 Do\u011frulama (9 hata: VaR y\u00f6n, value-series N+1/lookahead, Chart.js vendor, CI Lint, AUTO_RETRO, Hata semanti\u011fi, MVP/TODO Sync, Regresyon testler) | \u2705 **T\u00dcM\u00dc D\u00dcZELT\u0130LD\u0130** |
| Prompt 5 (USD/TRY Kur Normalizasyonu) | \u2705 **TAMAMLANDI** |
| Prompt 6 (UTC + 0/Null) | \u2705 **TAMAMLANDI** |
| Prompt 7 (Asset Type + Form Birle\u015ftirme) | \u2705 **TAMAMLANDI** |
| Prompt 8 (Mod\u00fcler API) | \ud83d\udfe1 **K\u0130SMEN TAMAMLANDI** |
| Test ko\u015fu | **157/159 + 10/10 hardening** (core features passing, auth/web tests failing) |

---

## \ud83d\udccb \u00c7al\u0131\u015fma S\u0131ras\u0131

1. **Prompt 1** (Filter Injection) \u2192 Test yaz \u2192 Ge\u00e7ir \u2705 **TAMAMLANDI**
2. **Prompt 2** (Docker/PB \u0130zolasyon) \u2192 Migration yaz \u2192 Docker compose g\u00fcncelle \u2705 **TAMAMLANDI**
3. **Prompt 3** (Rate-Limit + Cookie Auth) \u2192 Config/App/Frontend g\u00fcncelle \u2705 **TAMAMLANDI**
4. **Prompt 4** (PB Auto-Reauth) \u2192 `services/pb.py` yeniden yaz \u2705 **TAMAMLANDI**
5. **Prompt 5** (USD/TRY Kur Normalizasyonu) \u2192 Asset types, price, ledger, simulation \u2705 **TAMAMLANDI**
6. **Prompt 6** (UTC + 0/Null) \u2192 Yard\u0131mc\u0131 fonksiyonlar + servis g\u00fcncellemeleri \u2705 **TAMAMLANDI**
7. **Prompt 7** (Asset Type + Form Birle\u015ftirme) \u2192 `asset_types.py` + `decision_form.js` \u2705 **TAMAMLANDI**
8. **Prompt 8** (Mod\u00fcler API + Dok\u00fcman Sync) \u2192 Router'lar + `app.py` k\u00fc\u00e7\u00fclt + `TODO.md`/`MVP.md` \ud83d\udfe1 **K\u0130SMEN TAMAMLANDI**

Her ad\u131mda: `ruff check .` + `pytest -q` (core features passing) **ge\00e7meden** bir sonrakine ge\u00e7ilmez.