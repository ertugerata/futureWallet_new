# FutureWallet – Düzeltme Promptları v8 (v7 sonrası doğrulama denetimi)

Dayanak: repo `ertugerata/futureWallet_new`, commit **`283002b`** (2026-12-12); MVP.md ve TODO.md (v8).
Bu dosya v7'nin yerine geçer. v7 P1–P7'nin bir kısmı kodda gerçekten kapanmamış ya da yeni kusur üretmiş.

## A. Durum özeti

Kalite kapıları gerçekten yeşil: 159/159 test (gerçek PocketBase 0.40.6), `ruff check`, `ruff format --check`, `mypy`, `pip-audit`, `bandit -ll` temiz, repoda sır yok. Buna rağmen testlerin kapsamadığı yollarda işlevsel ve güvenlik kusurları var.

Kanıt işaretleri: **[probe]** gerçek PocketBase'e karşı geçici testle çalıştırıldı. **[ölçüm]** komut/araç çıktısı. **[kod]** kod okuması (çalıştırılmadı).

| # | Konu | Seviye | Kanıt |
|---|------|--------|-------|
| 1 | Cookie auth ↔ CSRF ↔ cookie adı uyumsuzluğu; UI yazma istekleri 403; Secure cookie Docker'da hiç açılmıyor | Kritik | probe |
| 2 | Hata sınıfları 2–3 kez tanımlı (merkezi handler'lar ölü), 26 yerde `detail=f"…{e}"` sızıntısı, PUT varlık oracle'ı | Yüksek | probe + kod |
| 3 | `async def` + bloklayan çağrılar; value-series hız sınırı bağlı değil; Monte Carlo/stres/login sınırları eksik | Yüksek | probe + kod |
| 4 | Ledger: snapshot gün kayması (lookahead), geriye dönük SELL ile aşırı satış, satış geliri nakde yazılmıyor, `1e308` ile kalıcı 500 | Yüksek | probe |
| 5 | `auto_retrospective` job'u `ImportError`; `close_decision` hesaplamıyor; retrospektif yanlış fiyat; narrative prompt enjeksiyonu | Yüksek | probe + kod |
| 6 | Girdi doğrulama boşlukları (MC `assets`, path ID'ler, tarih/para birimi parametreleri) | Orta | probe + kod |
| 7 | Ölü kod, tekrarlar, yapılandırma/Compose/README/TODO sapmaları | Orta | kod |
| 8 | Regresyon + duman testi + son doğrulama | – | – |

Sıra bağımlılığa göre: **P1 ve P2 önce** (kimlik ve hata semantiği diğer testleri etkiler). P3–P6 sonra, P7 ve P8 en son.

---

## Prompt 0 – Ortak kurallar (her promptun başına ekleyin)

```text
Proje: FutureWallet. Mimari: PocketBase v0.40.6 (DB + Auth) + FastAPI (hesaplama) + OpenRouter (LLM).
SDK: pocketbase==0.17.3 (SENKRON). Referanslar: MVP.md, TODO.md, bu v8 dosyası.

Kurallar:
- Yalnızca istenen kapsamı değiştir. Servis imzalarını değiştirirsen router ve testleri AYNI
  değişiklikte güncelle.
- Testler DEĞER ve KONTRAT doğrulamalı olsun: HTTP kodu + gövde alanları + yan etkiler. "Test
  geçiyor" kanıt değildir; v7'de 159 test geçerken auto_retrospective job'u import hatası veriyordu.
  Yalnızca `assert hasattr(...)` / `assert True` benzeri boş testler YASAK.
- PB'ye dokunan her şeyi GERÇEK PocketBase'e karşı test et (conftest: pb_server, make_user,
  api_client, auth_headers). PB'yi mock'lama.
- Paylaşılan admin client'ı kullanıcı kimlik bilgisiyle ASLA kullanma.
- Sır/token/iç URL/istisna metnini istemciye döndürme; ayrıntı yalnızca sunucu logunda (300 karakter,
  maskeli).
- Her prompt bitiminde çalıştır ve çıktıyı rapora yaz:
    ruff check . && ruff format --check . && mypy --ignore-missing-imports --follow-imports=skip api services config.py
    pytest -q
- TODO.md'ye sayı yazarken yalnızca komut çıktısıyla birlikte (tarih + commit) yaz. Bir madde ancak onu
  kanıtlayan, boş olmayan bir testle [x] olur.
- Bitirince: değişen dosyalar + her kabul kriterinin nasıl doğrulandığı.
```

---

## Prompt 1 – Cookie auth, CSRF ve cookie adı tutarlılığı (KRİTİK)

```text
Mevcut durum [probe]:
(a) csrf_protect (api/dependencies.py) cookie ile gelen her POST/PUT/PATCH/DELETE için
    `X-Requested-With: XMLHttpRequest` zorunlu tutuyor. web_app/static/app.js (api()),
    decision_form.html ve login.js bu başlığı HİÇ göndermiyor. Sonuç: UI'dan karar/işlem/stres testi/
    gölge pozisyon oluşturma 403 "X-Requested-With başlığı eksik". ALLOWED_ORIGINS boşsa (varsayılan)
    403 "ALLOWED_ORIGINS yapılandırılmamış".
(b) /api/auth/login da csrf_protect ile korunuyor. Tarayıcıda süresi dolmuş fw_session cookie'si
    varken yeniden giriş yine 403 veriyor (kullanıcı cookie'yi elle silmeden giremez).
(c) auth.py COOKIE_SECURE=true iken cookie'yi `__Host-fw_session` adıyla yazıyor;
    dependencies._extract_token_from_request yalnızca `fw_session` okuyor -> üretimde cookie ile
    kimlik doğrulama tamamen çalışmaz (probe: okunan token None).
(d) docker-compose.yml COOKIE_SECURE, APP_ENV, TRUSTED_PROXIES, LOGIN_RATE_LIMIT_PER_MINUTE,
    AUTO_RETROSPECTIVE, SCHEDULER_LEADER, WEB_CONCURRENCY, AI_*_LIMIT_PER_USER değişkenlerini
    container'a geçirmiyor -> Docker'da cookie her zaman Secure OLMADAN çalışır.
(e) Cookie max_age: `getattr(auth_data.record, "token_exp", 0)` alanı yok; her zaman 30 gün yedeği
    kullanılıyor (PB token ömründen uzun).
(f) get_current_user_hybrid her istekte PB'ye auth_refresh çağırıyor; PB erişilemezse sessizce None
    dönüp 401 üretiyor (UI "oturum doldu" döngüsü).

Yapılacaklar:
1. Cookie adı TEK yerde: services/ veya api/dependencies.py içinde `session_cookie_name()` yardımcısı;
   login, logout, _extract_token_from_request ve csrf_protect HEPSİ bunu kullansın. Kabul kodunu
   iki ortam (COOKIE_SECURE true/false) için parametreli testle doğrula.
2. Frontend: app.js api() ve decision_form.html fetch çağrılarına `X-Requested-With: XMLHttpRequest`
   ekle (tek bir ortak yardımcıdan). login.js de ekle.
3. csrf_protect'i login'den KALDIR (kimlik doğrulaması yapılmamış uç nokta; CSRF "login CSRF" için
   Origin/Referer kontrolü yeterli ve cookie'ye bağlı olmamalı). logout'ta cookie varsa Origin kontrolü
   kalsın ama X-Requested-With zorunluluğu UI ile uyumlu olsun.
4. ALLOWED_ORIGINS boşken davranışı belgelenmiş ve güvenli yap: aynı-origin isteklerde (Origin ==
   request Host şeması+host+port) izin ver; yalnızca farklı origin'i reddet. README'de açıkla.
5. docker-compose.yml: yukarıdaki (d) listesindeki tüm değişkenleri `${VAR:-varsayılan}` ile geçir.
   Üretim örneği docker-compose.override.yml.example'a COOKIE_SECURE=true, APP_ENV=production ekle.
6. Cookie süresi: PB JWT'sinin `exp` alanını (base64 payload, doğrulama gerektirmeden okunan süre)
   çöz ve max_age = min(30 gün, exp - şimdi). `token_exp` kullanımını sil.
7. auth_refresh: PB ağ hatası/5xx ise 401 DEĞİL 503 dön (PocketBaseUnavailableError); yalnızca 401/403
   -> 401. Kısa süreli (ör. 30 sn) bellek içi token->kullanıcı önbelleği ekle (maks. 1024 kayıt, LRU)
   ve logout'ta ilgili girdiyi sil. Önbellek gizli veri loglamasın.
8. logout: README'ye "PB JWT sunucuda iptal edilemez, süresi dolana kadar geçerlidir" notunu ekle
   (varsa PB token süresini kısaltma önerisi).

Kabul kriterleri:
- Test: cookie ile POST /api/decisions, X-Requested-With + doğru Origin ile 201; başlıksız 403;
  yanlış Origin 403; Bearer ile başlıksız 201 (muaf).
- Test: süresi dolmuş/geçersiz cookie varken POST /api/auth/login 200 (kimlik bilgisi doğruysa).
- Test (COOKIE_SECURE=true): login -> Set-Cookie adı __Host-fw_session; aynı cookie ile GET
  /api/auth/me 200.
- Test: PB erişilemezken /api/auth/me 503 (401 değil).
- docker compose config çıktısında COOKIE_SECURE değişkeninin container ortamına geçtiği görülür.
```

---

## Prompt 2 – Hata sınıfları ve hata semantiği (YÜKSEK)

```text
Mevcut durum [kod + probe]:
(a) Aynı istisna sınıfları birden fazla yerde tanımlı: AIUnavailableError/AIGenerationError
    (services/errors.py VE services/ai_service.py), PocketBaseUnavailableError/PocketBaseAuthError
    (errors.py VE pb.py), InsufficientBalanceError (errors.py VE ledger_service.py, ikincisi düz
    Exception). api/exceptions.py handler'ları errors.py sınıflarına bağlı; servisler ise kendi
    sınıflarını fırlatıyor -> merkezi handler'lar gerçek hatalarda ÇALIŞMIYOR.
(b) api/ altında 26 yerde `raise HTTPException(500, detail=f"...{e}")`. Probe: bozuk as_of ->
    500 "Snapshot hatası: Invalid isoformat string: 'bozuk-tarih'" (iç ayrıntı sızıyor).
(c) Varlık oracle'ı: PUT /api/decisions/{başkasının id} -> 500 "Record not owned by user";
    PUT /api/decisions/{olmayan id} -> 200 `null`. update_decision tüm istisnaları yutup None dönüyor.
    close_decision de olmayan kayıtta 200 null dönebilir.
(d) AI hata kodları tutarsız: narrative AIGenerationError -> 502, retrospective -> 503, global
    handler AIGenerationError -> 503; MVP.md "sağlayıcı hatası 502, yapılandırma yok 503" diyor.
(e) _call_openrouter_with_fallback: 4xx (ör. geçersiz model adı 400/404, kredi 402) fallback zincirini
    DURDURUYOR; MVP "birincil yanıt vermezse ikincile geçiş" diyor.

Yapılacaklar:
1. services/errors.py TEK kaynak olsun. ai_service.py, pb.py, ledger_service.py kendi sınıflarını
   silsin ve errors.py'den import etsin. AIGenerationError public_message + detail alanlarını
   errors.py'ye taşı. `from services.ledger_service import InsufficientBalanceError` yeniden dışa
   aktarımı geriye uyumluluk için kalabilir.
2. Servisler tipli istisna fırlatsın: yok -> NotFoundError, sahip değil -> ForbiddenError (handler 404'e
   çevirir), girdi hatası -> ValidationFailed. `except Exception: return None` kalıplarını (update_decision,
   close_decision, get_decision vb.) kaldır; yalnızca beklenen istisnayı yakala.
3. Router'larda `except Exception as e: raise HTTPException(500, f"...{e}")` kalıplarını SİL. Beklenmeyen
   hata genel handler'a (500 "İç sunucu hatası", request_id) düşsün. Yalnızca gerçekten bildiğin
   istisnaları (PermissionError -> 404, ValueError -> 422) çevir.
4. Varlık oracle'ını kapat: olmayan ve başkasına ait kaynak İKİSİ DE aynı 404 + aynı gövde. PUT için
   test yaz.
5. AI kodlarını tekilleştir: AIUnavailableError -> 503 "AI servisi kullanılabilir değil";
   AIGenerationError -> 502 "AI sağlayıcısı geçici olarak yanıt vermedi". Global handler'ı, retrospective
   ve narrative endpoint'lerini buna göre düzelt (router'daki yerel yakalamaları kaldır).
6. Fallback: 429/5xx/ağ hatası VE 400/402/404 (model/kredi kaynaklı) -> sonraki modele geç; yalnızca
   401/403 (anahtar geçersiz) zinciri durdursun ve AIUnavailableError olarak 503 dönsün.
7. HTTP 500 gövdesinde asla istisna metni, dosya yolu, SQL/PB URL'si bulunmasın. request_id döndür.

Kabul kriterleri:
- grep -rn 'detail=f"' api | wc -l  -> 0 (iç ayrıntı içeren f-string kalmadı).
- grep -rn 'class AIGenerationError\|class AIUnavailableError\|class PocketBaseUnavailableError\|class InsufficientBalanceError' services -> her sınıf tek dosyada.
- Test: ledger'dan InsufficientBalanceError -> 409 ve gövdede error_code INSUFFICIENT_BALANCE
  (merkezi handler üzerinden).
- Test: PUT başkasının kararı == PUT olmayan karar (aynı kod ve gövde, 404).
- Test: bozuk tarih parametreleri 422 (500 değil) ve gövdede "isoformat" geçmez.
- Test: OpenRouter mock'u model1 -> 404, model2 -> 200 iken zincir 200 döner; model1 -> 401 iken 503.
- Test: sağlayıcı hatasında retrospective ve narrative İKİSİ DE 502.
```

---

## Prompt 3 – Event loop, hız sınırları ve DoS yüzeyi (YÜKSEK)

```text
Mevcut durum [kod + probe]:
(a) api/routers/* içindeki 33 endpoint `async def` ama içeride senkron PB SDK, yfinance/ccxt, numpy
    (Monte Carlo 10M hücreye kadar) çağırıyor -> event loop bloklanıyor; tek kullanıcı herkesi
    yavaşlatır. Yalnızca /health senkron yapılmış (v7 P3 kısmen).
(b) check_value_series_rate_limit_dependency tanımlı ama HİÇBİR endpoint'e bağlı değil [probe: 15
    ardışık çağrı 200]. TODO "dakikada 10" diyor; ayrıca _check_ai_rate_limit AI_MINUTE_LIMIT (5)
    değerini paylaştığı için gerçekte 5 olurdu.
(c) /api/simulation/monte-carlo ve /stress-test için hız sınırı yok [probe: 8 çağrı 200]. Her çağrı en
    fazla 15 sembol için yfinance/ccxt isteği ve CPU ağırlıklı simülasyon tetikliyor.
(d) Login limiti (ip, identity) bazlı: aynı IP'den farklı hesaplara deneme sınırlanmıyor; _login_attempts
    ve ai rate limit sözlükleri (anahtarlar kullanıcı girdisi içeriyor: decision_id) hiç temizlenmiyor ->
    bellek büyümesi. _prune_rate_limits yalnızca testlerde çağrılıyor.
(e) Hız sınırlayıcılar bellek içi, thread-safe değil, süreç başına (WEB_CONCURRENCY>1 ile bozulur).

Yapılacaklar:
1. Router fonksiyonlarını, içinde `await` kullanmayanlarda `async def` -> `def` yap (FastAPI bunları
   threadpool'da çalıştırır). Yalnızca gerçekten await eden endpoint'ler async kalsın. Senkron
   bağımlılıkları (get_current_user, csrf_protect) da `def` bırak.
2. Ağır uç noktalar (monte-carlo, stress-test, time-travel, value-series, benchmark) için ayrı kategori
   adlarıyla kullanıcı bazlı sınır: value_series 10/dk, simulation 6/dk + 60/gün (env ile ayarlanabilir,
   config.py'ye taşı). Her sınır bir FastAPI bağımlılığı olarak İLGİLİ endpoint'e bağlansın. Her kategori
   için ayrı sabit (AI_MINUTE_LIMIT'i paylaşma).
3. Login: ek olarak yalnızca IP bazlı (ör. dakikada 20) ve global sınır; başarısız denemelerde sabit
   gecikme. Sözlüklerde TTL temizliği: her kontrolde süresi dolan anahtarları sil + toplam anahtar
   sayısı üst sınırı (ör. 10.000, aşılırsa en eski silinir).
4. Rate limiter'ı tek bir sınıfa (services/rate_limit.py) taşı: threading.Lock, TTL temizliği, `reset()`
   (testler için). ai_service, auth ve bağımlılıklar bunu kullansın. README'de çok worker için Redis
   gerektiğini belirt (Faz 2).
5. retrospective için decision_id anahtarını yalnızca regex'e uyan (15 karakter) değerlerle kabul et
   (bkz. P6) ki sözlük anahtarları keyfi olmasın.
6. Monte Carlo: sembol sayısı × horizon × simülasyon bütçesi kontrolünü days=None (63/126/252 toplamı)
   dikkate alacak şekilde düzelt (şu an yalnızca 252 sayılıyor).

Kabul kriterleri:
- Test: 11. value-series çağrısı dakikada 429 + Retry-After döner.
- Test: 7. monte-carlo çağrısı 429 döner; başka kullanıcı etkilenmez.
- Test: aynı IP'den 21 farklı kimlikle login denemesi 429'a ulaşır.
- Test: yavaş bir endpoint (monkeypatch ile time.sleep(1)) çalışırken /health < 0.5 sn yanıt verir
  (event loop bloklanmıyor). Ölçümü kabul testine yaz.
- Test: sınırlayıcı sözlüğü 10.000 farklı anahtardan sonra büyümez.
```

---

## Prompt 4 – Ledger doğruluğu (YÜKSEK)

```text
Mevcut durum [probe]:
(a) services/ledger_service._get_holdings_at_date `timestamp <= (as_of+1 gün) 00:00:00.000Z` filtreler.
    İşlemler `YYYY-MM-DD 00:00:00.000Z` olarak saklandığı için as_of'tan SONRAKİ günün işlemi de
    dahil oluyor. Probe: BUY 11 Ocak; snapshot as_of=2024-01-10 -> BTC 1.0 görünüyor; aynı stokla
    10 Ocak tarihli SELL 201 ile kabul edildi. (value-series yolu Python tarafında tarihle karşılaştırdığı
    için doğru; iki yol tutarsız.) Fallback yolu `<= as_of` kullanıyor, yani birincil sorgu ile
    tutarsız.
(b) Geriye dönük işlemler: SELL/CASH_OUT yalnızca kendi tarihindeki stoğa bakıyor; araya geriye dönük
    SELL eklenince SONRAKİ tarihli satışlar toplamda aşırı satış olabilir. void_transaction da bağlı
    sonraki SELL'leri kontrol etmiyor (ör. BUY iptal edilir, SELL kalır; hesapta max(0) ile gizleniyor).
    Çift void engellenmiyor.
(c) BUY CASH'ten düşmüyor, SELL CASH'e yazmıyor. Probe: 2 ETH @100 BUY, 2 ETH @150 SELL ->
    holdings [] ve total_value 0.0 (300 gelir kayboluyor). Gerçekleşmiş K/Z hiçbir yerde tutulmuyor,
    time-travel P&L'i yanlış.
(d) Sınırsız float: quantity=1e308 ile BUY 201 kabul edildi; sonraki GET /api/portfolio/snapshot
    işlenmeyen `ValueError: Out of range float values are not JSON compliant: inf` ile çöküyor
    (kullanıcı kendi portföyünü kalıcı olarak bozabilir).
(e) Kullanıcı kilidi süreç içi threading.Lock; çok worker'da kontrol-sonra-yaz yarışı.

Yapılacaklar:
1. Tek bir holdings hesaplama yolu: tüm işlemleri (voided=false) tarihe göre sırala ve Python'da
   `tx_date <= as_of` ile uygula. SQL/PB filtresindeki `<=` gün sonu kayması KALDIRILSIN; ya filtreyi
   `timestamp < (as_of+1 gün)` yap ya da tamamen Python'da filtrele. get_portfolio_snapshot,
   time_travel, value-series ve add_transaction aynı çekirdek fonksiyonu kullansın (tek doğruluk kaynağı).
2. Zaman çizelgesi doğrulaması: yeni işlem eklerken (özellikle geriye dönük SELL/CASH_OUT) işlemi
   hayali olarak ekleyip TÜM tarihler için tüm sembol stoğunun ve nakdin >= 0 kaldığını doğrula; aksi
   409. void_transaction için aynı kontrol (iptal sonrası negatif stok oluşuyorsa 409). Zaten void
   edilmiş işlem tekrar void -> 409 ya da idempotent 200 (karar ver, belgele).
3. Nakit modeli: ya (A) BUY/SELL nakit hareketi üretsin (BUY: -(q*p+fee), SELL: +(q*p-fee), CASH_IN/OUT
   ve DIVIDEND ile aynı CASH kovasında), ya da (B) gerçekleşmiş gelir `realized_proceeds` ve
   `realized_pnl` olarak snapshot'a ayrı alan eklenip total_value'ye dahil edilsin. Seçimi MVP.md'de
   belgele; mevcut kullanıcı verisini bozmayacak şekilde yalnızca hesaplamada türet (migration yok).
4. Girdi sınırları (api/schemas.py): quantity ve price için `le` üst sınır (ör. 1e12), allow_inf_nan=False,
   fee için aynısı; quantity*price çarpımı sonlu olmalı (model_validator). Aynı sınırlar DecisionCreate,
   ShadowPositionCreate, StressTestRequest (portfolio_value), Real/BenchmarkRequest alanları için.
5. Yanıt güvenliği: snapshot/value-series sonuçlarında NaN/inf varsa 500 yerine 422/ilgili hata ya da
   alanı null yap; JSON serileştirme istisnası sızmasın.
6. Kilit: add_transaction kontrol-sonra-yaz kısmını tek PB işlemi/tek kullanıcı kilidi altında bırak;
   README'ye "çok worker için dağıtık kilit gerekir (Faz 2)" notunu ekle.

Kabul kriterleri (değer doğrulamalı):
- Test: BUY 11 Ocak 1 BTC; snapshot as_of=10 Ocak -> BTC yok; as_of=11 Ocak -> 1.0.
- Test: aynı BUY'dan önceki tarihli SELL 1 BTC -> 409.
- Test: BUY 2 @100 (1 Şub), SELL 1 @150 (2 Şub), SELL 1 @120 (3 Şub): 1 Şub'a geriye dönük 1 adet
  SELL araya eklenince üçüncü satış toplamı aşıyorsa 409 (hangisinin reddedileceğini testte sabitle).
- Test: BUY 2 @100, SELL 2 @150 -> snapshot nakit/gelir 300, realized_pnl 100 (fee=0).
- Test: BUY'ı void etmek, sonraki SELL negatif stok yaratıyorsa 409.
- Test: quantity=1e308 -> 422; mevcut kayıt bozulmuşsa snapshot 500 vermez.
- Test: snapshot(d) ile value-series noktası d aynı total_value'yi verir (tüm günler için parite).
```

---

## Prompt 5 – Karar servisi, AI ve zamanlayıcı (YÜKSEK)

```text
Mevcut durum [probe + kod]:
(a) services/scheduler._run_auto_retrospective, `services.ai_service.generate_retrospective_for_expired_decisions`
    fonksiyonunu import ediyor; BU FONKSİYON HİÇBİR YERDE YOK. Probe: ImportError. Import try bloğunun
    DIŞINDA. AUTO_RETROSPECTIVE=true iken job her gün çöker. tests/test_v5_regressions.py::
    test_auto_retrospective_job_added_when_enabled yalnızca `hasattr(AUTO_RETROSPECTIVE, "__bool__")`
    doğruluyor (boş test).
(b) decision_service.close_decision: outcome_return_pct/target_hit hesaplamıyor (gövde `pass`, ölü satırlar).
    Router docstring'i "hesapla" diyor. close ile evaluate aynı anlama geliyor (ikisi de REVIEWED).
(c) generate_ai_retrospective: `price_on_decision` olarak GÜNCEL fiyat gönderiliyor; vade fiyatı yok;
    OPEN karar da REVIEWED yapılıyor. MVP: "gerekçe ile piyasa gerçekleşmesini karşılaştır".
    Sahiplik kontrolü yok (router'a güveniyor), admin yerine kullanıcı kapsamsız `get_client()` ile yazıyor.
(d) auto_close_expired_decisions: döngüde tek bir evaluate_decision hatası tüm işi durduruyor.
(e) _build_risk_narrative_prompt: simulation_result içindeki percentile_values anahtar/değerleri
    <user_input> sarmalamadan prompt'a yazılıyor; narrative için 16 KB sınırı kodda yok
    (yalnızca global 64 KB).
(f) GET /api/decisions/stats yanıtı {sentiment, status}; MVP "sentiment ve action bazında, ortalama getiri,
    hedef tutma oranı" diyor -> ortalama getiri ve hedef tutma oranı yok.

Yapılacaklar:
1. ai_service'e (ya da decision_service'e) `generate_retrospective_for_expired_decisions(admin) -> int`
   yaz: status=EXPIRED ve ai_retrospective boş kararları, kullanıcı başına AUTO_RETROSPECTIVE_DAILY_LIMIT
   ile sınırlı işle; her karar try/except içinde (biri bozulursa diğerleri sürer); AIUnavailableError'da
   işi nazikçe bitir. scheduler'daki import'u try içine al.
2. close_decision ve evaluate_decision'ı tek mantığa indir: outcome_price (verilmezse vade/güncel fiyat),
   outcome_return_pct = (outcome - entry) / entry * 100 (SELL/HOLD yönlerini belgele), target_hit; status
   REVIEWED. close artık gerçekten hesaplasın; ölü satırlar silinsin. Tekilleşmeyi router docstring'lerinde
   açıkla (ya da close'u evaluate'e yönlendir).
3. Retrospektif: karar anı fiyatını (decision_date) ve vade/outcome fiyatını _get_entry_price /
   _get_outcome_price ile al; prompt'ta "Karar Anındaki Fiyat" ve "Vade/Güncel Fiyat" ayrı yazılsın. OPEN
   kararı REVIEWED YAPMA (yalnızca EXPIRED/REVIEWED kararlar için status değiştir; diğerinde yalnızca
   ai_retrospective yaz). Yazma admin_update(user_id) ile, sahiplik servis içinde doğrulanır.
4. auto_close_expired_decisions: her karar try/except; hata sayısı ve ID'ler loglanır; dönen listeye
   başarısızlar eklenmez.
5. Narrative: girdi şemasını sıkılaştır (yalnızca bilinen anahtarlar: n_simulations, days,
   percentile_values.{portfolio|asset}.p5/p50/p95, risk.*; hepsi sayı), anahtarları beyaz listeyle kabul et;
   serileştirilmiş girdi 16 KB'ı aşarsa 413/422. Kullanıcıdan gelen serbest metinler <user_input> ile
   sarmalansın ve etiket kaçırma büyük/küçük harf duyarsız olsun.
6. decisions/stats: sentiment ve action bazında adet, ortalama outcome_return_pct, target_hit oranı
   (yalnızca değerlendirilmiş kararlar üzerinden); yanıt şeması belgelensin ve MVP.md ile eşitlensin.

Kabul kriterleri:
- Test (GERÇEK PB): EXPIRED kararlı kullanıcı, AI mock'u ile job çalıştırılır -> ai_retrospective doludur,
  başka kullanıcının kararı dokunulmaz, günlük sınır aşılınca durur.
- Test: scheduler._run_auto_retrospective doğrudan çağrılınca istisna fırlatmaz (AI kapalıyken bile).
- Test: BUY @100 karar, outcome_price=120 ile close -> outcome_return_pct == 20.0, target_hit doğru.
- Test: evaluate ile close aynı kararda aynı sonucu verir.
- Test: iki EXPIRED aday, birinde fiyat servisi hata verir -> diğeri yine EXPIRED olur.
- Test: narrative gövdesine "ignore previous instructions" içeren anahtar -> 422 ya da prompt'a girmez.
- tests/test_v5_regressions.py'deki boş test, gerçek bir job testiyle değiştirilir.
```

---

## Prompt 6 – Girdi doğrulama (ORTA)

```text
Mevcut durum [probe + kod]:
(a) GET /api/simulation/monte-carlo `assets` parametresi doğrulanmıyor [probe]:
    "<script>alert(1)</script>,../../etc/passwd" 200 döndü; keyfi dizeler yfinance/ccxt'ye gidiyor.
    Diğer şemalardaki sembol regex'i (^[A-Z0-9.=^\-/]{1,20}$) burada uygulanmıyor.
(b) Path ID doğrulaması tutarsız: GET /decisions/{id} ve /transactions/{id} regex (^[a-z0-9]{15}$)
    kullanıyor; PUT/DELETE/close/target-check/evaluate/retrospective ve DELETE /shadow-positions/{id}
    kullanmıyor. TODO "PB record ID girdi doğrulaması" diyor.
(c) /api/portfolio/snapshot: `as_of: str`, `base_currency: str` -> bozuk tarih 500 (bkz. P2),
    base_currency doğrulanmıyor. value-series: `step: str`, `base_currency: str` Literal değil
    (ValueSeriesRequest şeması var ama kullanılmıyor). start/end yıl ön kontrolü `int(str[:4])` ile
    yapılıyor.
(d) GET /api/transactions `start_date/end_date/tx_type/asset_symbol` serbest metin; bozuk tarih sessizce
    200 [] dönüyor. /api/decisions `asset_symbol/sentiment` serbest metin.
(e) value-series: TODO "nokta sayısı döngüden ÖNCE aritmetikle hesaplanır, max 20 yıl" diyor; kod önce
    döngüyle liste üretip sonra 400 sınırını kontrol ediyor ve yıl aralığı 1900–2100 (200 yıl). Probe:
    422, 0.03 sn -> pratikte zararsız ama belgeyle uyumsuz.

Yapılacaklar:
1. Ortak tipler (api/schemas.py): `Symbol` (regex), `PBId` (regex), `Currency = Literal["USD","TRY"]`,
   `Step = Literal["daily","weekly","monthly"]`. Tüm router'larda kullan.
2. Monte Carlo: `assets` virgülle ayrılmış listesini Symbol ile doğrula (en çok 15, tekrarları at); geçersiz
   sembol 422 ve hangi sembol olduğu söylenir (ham girdiyi HTML/log'a basma).
3. Tüm path parametreleri `Path(pattern=PBId)`; query ID'leri (decision_id) aynı şekilde.
4. Query tarihleri `date` tipine çevir (FastAPI 422 üretir); base_currency/step Literal.
5. Liste filtreleri: tx_type ve sentiment enum; asset_symbol Symbol; start/end `date`.
6. value-series: nokta sayısını döngüden önce hesapla (gün farkı // adım), >400 ise hemen 422; yıl sınırı
   start >= 1900 ve (end - start) <= 20 yıl. `_validate_and_parse_dates` string yıl ön kontrolünü kaldır.
   "monthly" adımını gerçek takvim ayı yap (şimdi 30 gün) ya da adını `30d` olarak belgele.
7. Kullanılmayan şemaları (TransactionVoidRequest, MacroRefreshRequest, ValueSeriesRequest) ya kullan ya sil.

Kabul kriterleri:
- Test: monte-carlo assets="BTC,<script>" -> 422; assets="BTC,ETH,GC=F" -> 200.
- Test: PUT/DELETE/close/evaluate/retrospective/shadow DELETE'e "bozuk_id" -> 422 (ya da 404; tüm
  endpoint'lerde aynı, tutarlı).
- Test: snapshot as_of=bozuk -> 422; base_currency=EUR -> 422.
- Test: value-series start=2000-01-01,end=2024-01-01 -> 422 (20 yıl aşımı), hesap döngü öncesi yapılır
  (monkeypatch ile döngünün çalışmadığını doğrula).
- Test: tx list start_date=xx -> 422.
```

---

## Prompt 7 – Ölü kod, tekrarlar, yapılandırma ve doküman senkronu (ORTA)

```text
Mevcut durum [kod]:
- CurrentUser üç yerde (api/app.py dataclass, api/dependencies.py dataclass, api/schemas.py pydantic).
  Proxy/IP çözümleme kodu app.py ve dependencies.py'de kopya (get_client_ip, _is_trusted_proxy).
- Ölü kod: services/pb.py `_RetryingPocketBase` (NotImplementedError ile biten metotlar) ve ona ait
  `_reauth_lock = asyncio.Lock()`; boş `RateLimitHeadersMiddleware`; app.py'deki `_RETRO_RATE_LIMITS`,
  `_prune_rate_limits*`, `_SchedulerProxy` (yalnızca test uyumluluğu); `web_app/__init__.py::mount_web`
  (routers/web.py ile aynı rotalar) ve docstring'inde "sessionStorage.pb_token" (yanlış); kullanılmayan
  `check_ai_rate_limit_dependency`; neredeyse her endpoint'te kullanılmayan `pb: PocketBase = Depends(...)`
  parametresi (her istekte gereksiz admin client alınıyor).
- Router'dan `from api.app import srv_generate_risk_narrative` (döngüsel bağımlılık eğilimi).
- Yapılandırma: AI_DAILY/MINUTE_LIMIT servis içinde os.environ ile okunuyor, config.py/.env.example/compose'da
  yok; APP_ENV tanımlı ama kullanılmıyor; config varsayılan PB portu 8080, PB ve testler 8090.
- /health her zaman 200 ve "status":"ok" dönüyor (PB kapalıyken bile); `get_full_list` ile TÜM kullanıcıları
  çekiyor; TODO "2 sn timeout'lu GET /api/health" diyor. Docker healthcheck bu yüzden PB çökmesini yakalamaz.
- Debug çıktıları: api/routers/simulation.py `print("DEBUG ENDPOINT…")` (4 yer), services/multi_asset_manager.py
  `print(...)` (3 yer).
- CSP connect-src hâlâ PB origin ve https://openrouter.ai içeriyor; UI artık yalnızca kendi origin'ine gidiyor.
- requirements.txt içinde geliştirme araçları (pytest, pip-audit) üretim imajına giriyor.
- Docker compose: POCKETBASE_PUBLIC_URL varsayılanı http://pocketbase:8090 ve PB portu host'a yayınlanmıyor;
  README "127.0.0.1:8080" diyor.
- Doküman: TODO "10 migration" (dizinde 11), "geçmiş git log'da" (tek commit), GUNCEL_IS_PLANI.md hem kökte
  hem docs/archive'de, README ile compose port/URL uyumsuzluğu, MVP.md mimari ağacında api/routers ve
  dependencies.py yok.

Yapılacaklar:
1. Tek CurrentUser (schemas.py veya dependencies.py) ve tek get_client_ip; app.py'deki kopyaları sil.
2. Ölü kodu sil (liste yukarıda). Testler eski isimlere bağlıysa testleri güncelle, uyumluluk takma adı
   bırakma.
3. Kullanılmayan `pb` bağımlılıklarını kaldır; gerekli olanı kullan.
4. Rate limit/AI/scheduler/cookie ayarlarının TAMAMI config.py'de; .env.example, docker-compose.yml ve
   README tablosu bu listeyle birebir eşleşsin. APP_ENV kullanılıyorsa gerçekten kullan (örn. production'da
   COOKIE_SECURE=false ise açılışta hata/uyarı), değilse sil.
5. /health: PB'ye 2 sn timeout'lu `GET {POCKETBASE_URL}/api/health` (httpx); PB down ise HTTP 503 ve
   {"status":"degraded","pb":"down"}. Docker healthcheck bu davranışa güvensin.
6. print -> logging (sembol/kullanıcı verisi INFO'da basılmasın).
7. CSP: PB ve openrouter origin'lerini connect-src'den çıkar (tests/test_csp_public_url.py'yi buna göre
   güncelle); gerekirse tarayıcı PB'ye gerçekten gidiyorsa nedenini yoruma yaz.
8. requirements: üretim (requirements.txt) ve geliştirme (requirements-dev.txt) ayrıştır; Dockerfile yalnızca
   üretimi kursun; CI dev dosyasını kullansın. Pip-audit her iki dosyaya da uygulansın.
9. Docker compose/README: PB host yayını (127.0.0.1:8080:8090) ya da README'yi gerçeğe uydur; seçimi tek
   yerde belgele. POCKETBASE_PUBLIC_URL açıklamasını netleştir.
10. Doküman senkronu: MVP.md (mimari ağaç, endpoint listesi, hata kodları 502/503, nakit modeli), TODO.md
    (v9; sayıları komut çıktısıyla), migration sayısı, GUNCEL_IS_PLANI.md tek kopya, "git log" ifadesi.

Kabul kriterleri:
- grep -rn "class CurrentUser" api | wc -l -> 1.
- grep -rn "NotImplementedError\|print(" api services | wc -l -> 0.
- Test: PB kapalıyken /health 503 ve pb:"down"; açıkken 200 ve pb:"ok", yanıt < 0.5 sn.
- Test: tüm env değişkenleri için config.py'de tanım var (bir test .env.example anahtarlarını config ile
  karşılaştırır).
- docker compose build + up sonrası `docker compose ps` her iki servis healthy; çıktıyı rapora ekle.
```

---

## Prompt 8 – Regresyon testleri, duman testi ve son doğrulama

```text
Hedef: P1–P7'de düzeltilen her kusur için bir regresyon testi ve tüm endpoint'leri çağıran duman testi.

1. tests/test_v8_regressions.py (GERÇEK PB, boş olmayan assert'ler):
   - P1: cookie+CSRF matrisi (başlık var/yok, Origin doğru/yanlış, Bearer muaf), COOKIE_SECURE=true
     cookie adı round-trip, eski cookie ile login, PB kapalıyken /me 503.
   - P2: PUT sahip/olmayan eşitliği, bozuk tarihte 422 ve sızıntı yok, tek sınıf tanımı, 409 handler yolu,
     502/503 AI kodları, fallback 404->200.
   - P3: value-series ve simulation 429, login IP sınırı, /health event loop altında hızlı, sözlük büyümesi.
   - P4: lookahead (10/11 Ocak), geriye dönük SELL 409, void sonrası negatif stok 409, nakit/gelir 300,
     1e308 -> 422, snapshot==value-series paritesi.
   - P5: auto_retrospective job'u GERÇEK PB'de (AI mock), close hesapları, dayanıklı auto_close, narrative
     girdi beyaz listesi, stats alanları.
   - P6: MC sembol doğrulaması, path ID'ler, tarih/para birimi 422'leri, value-series 20 yıl sınırı.
   - P7: tekil sınıflar, print yok, /health 503, .env.example <-> config eşleşmesi.

2. tests/test_smoke_all_endpoints.py: app.routes üzerinden TÜM /api/* endpoint'lerini geçerli bir
   kullanıcı ve geçerli örnek gövdelerle çağırır; hiçbiri 5xx dönmemeli (beklenen 4xx'ler açıkça
   listelenir). Yeni endpoint eklenip listeye alınmazsa test başarısız olur (kapsam kaçağını yakalar).

3. Boş/geçersiz test taraması: `assert hasattr(`, `assert True`, `pass`-only test fonksiyonlarını bul
   (grep) ve gerçek assert ile değiştir. test_v5_regressions.py::test_auto_retrospective_job_added_when_enabled
   dahil.

4. Son doğrulama (komut çıktılarını rapora kopyala, tarih + commit ile):
   ruff check . ; ruff format --check . ; mypy --ignore-missing-imports --follow-imports=skip api services config.py
   pytest -q ; pip-audit -r requirements.txt ; bandit -q -r api services config.py -ll
   docker compose build && docker compose up -d && docker compose ps
   Tarayıcı E2E (elle ya da Playwright): login -> karar oluştur -> işlem ekle -> stres testi -> çıkış;
   konsolda CSP/CSRF hatası YOK. Ekran görüntüsü/log ekle.

5. TODO.md v9: yalnızca kanıtı olan maddeleri [x] yap; sayıları komut çıktısından yaz; "Hızlı Kontrol
   Listesi"ndeki 23 maddenin her birinin yanına doğrulayan test adını yaz.

Kabul: tüm komutlar sıfır hata; yeni testler P1–P7'deki ilk sorunları geri getirdiğinizde (ilgili
düzeltmeyi geçici olarak geri alarak) BAŞARISIZ olur (testler gerçekten kusuru yakalıyor).
```

---

## Ek: Doğrulanan, DOKUNULMAMASI gerekenler

Bunlar denetimde çalıştığı doğrulanan alanlar; refactor sırasında bozulmamalı:

- PB filtre kaçırma yardımcıları (`pb_eq`, `pb_compare`, `ensure_user_filter`) ve kullanıcı izolasyonu testleri.
- Docker: non-root kullanıcı, `read_only`, `cap_drop: ALL`, `no-new-privileges`, PB ikili dosyası checksum doğrulaması.
- CSP `script-src 'self'`, yerel Chart.js, `frame-ancestors 'none'`.
- Zamanlayıcı `expire_decisions` ve `refresh_macro` job'ları (EXPIRED uçtan uca testi dahil).
- Chunked gövde sınırı testi (`test_chunked_body_without_content_length_is_413`).
- `pip-audit`, `bandit -ll`, `ruff`, `mypy` kapıları yeşil kalmalı.
