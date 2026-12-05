# FutureWallet – Güncel İş Planı (2026-11-25)

> **Kaynak:** `MVP.md`, `TODO.md`, `futurewallet_duzeltme_promptlar_v6.md`
> **Durum:** Sprint 1-4 tamamlandı, v5 doğrulaması 114/114 test + 10/10 hardening yeşil.
> **Öncelik Sırası:** v6 Prompt'ları güvenlik seviyesine göre (Kritik → Yüksek → Orta).

---

## 🔴 KRİTİK (Hemen Yapılacak)

### 1. Prompt 1 – PocketBase Filter Injection Koruması ✅ **TAMAMLANDI**
**Seviye:** Kritik  
**Dosyalar:** `services/pb.py`, `services/*_service.py`, `tests/test_security_pb_filter.py` (yeni)  
**Açıklama:** Tüm PocketBase `filter` parametreleri f-string ile oluşturuluyor (`f"user='{user_id}'"`). Tek tırnak/backslash içeren değerler filtre sözdizimini kıracak → IDOR/veri sızıntısı.  
**Yapılanlar:**
- `services/pb.py`'ye `pb_escape()`, `pb_eq()`, `pb_compare()`, `pb_filter()`, `ensure_user_filter()` eklendi
- Tüm servislerdeki ham f-string filter'ları güvenli yardımcılarıyla değiştirildi
- `user` filtresi zorunluluğu doğrulama katmanı eklendi (`ensure_user_filter`)
- Enjeksiyon testleri yazıldı (`tests/test_security_pb_filter.py` - 29 test)
- Boolean, number, null değerler için doğru PocketBase filter sözdizimi desteği eklendi

**Kabul:** `grep -rn 'filter=f"' services/` sıfır sonuç; 29 enjeksiyon testleri geçiyor; 159 toplam test yeşil.

---

### 2. Prompt 2 – Docker Ağ İzolasyonu & PocketBase Güvenliği ✅ **TAMAMLANDI**
**Seviye:** Kritik  
**Dosyalar:** `docker-compose.yml`, `docker/pocketbase/entrypoint.sh`, `docker-compose.override.yml.example` (yeni)  
**Açıklama:** PB portu dışarıya açık (`127.0.0.1:8080:8090`); superuser parola CLI argümanında görünüyor; koleksiyon yazma kuralları `null` değil.  
**Yapılanlar:**
- `docker-compose.yml`: PocketBase `ports:` bloğu kaldırıldı, sadece `expose: ["8090"]` bırakıldı
- `docker-compose.yml`: `POCKETBASE_PUBLIC_URL` default'u internal Docker network (`http://pocketbase:8090`) olarak güncellendi
- `docker/pocketbase/entrypoint.sh`: Superuser oluşturulduktan sonra `POCKETBASE_EMAIL` ve `POCKETBASE_PASSWORD` env değişkenleri `unset` edildi
- `docker-compose.override.yml.example`: Geliştirme amaçlı PocketBase host erişimi (127.0.0.1:8090) ve PUBLIC_URL override'ı için örnek dosya oluşturuldu
- **Not:** Koleksiyon yazma kuralları (`createRule/updateRule/deleteRule = null`) ve `listRule/viewRule` user isolation (`user = @request.auth.id`) zaten mevcut migration'larda doğru ayarlanmıştı.

**Kabul:** `docker-compose.yml` PB port mapping yok; `expose: ["8090"]` mevcut; entrypoint.sh credential unset yapıyor; 159 test yeşil.

---

### 3. Prompt 3 – Ters Proxy Rate-Limit & HttpOnly Cookie Auth ✅ **TAMAMLANDI**
**Seviye:** Yüksek  
**Dosyalar:** `config.py`, `api/app.py`, `web_app/static/login.js`, `web_app/static/app.js`  
**Açıklama:** `X-Forwarded-For` koşulsuz güveniliyor; frontend token `sessionStorage`'da → XSS'te token çalınır.  
**Yapılanlar:**
- `config.py`: `TRUSTED_PROXIES` eklendi (varsayılan `127.0.0.1,::1`); `APP_ENV` eklendi (development|production)
- `api/app.py`: `get_client_ip()` güvenilir proxy arkasında `X-Forwarded-For`'u parse eder (CIDR destekli); güvenilmeyen proxy'den gelen sahte header atlanır
- Rate limiting: `check_retrospective_rate_limit` artık `user_id:decision_id:client_ip` üçlüsü kullanıyor
- Hibrit auth: `get_current_user_hybrid()` — Bearer token (API) VEYA HttpOnly cookie `fw_session` (Web UI)
- `/api/auth/login` → PB `auth_with_password` → `HttpOnly; Secure; SameSite=Strict` cookie (`fw_session`); token da JSON response'da döner
- `/api/auth/logout` → Cookie temizler
- CSRF koruması: Cookie tabanlı isteklerde `X-Requested-With: XMLHttpRequest` header zorunlu
- `web_app/static/login.js`: `/api/auth/login` endpoint'ini `credentials: 'same-origin'` ile çağırır; sessionStorage kullanmaz
- `web_app/static/app.js`: Tüm API çağrıları `credentials: 'same-origin'`; `authHeaders()` ve `sessionStorage` token handling kaldırıldı; `refreshToken()` kaldırıldı (cookie ile otomatik yönetim)

**Kabul:** Sahte `X-Forwarded-For` atlatılamıyor (güvenilmeyen proxy'den gelirse yoksayılır); login `Set-Cookie` HttpOnly+Secure+SameSite=Strict; frontend localStorage/sessionStorage yazmıyor; 159 test yeşil.

---

### 4. Prompt 4 – PocketBase Admin Token Auto-Reauth & Bağlantı Dayanıklılığı ✅ **TAMAMLANDI**
**Seviye:** Yüksek  
**Dosyalar:** `services/pb.py`  
**Açıklama:** Admin token süresi dolunca/ PB restart olunca 401'de otomatik re-auth yok; arka plan job'ları kesiliyor.  
**Yapılanlar:**
- `services/pb.py`: `PocketBaseUnavailableError`, `PocketBaseAuthError` özel istisnalar eklendi (hassas bilgi sızmaz)
- `_admin_client` singleton: Thread-safe, 401 olduğunda otomatik re-auth (sync + async)
- `_with_retry_sync()` / `_with_retry_async()`: Tüm CRUD işlemleri (list_all, get_one, create_record, update_record, delete_record, admin_create, admin_update, admin_delete, verify_collections) retry wrapper ile sarmalandı
- 401 response → `asyncio.Lock`/`threading.Lock` ile tek re-auth, başarısız istek otomatik 1 kez retry
- Ağ hataları (timeout, connection error) → Exponential backoff (0.5s, 1s, 2s) + `PocketBaseUnavailableError`
- 5 eşzamanlı 401 isteği → yalnızca 1 re-auth çağrısı (kilit mekanizması)

**Kabul:** Mock 401 döndüren PB'de otomatik re-auth + retry; 5 eşzamanlı 401 → 1 re-auth isteği; 159 test yeşil.

---

## 🟠 YÜKSEK (Kritik sonrası)

### 5. Prompt 5 – Çoklu Para Birimi (USD/TRY) Tarihsel Kur Normalizasyonu
**Seviye:** Yüksek  
**Dosyalar:** `services/asset_types.py`, `services/price_service.py`, `services/ledger_service.py`, `services/simulation_service.py`  
**Açıklama:** TRY ve USD varlıkları karışık portföyde tarihsel kur (USDTRY=X) olmadan toplanıyor → yanlış snapshot/Monte Carlo.  
**Yapılacaklar:**
- `asset_types.py`: `get_asset_currency(symbol) -> Literal["TRY","USD"]`
- `price_service.py`: `get_fx_rate_on(from, to, date)` (cache'li USDTRY=X); `get_price_on(target_currency)` dönüşüm
- `ledger_service.py`: `get_portfolio_snapshot/time_travel_portfolio(base_currency="USD"|"TRY")`
- `simulation_service.py`: Tüm simülasyon girdilerini `base_currency`'ye normalize et

**Kabul:** 100 THYAO.IS (300 TRY) + 1 AAPL (200 USD), USDTRY=30 → USD: 1200, TRY: 36000.

---

## 🟡 ORTA (Yüksek sonrası)

### 6. Prompt 6 – UTC Zaman Dilimi & Sıfır Değer (0 vs Null)
**Seviye:** Orta-Yüksek  
**Dosyalar:** `services/ledger_service.py`, `services/benchmark_service.py`, `services/decision_service.py`, `services/pb.py` (yardımcı)  
**Açıklama:** Naive `datetime.now()` → UTC+3 gece yarısı gün kayması; PB `number` boş alan `0` döndürür → `None` kontrolü kaçar, `ZeroDivisionError`.  
**Yapılacaklar:**
- `utc_now()`, `utc_today()` yardımcıları; tüm `datetime.now()`/`date.today()` değiştir
- `parse_optional_positive_float(val)` → `val is None or val <= 0` ise `None`
- Benchmark hesaplamalarında payda `None/<=0` → anlamlı eksik veri uyarısı

**Kabul:** `grep -rn 'datetime.now()' services/` sadece `utc_now()` içinde; PB `target_price: 0` → servis `None` işler.

---

### 7. Prompt 7 – Tekil Varlık Tipi Çözümleyici & Frontend Form Birleştirme
**Seviye:** Orta  
**Dosyalar:** `services/asset_types.py`, `web_app/static/decision_form.js` (yeni modül), `web_app/templates/dashboard.html`, `web_app/templates/decision_form.html`  
**Açıklama:** Sembol türü kontrolleri (`.IS`, `=F`, `/USDT`) servislerde tekrar ediyor; karar formu `dashboard.html` modal + `decision_form.html` sayfasında çift.  
**Yapılacaklar:**
- `asset_types.py` `guess_asset_type`/`normalize_symbol` tek otorite; servislerdeki manuel kontroller sil
- `decision_form.js` → `renderDecisionForm(container, options)` paylaşılan modül; her iki sayfa da kullanır
- Para birimi gösterimleri seçili `USD`/`TRY` ile dinamik

**Kabul:** `grep 'endswith(".IS")' services/` sadece `asset_types.py`; form alanları/doğrulamalar ortak.

---

### 8. Prompt 8 – Monolitik `api/app.py` Modülerleştirme & Doküman Senkronu
**Seviye:** Orta  
**Dosyalar:** `api/app.py`, `api/schemas.py`, `api/dependencies.py`, `api/routers/*.py` (yeni), `TODO.md`, `MVP.md`  
**Açıklama:** `api/app.py` 56 KB tek dosya; Pydantic/middleware/auth/endpoint'ler birikmiş. Dokümanlar kodla senkron değil.  
**Yapılacaklar:**
- Modüler router yapısı (`auth`, `transactions`, `decisions`, `portfolio`, `simulation`, `web`)
- `api/app.py` sadece `create_app` + middleware + lifespan + router include (<250 satır)
- `TODO.md` ve `MVP.md` mevcut kod durumu ile senkronize et

**Kabul:** `pytest -q` 114/114 geçer; `api/app.py` <250 satır; dokümanlar güncel.

---

## ✅ TAMAMLANAN (Referans)

| Konu | Durum |
|------|-------|
| Sprint 1-4 (Güvenlik, Altyapı, Reel Değerleme, AI/Simülasyon, Web UI) | ✅ |
| v4 Sertleştirme (Docker, Scheduler, PB Rules, AI, Value-Series, CSP, MVP Sync) | ✅ |
| v5 Doğrulama (9 hata: VaR yön, value-series N+1/lookahead, Chart.js vendor, CI Lint, AUTO_RETRO, Hata semantiği, MVP/TODO Sync, Regresyon testler) | ✅ **TÜMÜ DÜZELTİLDİ** |
| Test koşusu | **114/114 + 10/10 hardening** yeşil |

---

## 📋 Çalışma Sırası

1. **Prompt 1** (Filter Injection) → Test yaz → Geçir ✅ **TAMAMLANDI**
2. **Prompt 2** (Docker/PB İzolasyon) → Migration yaz → Docker compose güncelle ✅ **TAMAMLANDI**
3. **Prompt 3** (Rate-Limit + Cookie Auth) → Config/App/Frontend güncelle ✅ **TAMAMLANDI**
4. **Prompt 4** (PB Auto-Reauth) → `services/pb.py` yeniden yaz ✅ **TAMAMLANDI**
5. **Prompt 5** (USD/TRY Kur Normalizasyonu) → Asset types, price, ledger, simulation
6. **Prompt 6** (UTC + 0/Null) → Yardımcı fonksiyonlar + servis güncellemeleri
7. **Prompt 7** (Asset Type + Form Birleştirme) → `asset_types.py` + `decision_form.js`
8. **Prompt 8** (Modüler API + Doküman Sync) → Router'lar + `app.py` küçült + `TODO.md`/`MVP.md`

Her adımda: `ruff check .` + `pytest -q` (114/114 + hardening) **geçmeden** bir sonrakine geçilmez.