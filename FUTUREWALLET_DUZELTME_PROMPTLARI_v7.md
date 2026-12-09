# FutureWallet – Düzeltme Promptları v7 (router refactor sonrası)

Dayanak: repo `ertugerata/futureWallet_new`, commit **`95ff71d`** (2026-12-08); MVP.md ve TODO.md.
Not: Repoda kök dizinde bu denetimden bağımsız, sizin yazdığınız `futurewallet_duzeltme_promptlar_v6.md` var. Karışmaması için bu dosya **v7** olarak adlandırıldı; v5'in yerine geçer.

## A. Durum özeti

`app.py`'nin router'lara bölünmesi (`api/routers/*`, `api/dependencies.py`, `api/schemas.py`) sırasında çok sayıda endpoint bozulmuş ve daha önce kapanan güvenlik maddelerinden bazıları geri gelmiş. Kalite kapıları yeşil (`ruff`, `ruff format`, `mypy`, import), 159 testten 153'ü geçiyor, ama testler bozulan yolları kapsamıyor.

Kanıt işaretleri: **[probe]** gerçek PocketBase 0.40.6'ya karşı çalıştırıldı. **[ölçüm]** komut çalıştırıldı. **[kod]** kod okuması.

| # | Konu | Seviye | Kanıt |
|---|------|--------|-------|
| 1 | Giriş akışı bozuk + paylaşılan admin client kirleniyor | Kritik | probe |
| 2 | Router ↔ servis imza uyumsuzlukları, `/evaluate` kayıp, frontend gövde uyumsuzluğu | Kritik | probe |
| 3 | `async def` handler'larda bloklayan çağrılar (event loop) | Yüksek | ölçüm |
| 4 | İç hata sızıntısı geri geldi (27 yer), 404 maskeleme, `PermissionError` 500 | Yüksek | kod + probe |
| 5 | Cookie ile auth var, CSRF koruması uygulanmıyor ve hatalı | Yüksek | probe |
| 6 | İstek gövdesi sınırı chunked ile atlatılıyor | Yüksek | ölçüm |
| 7 | Test/CI/doküman: yerel yola bağlı testler, bayat TODO, tekrar eden kod | Orta | ölçüm |
| 8 | Regresyon test dosyası ve son doğrulama | – | – |

Sıra bağımlılığa göre: P1 ve P2 bitmeden P3–P6'daki testler anlamlı sonuç vermez (admin client kirlenmesi diğer testleri de etkiler).

---

## Prompt 0 – Ortak kurallar (her promptun başına ekleyin)

```text
Proje: FutureWallet. Mimari: PocketBase v0.40.6 (DB + Auth) + FastAPI (hesaplama) + OpenRouter (LLM).
SDK: pocketbase==0.17.3 (SENKRON; get_list(page, per_page, query_params), update(id, body),
client.filter(raw, params)). Referanslar: MVP.md, TODO.md.

Kurallar:
- Yalnızca istenen kapsamı değiştir. Refactor sırasında servis imzalarını DEĞİŞTİRME; router'ı
  servise uydur ya da ikisini birlikte ve testle değiştir.
- Her router değişikliğinden sonra TÜM endpoint'leri çağıran duman testi (P8) çalışmalı: 5xx = hata.
- Testler DEĞER ve KONTRAT doğrulamalı olsun: HTTP kodu + beklenen alanlar + yan etkiler. "Geçen
  test = çalışan özellik" varsayımı bu repoda tekrar tekrar yanıltıcı çıktı.
- PB'ye dokunan her şeyi GERÇEK PocketBase'e karşı test et (conftest: pb_server, make_user,
  api_client, auth_headers). PB'yi mock'lama.
- Paylaşılan admin client'ı (services.pb.get_admin_client) ASLA kullanıcı kimlik bilgisiyle
  kullanma; kullanıcı girişi/doğrulaması için ayrı, geçici PocketBase örneği kullan.
- Sır/anahtar/parola/token'ı URL'ye, loga, hata gövdesine, JSON yanıtına (gerekmedikçe) yazma.
- Bitirince: değişen dosyalar + her kabul kriterinin nasıl doğrulandığı. TODO.md'de test sayısı
  gibi sayıları elle yazma; yalnızca komut çıktısıyla birlikte (tarih + commit) yaz.
```

---

## Prompt 1 – Giriş akışı ve admin client kirlenmesi (KRİTİK)

```text
Mevcut durum [probe]:
(a) web_app/static/login.js `POST /api/auth/login`'e JSON {identity, password} gönderiyor;
    api/routers/auth.py `login(email: str, password: str)` bu iki alanı QUERY parametresi
    bekliyor. JSON ile giriş HTTP 422 ("Field required" loc=query.email). Giriş ekranı çalışmıyor.
    Query ile çalıştığında parola URL'de taşınıyor (access log, tarayıcı geçmişi, proxy, Referer).
(b) login `pb: PocketBase = Depends(get_pb_admin)` ile PAYLAŞILAN admin singleton'ında
    `auth_with_password` çağırıyor. Başarılı girişten sonra get_admin_client().auth_store.token
    kullanıcının token'ına eşit oluyor; is_valid True olduğu için yeniden superuser girişi yapılmıyor.
    Sonuç: sonraki tüm admin yazmaları (POST /api/transactions vb.) 403 -> HTTP 500 ve yanıt
    gövdesinde iç PB adresi (URL: http://127.0.0.1:8090/api/collections/...). Herhangi bir kullanıcı
    girişi süreç yeniden başlayana kadar tüm yazma endpoint'lerini düşürür.
(c) Cookie: secure=True sabit (yorum "development için False" diyor), max_age 30 gün (PB token
    ömründen uzun), token ayrıca JSON gövdede dönüyor (HttpOnly'nin amacını zayıflatır),
    logout yalnızca cookie siliyor, giriş denemelerine hız sınırı yok.

Yapılacaklar:
1. Şema: `LoginRequest(identity: str, password: str)` (api/schemas.py; uzunluk sınırları). Endpoint
   gövdeyi JSON body olarak alsın; query'de parola kabul etmesin (parametre yoksa 422).
2. Kimlik doğrulama için YENİ, geçici bir istemci: services/pb.py içine
   `new_anonymous_client() -> PocketBase` (config.POCKETBASE_URL, her çağrıda yeni örnek,
   paylaşılan durum yok). login bu istemciyle `collection("users").auth_with_password(identity, pw)`
   çağırsın; get_pb_admin bağımlılığı login'den KALDIRILSIN.
3. get_admin_client sertleştirme: dönmeden önce auth_store.model'in superuser koleksiyonuna
   (_superusers) ait olduğunu doğrula; değilse yeniden superuser girişi yap. Bir birim testle,
   admin client'a kullanıcı token'ı yüklense bile bir sonraki get_admin_client() çağrısının
   superuser'a döndüğünü doğrula (savunma derinliği).
4. Cookie: ad `__Host-fw_session` (Secure + Path=/ + Domain yok), HttpOnly, SameSite=Strict;
   `COOKIE_SECURE` env'i (varsayılan true; yerel http geliştirme için false, bu durumda `__Host-`
   öneki kullanılmaz ve adı `fw_session` olur). Süre PB token süresiyle sınırlı
   (max_age = min(30 gün, token exp - şimdi)). JSON yanıtında token DÖNME (yalnızca user id/email);
   Bearer kullanan API istemcileri PB'den doğrudan token alır.
5. Giriş hız sınırı: (get_client_ip, identity) başına dakikada 5 deneme, aşılınca 429 +
   Retry-After; başarısız girişte her zaman aynı genel mesaj ("Geçersiz kimlik bilgileri") ve
   benzer yanıt süresi. Başarılı girişte sayaç sıfırlanır.
6. logout: aynı attribute'larla cookie sil; PB token'ının sunucuda iptal edilemediğini ve
   süresi dolana kadar geçerli olduğunu README'de belirt (gerekirse kısa token ömrü öner).
7. login.js: yanıtta hata varsa detail'i metin olarak göster (textContent), başarıda /web/'e git;
   fetch `credentials: 'same-origin'` korunur.

Kabul kriterleri (gerçek PB):
- JSON {identity,password} ile giriş 200; Set-Cookie HttpOnly ve SameSite=Strict içerir; yanıt
  gövdesinde "token" alanı yok.
- `POST /api/auth/login?email=..&password=..` (query) 422; parola hiçbir log satırında yok.
- Girişten SONRA get_admin_client().auth_store.token DEĞİŞMEMİŞ ve POST /api/transactions (admin
  yazma) 201 döner.
- Yanlış parola 401 genel mesaj; aynı (ip,identity) ile 6. deneme 429.
- Cookie ile GET /api/auth/me 200; cookie silinince 401.
```

---

## Prompt 2 – Router ↔ servis kontratı, `/evaluate`, frontend uyumu (KRİTİK)

```text
Mevcut durum [probe, 26 çağrılık tarama + ek probe'lar]:
- GET /api/transactions HER ZAMAN 500: "get_transactions() got an unexpected keyword argument
  'start_date'" (router start_date/end_date geçiriyor; services/ledger_service.get_transactions
  yalnızca user_id, asset_symbol, tx_type, limit kabul ediyor).
- GET /api/counterfactual 500: "what_if_scenario() got an unexpected keyword argument 'user_id'".
- POST /api/decisions/{id}/close 500 (sahibi için de): "close_decision() got an unexpected keyword
  argument 'outcome_price'".
- POST /api/decisions/{id}/target-check 500: "check_decision_target() got an unexpected keyword
  argument 'user_id'" (ayrıca metod GET'ten POST'a değişmiş).
- POST /api/decisions/{id}/evaluate endpoint'i KALDIRILMIŞ (api/ altında hiç yok); MVP/TODO'da var.
- close ve retrospective artık zorunlu JSON gövde istiyor (DecisionCloseRequest,
  DecisionRetrospectiveRequest boş sınıf); web_app/static/app.js bunları gövdesiz çağırıyor
  (`{ method: 'POST' }`) -> 422. decision_form.js/app.js ile OpenAPI yolları/metodları da
  doğrulanmamış.
- tests/test_pb_integration.py::test_transaction_crud_and_user_isolation başarısız (500).

Yapılacaklar:
1. Her router fonksiyonunu çağırdığı servis fonksiyonunun GERÇEK imzasıyla karşılaştır ve uyumsuzlukları
   gider. Tercih: servisi genişlet (kontrat router'ın isteğidir):
   - get_transactions(user_id, asset_symbol=None, tx_type=None, limit=None, start_date=None,
     end_date=None): timestamp filtresi client.filter ile parametrik; tarih doğrulaması Pydantic'te.
   - what_if_scenario ve check_decision_target kullanıcı sahipliği için user_id kabul etsin
     (karar başkasınındaysa PermissionError -> P4'te 404).
   - close_decision(decision_id, user_id, outcome_price=None): outcome_price verilirse karara yazılır.
2. POST /api/decisions/{id}/evaluate geri eklensin (sahiplik kontrollü; vade sonu fiyatıyla
   outcome_price/outcome_return_pct/target_hit yazar; v4 P13 kontratı).
3. close/retrospective gövdesini OPSİYONEL yap (`body: DecisionCloseRequest | None = None`;
   boş DecisionRetrospectiveRequest kaldırılsın) ve frontend ile uyumlu olsun; ya da frontend
   `body: '{}'` + Content-Type gönderecek şekilde güncellensin (tek yönü seç, ikisini birden değil).
4. target-check metodu: frontend ve router aynı metodu kullansın (öneri: GET, çünkü yan etkisiz).
5. Frontend ↔ OpenAPI kontrat testi (P8): web_app/static/*.js içindeki tüm `/api/...` çağrı
   yolları ve metodları app.openapi() içinde karşılığı olmalı.
6. Mevcut başarısız testi (test_transaction_crud_and_user_isolation) düzelt: GET /api/transactions
   çalıştıktan sonra beklenen davranış geçmeli.

Kabul kriterleri (gerçek PB):
- P8'deki "tüm endpoint duman testi": 26+ çağrının hiçbiri 5xx değil; transactions filtreleri
  (asset_symbol, tx_type, start_date/end_date) beklenen kayıtları döndürür (değer doğrulamalı).
- close, target-check, evaluate, retrospective sahibi için 200/uygun kod, başka kullanıcı için 404.
- Frontend'in çağırdığı her yol+metot OpenAPI'de var.
```

---

## Prompt 3 – Event loop bloklama (YÜKSEK)

```text
Mevcut durum [ölçüm]: router'larda 28 `async def` handler (auth 3, decisions 9, portfolio 6,
simulation 7, transactions 3 + bağımlılıklar `get_current_user`/`get_current_user_hybrid` async)
içinde senkron PB SDK, yfinance, ccxt çağrıları çalışıyor. 2 sn bloklayan bir handler sırasında
/health 2,03 sn'de yanıt verdi (beklenen ~0,2 sn). Tek yavaş istek tüm kullanıcıları dondurur.
Önceki turlarda handler'lar senkron `def` idi; refactor bunu geri almış.

Yapılacaklar:
1. Bloklayan iş yapan TÜM handler'ları ve bağımlılıkları `def` (senkron) yap; FastAPI bunları
   threadpool'da çalıştırır. `get_current_user_hybrid`/`get_current_user`/`get_optional_current_user`
   (auth_refresh senkron HTTP yapıyor) `def` olmalı. İstisna: gerçekten await içeren kod yoksa async
   bırakma.
2. /health: PB ping'ini threadpool'da (def) çalıştır ya da async httpx kullan; 2 sn timeout korunur.
3. Threadpool boyutu: AnyIO limiter'ı (varsayılan 40) belgeleyin; yavaş dış çağrılara timeout
   (PB istemcisi, yfinance, ccxt) ekle.
4. Lint kuralı: ruff ASYNC kurallarını (ASYNC1xx) etkinleştir; async def içinde senkron çağrıları
   yakalasın (mümkün olduğunca).

Kabul kriterleri:
- P8'deki event-loop testi: bir handler 2 sn bloklarken eş zamanlı /health < 0.8 sn.
- Router dosyalarında `async def` yalnızca await içeren fonksiyonlarda kalır (test: ast taraması).
```

---

## Prompt 4 – Hata semantiği ve iç hata sızıntısı (YÜKSEK)

```text
Mevcut durum:
- [kod] api/routers/* içinde 27 yerde `except Exception as e: raise HTTPException(500,
  detail=f"...: {e}")` (simulation 8, portfolio 6, decisions ~7, transactions 3 ...). İç istisna
  metni istemciye gider (ör. PB hatası gövdesinde "URL: http://127.0.0.1:8090/api/collections/...",
  "Record not owned by user").
- [probe] Başka kullanıcının kararına PUT -> HTTP 500 "Karar güncelleme hatası: Record not owned by
  user" (izolasyon korunuyor ama 404 olmalı).
- [kod] Global exception handler'lar (PermissionError, Exception, request_id) app.py'den
  kaldırılmış; yalnızca bir 404 handler var ve bu `/api/` altındaki TÜM 404'leri (kaynak
  bulunamadı dahil) "Endpoint bulunamadı"ya çeviriyor.
- [kod] v5 testi `test_no_str_e_in_http_exceptions` yalnızca api/app.py'ye baktığı için boş geçiyor.

Yapılacaklar:
1. services/errors.py (yeni): NotFoundError, ForbiddenError (-> 404), ValidationFailed (-> 422),
   ConflictError/InsufficientBalanceError (-> 409), UpstreamUnavailable (-> 503). Servisler bunları
   fırlatsın; PermissionError mevcut kullanımları ForbiddenError'a (veya alt sınıfa) bağlansın.
2. api/errors.py: tek yerde exception handler'lar: NotFound/Forbidden -> 404 "Kaynak bulunamadı";
   ValidationFailed -> 422 (güvenli, kullanıcıya yönelik mesaj); Conflict -> 409; PB ClientResponseError
   ve httpx hataları -> 503 "Veri servisi geçici olarak kullanılamıyor"; AIUnavailable 503;
   AIGeneration 502; diğer Exception -> 500 + genel mesaj + request_id (ayrıntı yalnızca log'da,
   `logger.exception`). GENEL ValueError/KeyError handler'ı EKLEME (kod hatalarını maskeler ve ham
   mesaj sızdırır).
3. Router'lardaki TÜM `try/except Exception -> HTTPException(500, f"...{e}")` bloklarını sil;
   hatalar global handler'lara aksın. Yalnızca beklenen, kullanıcıya yönelik durumlar için açık
   HTTPException (404/409/422) kalsın ve mesajları sabit metin olsun (istisna metni yok).
4. 404 handler'ı yalnızca route-bulunamadı durumunu değiştirsin: StarletteHTTPException handler'ında
   `exc.detail == "Not Found"` ise "Endpoint bulunamadı", değilse orijinal detail (kaynak bulunamadı)
   korunsun.
5. Testler: api/ altındaki tüm .py dosyalarını tarayan statik test (`{e}`/`str(e)` içeren HTTPException
   yok); servis RuntimeError("secret-internal") fırlatınca yanıt 500 + request_id ve gövdede metin yok;
   PB 403'ü (admin client'a yanlış token) 503 genel mesaj ve URL içermez; non-owner PUT/DELETE/close/
   retrospective/evaluate/target-check hepsi 404.

Kabul kriterleri:
- `grep -rn "str(e)\|{e}" api/ --include=*.py` HTTPException bağlamında sonuç vermez.
- Non-owner PUT 404 (500 değil); var olmayan karar GET 404 ve mesaj "Kaynak bulunamadı" (route
  bulunamadı ise "Endpoint bulunamadı").
- Yanıt gövdelerinde "127.0.0.1", "collections/", "Traceback", "Record not owned" ifadeleri yok.
```

---

## Prompt 5 – Cookie ile kimlik doğrulama ve CSRF (YÜKSEK)

```text
Mevcut durum:
- [kod] get_current_user artık Authorization Bearer YA DA `fw_session` cookie'sini kabul ediyor
  (tüm /api/* endpoint'lerinde).
- [probe] `verify_csrf_origin` (api/dependencies.py) HİÇBİR yerde kullanılmıyor: cookie'li POST
  yabancı Origin/Referer (https://evil.example) ile HTTP 201 aldı. Tek koruma SameSite=Strict.
- [kod] Fonksiyonun kendisi de hatalı: `referer.startswith(allowed.rstrip("/"))` yüzünden
  `http://localhost:8000.evil.example` geçer.

Karar: cookie desteği KALSIN (web UI HttpOnly cookie ile çalışsın) ve CSRF koruması uygulansın.
(Alternatif: cookie desteğini tamamen kaldırıp yalnızca Bearer bırakmak; o durumda P1'deki cookie
adımları da kaldırılır.)

Yapılacaklar:
1. `csrf_protect` bağımlılığı: yalnızca güvenli olmayan metodlarda (POST/PUT/PATCH/DELETE) VE kimlik
   cookie'den geliyorsa (Bearer yoksa) çalışsın. Kurallar:
   - Origin başlığı varsa `urllib.parse` ile (scheme, host, port) TAM eşleşme ile ALLOWED_ORIGINS'te
     olmalı; yoksa 403. `startswith` KULLANMA.
   - Origin yoksa Referer'ı parse et ve aynı tam eşleşme kuralını uygula.
   - Ek olarak özel bir başlık zorunlu: `X-Requested-With: XMLHttpRequest` (cross-origin için
     preflight gerektirir; CORS bunu izin vermez). Her ikisi de gerekli (savunma derinliği).
2. Bunu tüm yazma router'larına router düzeyinde `dependencies=[Depends(csrf_protect)]` olarak
   bağla (auth router'daki login dahil: login CSRF için aynı Origin kontrolü, logout için de).
3. Frontend: tek bir apiFetch yardımcısı tüm isteklere `X-Requested-With: XMLHttpRequest` ekler.
4. CORS: ALLOWED_ORIGINS boşsa CORS middleware eklenmesin; doluysa allow_credentials yalnızca bu
   listeyle ve allow_headers içinde X-Requested-With bulunmasın (başka origin'in bu başlığı
   göndermesi preflight'ta reddedilsin).
5. Bearer kimlik doğrulamalı istekler CSRF kontrolünden muaf kalsın (cookie gönderilmez).

Kabul kriterleri (gerçek PB):
- Cookie'li POST /api/decisions, `Origin: https://evil.example` ile 403.
- `Origin: http://localhost:8000.evil.example` (ve Referer eşdeğeri) 403.
- Aynı-origin + `X-Requested-With: XMLHttpRequest` ile 201; başlık olmadan 403.
- Bearer ile istek (Origin yok/yabancı) etkilenmez; GET istekleri etkilenmez.
- Preflight: yabancı Origin için Access-Control-Allow-Origin yok.
```

---

## Prompt 6 – İstek gövdesi sınırı (chunked) (YÜKSEK)

```text
Mevcut durum [ölçüm]: tests/test_review_fixes.py::test_chunked_body_without_content_length_is_413
başarısız (422 != 413). Size-limit middleware (api/app.py ~satır 226) yalnızca Content-Length
başlığına bakıyor; `Transfer-Encoding: chunked` ile gönderilen büyük gövde 64 KB sınırını aşıp
gövde ayrıştırmasına kadar ilerliyor.

Yapılacaklar:
1. BaseHTTPMiddleware yerine saf ASGI middleware yaz: `receive` fonksiyonunu sarmala, gelen
   body parçalarının toplam baytını say; MAX_BODY_BYTES (64 KB, config) aşılınca 413 yanıtı
   üret ve gövde okumayı kes. Content-Length başlığı varsa erken reddet (hızlı yol) AMA sayacı
   yine de çalıştır (başlık yalan söyleyebilir).
2. Yalnızca gövde taşıyabilen metodlara (POST/PUT/PATCH) uygula; GET/HEAD etkilenmesin.
3. Test: (a) Content-Length: 100 KB -> 413; (b) chunked generator ile 100 KB gövde -> 413;
   (c) 10 KB gövde normal çalışır; (d) Content-Length 1 KB deyip 100 KB gönderen istek -> 413.

Kabul kriterleri:
- tests/test_review_fixes.py::test_chunked_body_without_content_length_is_413 geçer.
- Yukarıdaki dört senaryo testlidir ve geçer.
```

---

## Prompt 7 – Test, CI ve doküman tutarlılığı (ORTA)

```text
Mevcut durum [ölçüm/kod]:
- tests/test_v5_regressions.py içindeki 4 test (test_todo_md_test_count_matches, test_ruff_clean,
  test_ruff_format_clean, test_mypy_clean) `uv run ...` çağırıyor ve
  `cwd=Path("/home/ertugrulerata/Works/futureWallet_new")` sabit yazıyor: başka makinede/CI'da
  FileNotFoundError ile düşer. todo-sayısı testi ayrıca yalnızca `"tests" in output` kontrol ediyor
  (hiçbir şeyi doğrulamıyor); ruff/mypy zaten CI'da ayrı işler.
- tests/test_v5_regressions.py bazı testler api/app.py'yi okuyor (kod taşındı: boş geçiyor).
- TODO.md "v7 – 2026-11-24 … 114/114 geçti" diyor; gerçek: 159 test toplanıyor, 153 geçiyor.
- scripts/git-hooks/pre-commit harici Graphify aracına bağlı ve `docker compose run backend`
  diyor (compose'ta `backend` servisi yok; ad `futurewallet`).
- get_client_ip / TRUSTED_PROXIES yardımcıları hem api/app.py hem api/dependencies.py'de kopya.
- Pydantic Literal listeleri tekrar sabit string'lerle ve `# type: ignore[valid-type]` ile
  çoğaltılmış (enum tek kaynak ilkesi bozulmuş).
- Kök dizinde birden fazla eski plan/prompt dosyası (GUNCEL_IS_PLANI.md,
  futurewallet_duzeltme_promptlar_v6.md) geçerli plan gibi duruyor.

Yapılacaklar:
1. 4 yerel-yola bağlı testi SİL (CI zaten ruff/mypy/pytest işlerini çalıştırıyor). Sayı tutarlılığı
   için yerine CI'da bir adım ekle: `pytest --collect-only -q | tail -1` çıktısı yazdırılsın; TODO.md
   içinde sabit test sayısı YAZILMASIN (badge/CI linki ver).
2. Kod taşındığı için api/app.py'yi okuyan testleri api/ altındaki tüm dosyaları tarayacak şekilde
   güncelle (P4'teki statik test ile birleşebilir).
3. TODO.md'yi gerçek duruma göre yeniden yaz: v7 başlığı/tarihi güncel; her [x] bir teste bağlı;
   bu dosyadaki P1–P6 maddeleri açık olarak listelensin, tamamlandıkça işaretlensin.
4. GUNCEL_IS_PLANI.md ve eski prompt dosyalarını docs/archive/ altına taşı ("geçersiz" notu).
5. pre-commit hook: Graphify bağımlılığını opsiyonel yap (komut yoksa uyarıp geç) ya da kaldır;
   ruff + ruff format hook'u ekle; compose servis adını düzelt.
6. Yinelenen yardımcıları tek modüle (api/dependencies.py) indir; app.py oradan import etsin.
7. Enum tekilleştirme: `Sentiment`, `Action`, `DecisionStatus`, `ShadowType` Literal tiplerini
   services/enums.py'de TEK kez tanımla (örn. `Sentiment = Literal["FOMO", ...]`) ve schemas/router/
   servis oradan import etsin; `# type: ignore[valid-type]` satırları kalmasın.

Kabul kriterleri:
- `pytest -q` yerel ve CI'da aynı sonucu verir (yola/uv bağımlı test yok).
- `grep -rn "ertugrulerata" .` sonuç vermez.
- TODO.md'de sabit test sayısı yok; CI çıktısı sayıyı gösterir.
- `grep -rn "type: ignore\[valid-type\]" api/ services/` sonuç vermez.
```

---

## Prompt 8 – Regresyon test dosyası

```text
Aşağıdaki dosyayı tests/test_v7_regressions.py olarak ekle (fixture adlarını mevcut conftest'e
uyarla: make_user(email, password) -> (user_id, token, client); api_client; auth_headers).
Testler ilgili prompt uygulanmadan ÖNCE başarısız olmalı.
```

```python
"""v7 regresyon testleri: kontrat/değer doğrulamalı. Her biri ilgili düzeltmeden önce başarısız olmalıdır."""
from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PW = "TestPass123!@Pass"


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# --- P1: giriş --------------------------------------------------------------------------
@pytest.mark.pb
def test_login_json_body_sets_secure_cookie_without_token(make_user, api_client):
    make_user("v7_login@t.local", PW)
    r = api_client.post("/api/auth/login", json={"identity": "v7_login@t.local", "password": PW})
    assert r.status_code == 200, r.text
    cookie = r.headers.get("set-cookie", "")
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie.replace("Strict", "strict")
    assert "token" not in r.json()


@pytest.mark.pb
def test_login_rejects_credentials_in_query(make_user, api_client):
    make_user("v7_q@t.local", PW)
    r = api_client.post("/api/auth/login", params={"email": "v7_q@t.local", "password": PW})
    assert r.status_code == 422


@pytest.mark.pb
def test_login_does_not_poison_admin_client(make_user, api_client):
    from services.pb import get_admin_client

    _uid, tok, _c = make_user("v7_admin@t.local", PW)
    before = get_admin_client().auth_store.token
    api_client.post("/api/auth/login", json={"identity": "v7_admin@t.local", "password": PW})
    assert get_admin_client().auth_store.token == before
    r = api_client.post("/api/transactions", headers=_h(tok), json={
        "asset_symbol": "BTC", "tx_type": "BUY", "quantity": 1, "price": 10})
    assert r.status_code == 201, r.text


@pytest.mark.pb
def test_login_rate_limited_and_generic_error(make_user, api_client):
    make_user("v7_rl@t.local", PW)
    codes = [api_client.post("/api/auth/login", json={"identity": "v7_rl@t.local", "password": "x"})
             .status_code for _ in range(7)]
    assert codes[0] == 401 and 429 in codes


# --- P2: kontrat duman testi -------------------------------------------------------------
@pytest.mark.pb
def test_all_endpoints_no_5xx_and_transaction_filters(make_user, api_client, monkeypatch):
    import pandas as pd

    import services.multi_asset_manager as mam

    monkeypatch.setattr(mam.AssetManager, "get_price", lambda self, *a, **k: 100.0)
    monkeypatch.setattr(mam.AssetManager, "get_historical_data",
                        lambda self, *a, **k: pd.DataFrame())
    _uid, tok, _c = make_user("v7_sweep@t.local", PW)
    h = _h(tok)
    d = api_client.post("/api/decisions", headers=h, json={
        "asset_symbol": "BTC", "action": "BUY", "sentiment": "FOMO"}).json()
    did = d["id"]
    api_client.post("/api/transactions", headers=h, json={
        "asset_symbol": "BTC", "tx_type": "BUY", "quantity": 1, "price": 10,
        "timestamp": "2024-01-10"})
    api_client.post("/api/transactions", headers=h, json={
        "asset_symbol": "ETH", "tx_type": "BUY", "quantity": 2, "price": 5,
        "timestamp": "2024-06-10"})

    # değer doğrulaması: filtreler
    r = api_client.get("/api/transactions", headers=h)
    assert r.status_code == 200 and len(r.json()) == 2
    r = api_client.get("/api/transactions", headers=h, params={"asset_symbol": "ETH"})
    assert [t["asset_symbol"] for t in r.json()] == ["ETH"]
    r = api_client.get("/api/transactions", headers=h,
                       params={"start_date": "2024-01-01", "end_date": "2024-03-01"})
    assert [t["asset_symbol"] for t in r.json()] == ["BTC"]

    gets = [
        ("/api/decisions", {}), (f"/api/decisions/{did}", {}), ("/api/decisions/stats", {}),
        (f"/api/decisions/{did}/target-check", {}),
        ("/api/portfolio/snapshot", {"date": "2024-03-01"}),
        ("/api/portfolio/time-travel", {"start_date": "2024-01-01", "target_date": "2024-03-01"}),
        ("/api/portfolio/value-series", {"start_date": "2024-01-01", "end_date": "2024-03-01",
                                         "step": "weekly"}),
        ("/api/portfolio/market-prices", {}),
        ("/api/simulation/monte-carlo", {"assets": "BTC", "simulations": 200, "days": 30}),
        ("/api/counterfactual", {"decision_id": did}), ("/api/counterfactual/shadow-positions", {}),
        ("/api/auth/me", {}),
    ]
    bad = []
    for path, q in gets:
        resp = api_client.get(path, headers=h, params=q)
        if resp.status_code >= 500:
            bad.append((path, resp.status_code, resp.text[:120]))
    for path in (f"/api/decisions/{did}/close", f"/api/decisions/{did}/evaluate"):
        resp = api_client.post(path, headers=h, json={})
        if resp.status_code >= 500:
            bad.append((path, resp.status_code, resp.text[:120]))
    assert not bad, bad


def test_frontend_calls_exist_in_openapi():
    import api.app as appmod

    spec = appmod.app.openapi()["paths"]
    templates = {re.sub(r"\{[^}]+\}", "{}", p) for p in spec}
    missing = []
    for js in (ROOT / "web_app/static").glob("*.js"):
        for m in re.finditer(r"api\(\s*[`'\"](/api/[^`'\"?]+)", js.read_text()):
            path = re.sub(r"\$\{[^}]+\}", "{}", m.group(1))
            if path not in templates:
                missing.append((js.name, m.group(1)))
    assert not missing, missing


# --- P3: event loop ------------------------------------------------------------------------
@pytest.mark.pb
def test_slow_handler_does_not_block_health(make_user, monkeypatch):
    import httpx

    import api.app as appmod
    import services.ledger_service as ls

    _uid, tok, _c = make_user("v7_loop@t.local", PW)
    monkeypatch.setattr(ls, "get_transactions", lambda *a, **k: (time.sleep(2.0) or []))

    async def run() -> float:
        transport = httpx.ASGITransport(app=appmod.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as c:
            async def slow():
                return await c.get("/api/transactions", headers=_h(tok))

            async def fast() -> float:
                t0 = time.time()
                await asyncio.sleep(0.2)
                await c.get("/health")
                return time.time() - t0

            _, latency = await asyncio.gather(slow(), fast())
            return latency

    assert asyncio.run(run()) < 0.8


# --- P4: hata semantiği ---------------------------------------------------------------------
def test_no_exception_text_in_http_exceptions():
    bad = []
    for f in (ROOT / "api").rglob("*.py"):
        for i, line in enumerate(f.read_text().splitlines(), 1):
            if "HTTPException" in line and re.search(r"\{e\}|str\(e\)|str\(exc\)", line):
                bad.append(f"{f.name}:{i}")
            if re.search(r'detail=f".*\{e\}', line):
                bad.append(f"{f.name}:{i}")
    assert not bad, bad


@pytest.mark.pb
def test_non_owner_gets_404_not_500(make_user, api_client):
    _a, ta, _ = make_user("v7_a@t.local", PW)
    _b, tb, _ = make_user("v7_b@t.local", PW)
    d = api_client.post("/api/decisions", headers=_h(ta), json={
        "asset_symbol": "BTC", "action": "BUY", "sentiment": "FOMO"}).json()
    did = d["id"]
    hb = _h(tb)
    calls = [
        api_client.put(f"/api/decisions/{did}", headers=hb, json={"rationale": "HACK"}),
        api_client.delete(f"/api/decisions/{did}", headers=hb),
        api_client.post(f"/api/decisions/{did}/close", headers=hb, json={}),
        api_client.post(f"/api/decisions/{did}/retrospective", headers=hb, json={}),
        api_client.get(f"/api/decisions/{did}/target-check", headers=hb),
        api_client.get("/api/counterfactual", headers=hb, params={"decision_id": did}),
    ]
    assert [r.status_code for r in calls] == [404] * len(calls), [r.text[:80] for r in calls]
    after = api_client.get(f"/api/decisions/{did}", headers=_h(ta)).json()
    assert after.get("rationale") != "HACK" and after["status"] == "OPEN"


@pytest.mark.pb
def test_internal_errors_are_generic(make_user, api_client, monkeypatch):
    import services.ledger_service as ls

    _uid, tok, _c = make_user("v7_err@t.local", PW)

    def boom(*a, **k):
        raise RuntimeError("secret-internal-detail http://127.0.0.1:8090/api/collections/x")

    monkeypatch.setattr(ls, "get_transactions", boom)
    r = api_client.get("/api/transactions", headers=_h(tok))
    assert r.status_code == 500
    assert "secret-internal-detail" not in r.text and "127.0.0.1" not in r.text
    assert "request_id" in r.json()


@pytest.mark.pb
def test_domain_404_keeps_specific_message(make_user, api_client):
    _uid, tok, _c = make_user("v7_404@t.local", PW)
    missing = api_client.get("/api/decisions/aaaaaaaaaaaaaaa", headers=_h(tok))
    route = api_client.get("/api/does-not-exist", headers=_h(tok))
    assert missing.status_code == route.status_code == 404
    assert missing.json()["detail"] != route.json()["detail"]


# --- P5: CSRF ----------------------------------------------------------------------------------
@pytest.mark.pb
@pytest.mark.parametrize("origin", ["https://evil.example", "http://localhost:8000.evil.example"])
def test_cookie_post_rejected_for_foreign_origin(make_user, api_client, origin):
    _uid, tok, _c = make_user("v7_csrf@t.local", PW)
    api_client.cookies.set("fw_session", tok)
    r = api_client.post("/api/decisions", headers={"Origin": origin, "Referer": origin + "/x",
                                                   "X-Requested-With": "XMLHttpRequest"},
                        json={"asset_symbol": "BTC", "action": "BUY", "sentiment": "FOMO"})
    api_client.cookies.clear()
    assert r.status_code == 403


@pytest.mark.pb
def test_cookie_post_needs_custom_header_but_bearer_is_exempt(make_user, api_client):
    _uid, tok, _c = make_user("v7_csrf2@t.local", PW)
    body = {"asset_symbol": "BTC", "action": "BUY", "sentiment": "FOMO"}
    api_client.cookies.set("fw_session", tok)
    same = {"Origin": "http://localhost:8000"}
    assert api_client.post("/api/decisions", headers=same, json=body).status_code == 403
    assert api_client.post("/api/decisions", headers={**same, "X-Requested-With": "XMLHttpRequest"},
                           json=body).status_code == 201
    api_client.cookies.clear()
    assert api_client.post("/api/decisions", headers=_h(tok), json=body).status_code == 201


# --- P6: gövde sınırı ------------------------------------------------------------------------------
@pytest.mark.pb
def test_body_limit_chunked_and_declared(make_user, api_client):
    _uid, tok, _c = make_user("v7_body@t.local", PW)
    h = {**_h(tok), "Content-Type": "application/json"}

    def gen():
        yield b'{"asset_symbol":"BTC","action":"BUY","rationale":"'
        for _ in range(100):
            yield b"x" * 1024
        yield b'"}'

    assert api_client.post("/api/decisions", headers=h, content=gen()).status_code == 413
    big = b'{"rationale":"' + b"x" * (100 * 1024) + b'"}'
    assert api_client.post("/api/decisions", headers=h, content=big).status_code == 413
    ok = api_client.post("/api/decisions", headers=_h(tok), json={
        "asset_symbol": "BTC", "action": "BUY", "sentiment": "FOMO", "rationale": "x" * 1000})
    assert ok.status_code == 201
```

```text
Not: Testlerdeki varsayımlar (ör. "/api/decisions/{id}/evaluate", "token" alanının yokluğu,
"request_id" anahtarı, ALLOWED_ORIGINS'in http://localhost:8000 içermesi) mevcut koda ve P1–P6
kararlarına göre uyarlanmalı; ALLOWED_ORIGINS/COOKIE_SECURE'u conftest ortam ayarlarında tanımla.
Gerçek PB gerektirenler `pytest -m pb` ile çalışır.
```

---

## Son doğrulama listesi (tüm promptlar bitince, gerçek PB ile)

```text
1. Giriş ekranı: JSON ile giriş çalışır; cookie HttpOnly/SameSite=Strict/__Host-; yanıtta token yok;
   girişten sonra admin yazmaları (işlem ekleme) çalışmaya devam eder.
2. Tüm endpoint'ler duman testinden geçer (5xx yok); transactions filtreleri doğru; close/target-check/
   evaluate/retrospective sahibi için çalışır, diğer kullanıcı için 404.
3. Yavaş bir handler çalışırken /health < 0.8 sn.
4. api/ içinde istisna metni sızdıran HTTPException yok; yanıtlarda iç adres/stack yok; 404 mesajları ayırt edilir.
5. Cookie'li istekler yabancı/benzer Origin için 403; Bearer etkilenmez.
6. Chunked ve yalan Content-Length'li büyük gövde 413.
7. `pytest -q`, `ruff check .`, `ruff format --check .`, `mypy` yerel ve CI'da yeşil; yola/uv bağımlı test yok.
8. TODO.md gerçek durumla örtüşür; sabit test sayısı yok; eski plan dosyaları docs/archive'da.
```
