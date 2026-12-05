# FutureWallet – Güvenlik ve Mimari Düzeltme Promptları (v6)

Bu doküman, `ertugerata/futureWallet_new` (PocketBase + FastAPI + OpenRouter mimarisi) üzerinde yapılan son güvenlik ve tutarlılık denetimi sonucunda tespit edilen bulguları gidermek üzere hazırlanmıştır.

Her prompt bağımsızdır ve doğrudan bir kodlama ajanına (Claude Code, Cursor vb.) verilebilir. Sırayla uygulayın; her adımın sonunda `pytest -q` ve linter kontrolleri geçmeden bir sonrakine geçmeyin.

| # | Konu | Seviye | İlgili Dosyalar |
|---|------|--------|-----------------|
| 0 | Ortak Çalışma Kuralları (Tüm Promptlara Ön Ek) | – | `tests/`, `pytest.ini` |
| 1 | PocketBase Filter Injection Koruması | Kritik | `services/pb.py`, `services/*_service.py` |
| 2 | Docker Ağ İzolasyonu & PocketBase Güvenliği | Kritik | `docker-compose.yml`, `docker/pocketbase/*`, `pb_migrations/*` |
| 3 | Ters Proxy Rate-Limit Sertleştirmesi & HttpOnly Cookie Auth | Yüksek | `api/app.py`, `config.py`, `web_app/static/*.js` |
| 4 | PocketBase Admin Token Auto-Reauth & Hata Dayanıklılığı | Yüksek | `services/pb.py` |
| 5 | Çoklu Para Birimi (USD/TRY) Tarihsel Kur Normalizasyonu | Yüksek | `services/price_service.py`, `services/ledger_service.py`, `services/simulation_service.py` |
| 6 | UTC Zaman Dilimi Standardizasyonu & Sıfır Değer (0 vs Null) Kontrolü | Orta-Yüksek | `services/ledger_service.py`, `services/benchmark_service.py`, `services/decision_service.py` |
| 7 | Tekil Varlık Tipi Çözümleyici & Frontend Form Birleştirme | Orta | `services/asset_types.py`, `web_app/templates/*`, `web_app/static/*` |
| 8 | Monolitik `api/app.py` Modülerleştirme (APIRouter) & Doküman Senkronu | Orta | `api/app.py`, `api/routers/*`, `TODO.md`, `MVP.md` |

---

## Prompt 0 – Ortak Çalışma Kuralları (Her Promptun Başına Ekleyin)

```text
Bu repo FutureWallet (FastAPI + PocketBase + OpenRouter + Jinja2/Chart.js).
Çalışma kuralları:
- Sadece istenen kapsamı değiştir; kapsam dışı refactor yapma.
- Tüm dış ağ ve veritabanı çağrılarını (PocketBase REST API, yfinance, ccxt, OpenRouter, TCMB EVDS) pytest testlerinde mock'la.
- Değişiklikten sonra `ruff check .` ve `pytest -q` çalıştır; tüm testler geçmeli.
- Bitirince değişen dosyaların listesini ve kabul kriterlerinin nasıl doğrulandığını özetle.
- Hiçbir API anahtarını, şifreyi veya token'ı koda ya da loglara yazma.
```

---

## Prompt 1 – PocketBase Filter Injection Koruması (KRİTİK)

```text
Sorun: services/pb.py ve servis dosyalarında (ledger_service.py, decision_service.py, price_service.py, counterfactual_service.py) PocketBase `filter` parametreleri f-string ile doğrudan oluşturuluyor (örn. `f"user='{user_id}' && asset_symbol='{symbol}'"`). Tek tırnak (`'`) veya ters eğik çizgi (`\`) içeren herhangi bir değer filtre söz dizimini kırarak yetkisiz veri okuma (Filter Injection / IDOR) riski doğurur.

Yapılacaklar:
1. `services/pb.py` içine güvenli bir filtre oluşturucu yardımcı ekle:
   - `pb_escape(value: Any) -> str`: `\` karakterini `\\` ve `'` karakterini `\'` ile kaçırır; `None` veya kontrol karakterlerini reddeder.
   - `pb_eq(field: str, value: Any) -> str` ve `pb_filter(conditions: list[str]) -> str` yardımcıları ile alan adını whitelist/regex (`^[a-zA-Z0-9_.]+$`) ile doğrula.
2. Tüm servis dosyalarındaki (`services/*.py`) ham f-string `filter=` ifadelerini tarayıp `pb_escape` / `pb_eq` kullanacak şekilde güncelle.
3. PocketBase sorgularında `user` alanı içeren tüm koleksiyonlarda (`transactions`, `decisions`, `shadow_portfolios`) sorgunun mutlaka `user` filtresi içerdiğini doğrulayan bir katman ekle.

Kabul kriterleri / testler:
- `pb_escape("BTC' || id != '")` çıktısı güvenli şekilde kaçırılmış olmalı ve filtre enjeksiyonuna izin vermemeli.
- Tüm `services/` altında kaçırılmamış f-string `filter=f"` kalmadığı grep ile doğrulanmalı.
- `tests/test_security_pb_filter.py` dosyasında enjeksiyon denemeleri test edilip geçmeli.
```

---

## Prompt 2 – Docker Ağ İzolasyonu & PocketBase Güvenliği (KRİTİK)

```text
Sorun:
1. `docker-compose.yml` dosyasında PocketBase servisinin portu dış dünyaya (`8090:8090`) açıksa istemciler FastAPI iş kurallarını (bakiye kontrolü, event-sourcing immutability, rate-limit) atlayıp doğrudan PocketBase API'sine yazabilir.
2. `docker/pocketbase/entrypoint.sh` içinde superuser oluşturulurken parola komut satırı argümanı olarak geçiyorsa `ps aux` üzerinden konteyner içinde düz metin görünür.
3. `pb_migrations/` altındaki koleksiyon kurallarının tamamı FastAPI servis hesabı dışındaki yazma işlemlerini engellemelidir.

Yapılacaklar:
1. `docker-compose.yml`: PocketBase servisinden `ports:` bloğunu tamamen kaldır (yalnızca `expose: ["8090"]` ile Docker internal network üzerinden FastAPI erişebilsin). Geliştirme amaçlı erişim gerekiyorsa ayrı bir `docker-compose.override.yml.example` içine `127.0.0.1:8090:8090` olarak taşı.
2. `docker/pocketbase/entrypoint.sh`: Parola işlemlerinden sonra ilgili env değişkenlerini `unset` et ve şifrelerin loglara basılmadığından emin ol.
3. Yeni bir migration dosyası ekle (`pb_migrations/1796000000_enforce_server_only_writes.js`): `transactions`, `decisions`, `shadow_portfolios`, `macro_data`, `price_history` koleksiyonlarının `createRule`, `updateRule`, `deleteRule` kurallarını `null` (yalnızca superuser/admin) yap; `listRule` ve `viewRule` kurallarını ise `user = @request.auth.id` (kullanıcı bazlı koleksiyonlar için) olarak kilitle.

Kabul kriterleri / testler:
- `docker-compose.yml` içinde PocketBase için dışa açık port mapping bulunmaz.
- Migration dosyası sözdizimi geçerlidir ve tüm yazma kuralları `null` olarak ayarlanmıştır.
```

---

## Prompt 3 – Ters Proxy Rate-Limit Sertleştirmesi & HttpOnly Cookie Auth (YÜKSEK)

```text
Sorun:
1. `api/app.py` içerisindeki hız sınırlandırıcı (rate-limiter), `X-Forwarded-For` başlığını koşulsuz güvenerek okuyorsa saldırgan sahte IP başlıkları göndererek `/api/decisions/{id}/retrospective` (maliyetli OpenRouter çağrısı) ve auth endpoint'lerinin rate-limit'ini atlatabilir.
2. Frontend (`web_app/static/app.js` ve `login.js`) oturum token'ını `sessionStorage`/`localStorage` içinde tutuyorsa XSS durumunda token çalınabilir.

Yapılacaklar:
1. `config.py`: `TRUSTED_PROXIES` (virgülle ayrılmış IP/CIDR listesi, varsayılan `"127.0.0.1,::1"`) ekle.
2. `api/app.py`: İstemci IP'sini çözen `get_client_ip(request)` fonksiyonu yaz; `request.client.host` yalnızca `TRUSTED_PROXIES` içindeyse `X-Forwarded-For` başlığının en sağdaki güvenilir olmayan IP'sini al, aksi halde doğrudan `request.client.host` kullan. Maliyetli AI endpoint'leri için rate-limit anahtarını `f"{user_id}:{client_ip}"` olarak birleştir.
3. Hibrit Kimlik Doğrulama:
   - `/api/auth/login` başarılı girişte yanıt olarak `HttpOnly; Secure; SameSite=Strict` çerezi (`fw_session`) set etsin (yerel HTTP geliştirme için `Secure` bayrağı `APP_ENV != "development"` koşuluna bağlı olsun).
   - Auth dependency'si hem `Authorization: Bearer <token>` başlığını (API istemcileri için) hem de `fw_session` çerezini (Web UI için) kabul etsin. Çerez tabanlı isteklerde CSRF koruması için `X-Requested-With: XMLHttpRequest` başlığını veya `Origin`/`Referer` eşleşmesini zorunlu kıl.
   - `/api/auth/logout` endpoint'i çerezi temizlesin; `app.js` ve `login.js` içindeki `sessionStorage` token saklama kodlarını kaldırıp `credentials: "same-origin"` ile çalışacak şekilde güncelle.

Kabul kriterleri / testler:
- Güvenilir olmayan bir istemciden sahte `X-Forwarded-For: 1.2.3.4` gönderildiğinde rate-limit sayacı gerçek istemci IP'si üzerinden artar ve limit aşımında 429 döner.
- Login sonrası `Set-Cookie` başlığında `HttpOnly` ve `SameSite=Strict` mevcuttur; `app.js` içinde `localStorage`/`sessionStorage` ile token yazımı yoktur.
```

---

## Prompt 4 – PocketBase Admin Token Auto-Reauth & Bağlantı Dayanıklılığı (YÜKSEK)

```text
Sorun: `services/pb.py` içinde FastAPI'nin PocketBase'e erişmek için kullandığı superuser/admin token'ı önbelleğe alınıyor ancak token süresi dolduğunda veya PocketBase yeniden başlatıldığında oluşan `401 Unauthorized` hatasında otomatik yeniden kimlik doğrulama (re-auth) yapılmıyorsa arka plan zamanlayıcıları ve API istekleri kesintiye uğrar.

Yapılacaklar:
1. `services/pb.py` içindeki HTTP istemci katmanını merkezi bir `_request(method, path, ...)` metodu altında topla.
2. PocketBase yanıtı `401` döndüğünde (ve istek zaten bir login/auth isteği değilse):
   - Thread-safe / async-safe bir kilit (`asyncio.Lock` veya `threading.Lock`) altında admin kimlik bilgilerini kullanarak yeniden token al, önbelleği güncelle ve başarısız olan isteği **en fazla 1 kez** yeni token ile tekrar dene (retry).
3. Ağ zaman aşımları (`httpx.TimeoutException` / `ConnectError`) için üstel geri çekilmeli (exponential backoff) kısa bir yeniden deneme mekanizması ve anlamlı bir `PocketBaseUnavailableError` özel istisnası ekle (ham stacktrace veya URL/şifre bilgisi hata mesajına sızmamalı).

Kabul kriterleri / testler:
- İlk istekte 401 dönen mock PocketBase sunucusunda istemci otomatik olarak tekrar auth olup ikinci denemede 200 sonucunu döndürür.
- Eşzamanlı 5 istek 401 aldığında kilit mekanizması sayesinde PocketBase'e yalnızca 1 kez re-auth isteği gider.
```

---

## Prompt 5 – Çoklu Para Birimi (USD/TRY) Tarihsel Kur Normalizasyonu (YÜKSEK)

```text
Sorun: Portföyde hem TRY cinsinden varlıklar (`THYAO.IS`, `TRY`, `GRAM_ALTIN`) hem de USD cinsinden varlıklar (`BTC/USDT`, `AAPL`, `GC=F`, `USD`) birlikte tutulabiliyor. `ledger_service.py`, `price_service.py` ve `simulation_service.py` içinde farklı para birimlerindeki fiyatlar ortak bir baz para birimine (base currency) çevrilmeden toplanırsa veya çevrimde tarihsel kur yerine anlık kur kullanılırsa snapshot, time-travel, benchmark ve Monte Carlo sonuçları yanlış hesaplanır.

Yapılacaklar:
1. `services/asset_types.py` içine her sembolün doğal para birimini döndüren `get_asset_currency(symbol: str) -> Literal["TRY", "USD"]` fonksiyonu ekle (`.IS` veya `TRY` -> `"TRY"`, diğer global/kripto/emtia sembolleri -> `"USD"`).
2. `services/price_service.py`:
   - `get_fx_rate_on(from_curr: str, to_curr: str, on_date: date) -> Optional[float]` fonksiyonunu ekle (`USDTRY=X` tarihsel kapanış verisini `price_history` koleksiyonunda cache'leyerek kullan).
   - `get_price_on(symbol: str, on_date: date, target_currency: str = "USD") -> Optional[float]` fonksiyonunu güncelle: varlığın doğal para birimi `target_currency`'den farklıysa, o tarihteki (`on_date`) kur ile dönüştürerek döndür. Kur bulunamazsa sessizce `1.0` kullanma; `None` dön ve `missing_prices` listesine ekle.
3. `services/ledger_service.py`: `get_portfolio_snapshot` ve `time_travel_portfolio` fonksiyonlarına `base_currency: Literal["USD", "TRY"] = "USD"` parametresi ekle ve tüm varlık değerleri ile maliyet bazlarını seçilen `base_currency` cinsinden hesapla.
4. `services/simulation_service.py`: Monte Carlo ve stres testi simülasyonlarına giren tüm varlık başlangıç fiyatlarını ve tarihsel getiri serilerini ortak `base_currency`'ye (kur etkisi dahil) normalize et.

Kabul kriterleri / testler:
- 100 adet `THYAO.IS` (300 TRY) ve 1 adet `AAPL` (200 USD) içeren portföyde `USDTRY=30.0` iken:
  - `base_currency="USD"` toplam değeri `1000 + 200 = 1200 USD`,
  - `base_currency="TRY"` toplam değeri `30000 + 6000 = 36000 TRY` olarak doğrulanır.
- Kur verisi yoksa `missing_prices` içinde raporlanır.
```

---

## Prompt 6 – UTC Zaman Dilimi Standardizasyonu & Sıfır Değer (0 vs Null) Kontrolü (ORTA-YÜKSEK)

```text
Sorun:
1. PocketBase tüm tarih/saat alanlarını UTC (`Z`) olarak saklar. Servislerde `date.today()` veya naive `datetime.now()` kullanımı UTC+3 (Europe/Istanbul) saat diliminde gece 00:00–03:00 arasında gün kaymasına yol açar.
2. PocketBase `number` tipindeki boş alanları JSON yanıtında `null` yerine `0` olarak döndürür. `benchmark_service.py` ve `decision_service.py` içinde `val is None` kontrolü yapılıyorsa `0` değeri geçerli fiyat/endeks sanılıp sıfıra bölme hatasına veya yanlış reel getiri hesabına neden olabilir.

Yapılacaklar:
1. Tüm servislerde naive `datetime.now()` ve `date.today()` çağrılarını `datetime.now(timezone.utc)` ve `datetime.now(timezone.utc).date()` ile değiştir (yardımcı bir `utc_now()` / `utc_today()` fonksiyonu oluştur).
2. PocketBase'den okunan sayısal alanlar (`target_price`, `outcome_price`, `tr_cpi`, `us_cpi`, `gold_try`, `sp500`, `housing_index`) için `parse_optional_positive_float(val) -> Optional[float]` yardımcısı yaz: `val is None` veya `val <= 0` ise `None` döndürsün.
3. `services/benchmark_service.py` içindeki enflasyon ve benchmark getiri hesaplamalarında payda `None` veya `<= 0` olduğunda `ZeroDivisionError` yerine anlamlı bir eksik veri uyarısı döndür.

Kabul kriterleri / testler:
- PocketBase kaydında `target_price: 0` ve `tr_cpi: 0` döndüğünde servisler bunları `None` (tanımsız/veri yok) olarak işler ve `ZeroDivisionError` fırlatmaz.
- `ruff` veya grep ile `datetime.now()` (tz parametresiz) kullanımı kalmadığı doğrulanır.
```

---

## Prompt 7 – Tekil Varlık Tipi Çözümleyici & Frontend Form Birleştirme (ORTA)

```text
Sorun:
1. `services/asset_types.py` mevcut olmasına rağmen `ledger_service.py`, `price_service.py` ve `multi_asset_manager.py` içinde sembol son ekleri (`.IS`, `=F`, `=X`, `/USDT`) manuel string kontrolleriyle tekrarlanıyor.
2. `web_app/templates/dashboard.html` içindeki karar modalı ile `web_app/templates/decision_form.html` (`decision_form.js`) yinelenen form yapıları barındırıyor; yeni alan eklendiğinde senkronizasyon bozuluyor.

Yapılacaklar:
1. `services/asset_types.py` içindeki `guess_asset_type(symbol: str)` ve `normalize_symbol(symbol: str)` fonksiyonlarını tek otorite yap; diğer tüm servislerdeki manuel `.endswith(".IS")` / `"=F"` / `"/"` kontrollerini kaldırıp bu modülü import et.
2. `web_app/static/decision_form.js` dosyasını paylaşılan bir karar formu bileşeni/modülü (`renderDecisionForm(container, options)`) haline getir; hem `decision_form.html` sayfası hem de `dashboard.html` içindeki modal aynı JS fonksiyonunu ve ortak gönderim (`submitDecision`) mantığını kullansın.
3. `dashboard.html` ve `app.js` içindeki tüm para birimi gösterimlerinin seçili para birimi (`USD` / `TRY`) ile dinamik biçimlendiğinden emin ol.

Kabul kriterleri / testler:
- `grep -rn 'endswith(".IS")' services/` yalnızca `services/asset_types.py` içinde sonuç verir.
- Karar oluşturma formu hem ana dashboard modalında hem de `/web/decisions/new` sayfasında aynı alanları ve doğrulama kurallarını kullanır.
```

---

## Prompt 8 – Monolitik `api/app.py` Modülerleştirme (APIRouter) & Doküman Senkronu (ORTA)

```text
Sorun: `api/app.py` dosyası 56 KB boyutunda tek bir monolitik dosya haline gelmiş durumda; tüm Pydantic şemaları, middleware'ler, auth mantığı ve endpoint'ler tek dosyada birikmiş. Ayrıca `TODO.md` ve `MVP.md` dosyalarındaki işaretler mevcut kod durumuyla tam senkronize değil.

Yapılacaklar:
1. `api/` altında modüler yapı oluştur (dış API URL yollarını ve yanıt şemalarını KESİNLİKLE değiştirmeden):
   - `api/schemas.py`: Tüm Pydantic request/response modelleri ve ortak doğrulayıcılar.
   - `api/dependencies.py`: Auth, rate-limit ve ortak bağımlılıklar.
   - `api/routers/auth.py`: `/api/auth/*` uç noktaları.
   - `api/routers/transactions.py`: `/api/transactions/*` uç noktaları.
   - `api/routers/decisions.py`: `/api/decisions/*` uç noktaları.
   - `api/routers/portfolio.py`: `/api/portfolio/*` (snapshot, time-travel, value-series, real-valuation, benchmarks) uç noktaları.
   - `api/routers/simulation.py`: `/api/simulation/*` ve `/api/counterfactual/*` uç noktaları.
   - `api/routers/web.py`: `/web/*` HTML şablon uç noktaları.
   - `api/app.py`: Sadece FastAPI uygulama fabrikası (`create_app`), middleware kayıtları, lifespan zamanlayıcısı ve router include işlemleri kalsın.
2. `TODO.md` ve `MVP.md` dosyalarını mevcut kod tabanının gerçek durumuyla senkronize et (tamamlanan maddeleri `[x]` olarak işaretle, ertelenen/kalan maddeleri netleştir).

Kabul kriterleri / testler:
- Mevcut tüm pytest test paketi (`pytest -q`) hiçbir endpoint yolu veya yanıt yapısı kırılmadan %100 geçer.
- `api/app.py` 250 satırın altına iner.
```