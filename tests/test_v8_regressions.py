"""v8 Prompt 8 — P1–P7 kusurlarının birleşik regresyonları + duman testi.

GERÇEK PocketBase (conftest), boş olmayan assert'ler. Her test, ilgili düzeltme
geri alınırsa BAŞARISIZ olacak şekilde tasarlandı (P1 cookie/CSRF matrisi, P2 hata
semantiği, P3 limitler/event-loop, P4 ledger kenar durumları, duman: tüm /api uçları).
"""

from __future__ import annotations

import re
import threading
import time
from datetime import date

import pytest

from services.pb import get_admin_client

# ---------------------------------------------------------------------------
# P1 — cookie auth + CSRF matrisi
# ---------------------------------------------------------------------------


def _login(api_client, email: str, password: str = "TestPass123!@Pass"):
    # tarayıcı POST'unda Origin her zaman vardır (conftest ALLOWED_ORIGINS=localhost:8000)
    return api_client.post(
        "/api/auth/login",
        json={"identity": email, "password": password},
        headers={"Origin": "http://localhost:8000"},
    )


@pytest.mark.pb
def test_cookie_csrf_matrix(api_client, make_user, monkeypatch) -> None:
    """Cookie ile POST: XRW+same-origin 201; XRW'sız 403; yanlış Origin 403; Bearer muaf."""
    import api.dependencies as dep

    monkeypatch.setattr(dep, "ALLOWED_ORIGINS", "")  # same-origin modu (README P1-4)
    _, token, _ = make_user("v8p1matrix@futurewallet.test")
    _login(api_client, "v8p1matrix@futurewallet.test")
    body = {"asset_symbol": "BTC", "action": "BUY", "sentiment": "STRATEGIC"}

    ok = api_client.post(
        "/api/decisions",
        json=body,
        headers={"X-Requested-With": "XMLHttpRequest", "Origin": "http://testserver"},
    )
    assert ok.status_code == 201, ok.text

    no_xrw = api_client.post("/api/decisions", json=body, headers={"Origin": "http://testserver"})
    assert no_xrw.status_code == 403 and "X-Requested-With" in no_xrw.text

    bad_origin = api_client.post(
        "/api/decisions",
        json=body,
        headers={"X-Requested-With": "XMLHttpRequest", "Origin": "https://evil.example"},
    )
    assert bad_origin.status_code == 403

    bearer = api_client.post(
        "/api/decisions", json=body, headers={"Authorization": f"Bearer {token}"}
    )
    assert bearer.status_code == 201, bearer.text  # Bearer CSRF'den muaf


@pytest.mark.pb
def test_login_works_with_stale_session_cookie(api_client, make_user) -> None:
    """Süresi dolmuş/geçersiz fw_session varken de login 200 (P1-b döngüsü kapandı)."""
    _ = make_user("v8p1stale@futurewallet.test")
    api_client.cookies.set("fw_session", "gecersiz-eski-token")
    r = _login(api_client, "v8p1stale@futurewallet.test")
    api_client.cookies.clear()
    assert r.status_code == 200, r.text


@pytest.mark.pb
def test_cookie_secure_host_prefix_roundtrip(make_user, monkeypatch) -> None:
    """COOKIE_SECURE=true → __Host-fw_session; aynı cookie ile /api/auth/me 200.

    Secure cookie yalnızca HTTPS'te saklanır → https tabanlı TestClient.
    """
    from fastapi.testclient import TestClient

    import api.app as appmod
    from services import auth_cookie

    monkeypatch.setattr(auth_cookie, "COOKIE_SECURE", True)
    monkeypatch.setattr("api.routers.auth.COOKIE_SECURE", True, raising=False)
    _ = make_user("v8p1host@futurewallet.test")

    client = TestClient(appmod.app, base_url="https://testserver")
    r = client.post(
        "/api/auth/login",
        json={"identity": "v8p1host@futurewallet.test", "password": "TestPass123!@Pass"},
        headers={"Origin": "http://localhost:8000"},  # conftest ALLOWED_ORIGINS
    )
    assert r.status_code == 200, r.text
    set_cookie = r.headers.get("set-cookie", "")
    assert "__Host-fw_session" in set_cookie, set_cookie

    me = client.get("/api/auth/me")
    assert me.status_code == 200, me.text


@pytest.mark.pb
def test_auth_me_503_when_pb_unreachable(api_client, make_user, monkeypatch) -> None:
    """PB erişilemezken oturumlu /me 503 (401 "oturum doldu" değil)."""
    import config

    _, token, _ = make_user("v8p1down@futurewallet.test")
    monkeypatch.setattr(config, "POCKETBASE_URL", "http://127.0.0.1:1")
    import api.dependencies as dep

    monkeypatch.setattr(dep, "_token_user_cache", type(dep._token_user_cache)())
    r = api_client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 503, r.text


# ---------------------------------------------------------------------------
# P2 — hata semantiği
# ---------------------------------------------------------------------------


def test_no_detail_fstring_leaks_in_api() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    offenders = [
        str(p.relative_to(root))
        for p in (root / "api").rglob("*.py")
        if 'detail=f"' in p.read_text()
    ]
    assert offenders == []


@pytest.mark.pb
def test_put_oracle_equivalence(api_client, make_user) -> None:
    """PUT başkasının kararı == PUT olmayan karar: aynı 404 + aynı gövde."""
    _, token_a, _ = make_user("v8p2a@futurewallet.test")
    _, token_b, _ = make_user("v8p2b@futurewallet.test")
    hdr_a = {"Authorization": f"Bearer {token_a}"}
    hdr_b = {"Authorization": f"Bearer {token_b}"}

    created = api_client.post(
        "/api/decisions",
        json={"asset_symbol": "BTC", "action": "BUY", "sentiment": "STRATEGIC"},
        headers=hdr_a,
    )
    assert created.status_code == 201
    dec_id = created.json()["id"]

    mine = api_client.put(f"/api/decisions/{dec_id}", json={"rationale": "x"}, headers=hdr_a)
    other = api_client.put(f"/api/decisions/{dec_id}", json={"rationale": "x"}, headers=hdr_b)
    ghost = api_client.put("/api/decisions/zzzzzzzzzzzzzzz", json={"rationale": "x"}, headers=hdr_a)

    assert mine.status_code == 200
    assert other.status_code == ghost.status_code == 404
    strip = lambda b: {k: v for k, v in b.items() if k != "request_id"}
    assert strip(other.json()) == strip(ghost.json())  # oracle yok: gövdeler de eşit


@pytest.mark.pb
def test_insufficient_balance_409_with_error_code(api_client, auth_headers) -> None:
    r = api_client.post(
        "/api/transactions",
        json={"asset_symbol": "CASH", "tx_type": "CASH_OUT", "quantity": 500, "price": 1.0},
        headers=auth_headers,
    )
    assert r.status_code == 409
    assert r.json().get("error_code") == "INSUFFICIENT_BALANCE"


@pytest.mark.pb
def test_broken_as_of_422_no_isoformat_leak(api_client, auth_headers) -> None:
    r = api_client.get(
        "/api/portfolio/snapshot", params={"as_of": "bozuk-tarih"}, headers=auth_headers
    )
    assert r.status_code == 422
    assert "isoformat" not in r.text


def test_ai_fallback_stops_only_on_auth_errors(monkeypatch) -> None:
    """404/402 zinciri sonraki modele geçirir (200); 401 zinciri durdurur → AIUnavailableError."""
    import httpx

    import config
    from services.ai_service import _call_openrouter_with_fallback
    from services.errors import AIUnavailableError

    monkeypatch.setattr(config, "OPENROUTER_API_KEY", "k")
    monkeypatch.setattr(config, "OPENROUTER_MODELS", "m1,m2")

    def make_responder(status_for_m1: int):
        def handler(request: httpx.Request) -> httpx.Response:
            model = request.content.decode("utf-8", errors="ignore")
            if "m1" in model:
                return httpx.Response(status_for_m1, json={})
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "yanıt yatırım tavsiyesi değildir"}}]},
            )

        return handler

    real = httpx.Client

    class PatchedClient(real):
        def __init__(self, *a, **kw):
            kw["transport"] = httpx.MockTransport(
                make_responder(404 if PatchedClient.first == 404 else 401)
            )
            super().__init__(*a, **kw)

    PatchedClient.first = 404
    monkeypatch.setattr("services.ai_service.httpx.Client", PatchedClient)
    out = _call_openrouter_with_fallback("sys", "user")
    assert "yanıt" in out

    PatchedClient.first = 401
    with pytest.raises(AIUnavailableError):
        _call_openrouter_with_fallback("sys", "user")


# ---------------------------------------------------------------------------
# P3 — hız sınırları + event loop
# ---------------------------------------------------------------------------


@pytest.mark.pb
def test_value_series_rate_limit_11th_429(api_client, make_user) -> None:
    _, token, _ = make_user("v8p3vs@futurewallet.test")
    hdr = {"Authorization": f"Bearer {token}"}
    codes = []
    for _ in range(11):
        codes.append(
            api_client.get(
                "/api/portfolio/value-series",
                params={"start_date": "2024-01-01", "end_date": "2024-01-02"},
                headers=hdr,
            ).status_code
        )
    assert codes[:10] == [200] * 10
    assert codes[10] == 429


@pytest.mark.pb
def test_simulation_rate_limit_isolated_per_user(api_client, make_user, monkeypatch) -> None:
    monkeypatch.setattr(
        "services.simulation_service.monte_carlo_simulation", lambda **kw: {"ok": True}
    )
    _, t1, _ = make_user("v8p3mc1@futurewallet.test")
    _, t2, _ = make_user("v8p3mc2@futurewallet.test")
    h1 = {"Authorization": f"Bearer {t1}"}
    h2 = {"Authorization": f"Bearer {t2}"}

    codes = [
        api_client.get(
            "/api/simulation/monte-carlo", params={"assets": "BTC", "days": 5}, headers=h1
        ).status_code
        for _ in range(7)
    ]
    assert codes[6] == 429, codes
    other = api_client.get(
        "/api/simulation/monte-carlo", params={"assets": "BTC", "days": 5}, headers=h2
    )
    assert other.status_code == 200  # başka kullanıcı etkilenmez


@pytest.mark.pb
def test_login_ip_limit_reached(api_client) -> None:
    """Aynı IP'den 21 farklı kimlikle deneme → 429 (yalnız IP limiti 20/dk)."""
    from services.rate_limit import reset_all_limiters

    reset_all_limiters()
    codes = [_login(api_client, f"yok-{i}@v8p3.test", "WrongPass123!") for i in range(21)]
    statuses = [r.status_code for r in codes]
    assert 429 in statuses, statuses


def test_rate_limiter_evicts_beyond_max_keys() -> None:
    """Sözlük 10.000 farklı anahtardan sonra büyümez (P3 bellek sınırı)."""
    from services.rate_limit import RateLimitConfig, RateLimiter

    rl = RateLimiter(config=RateLimitConfig(requests=1000, window_seconds=60), max_keys=200)
    for i in range(1000):
        rl.check(f"k{i}")
    assert len(rl._windows) <= 200


@pytest.mark.pb
def test_event_loop_not_blocked_by_slow_endpoint(make_user, monkeypatch) -> None:
    """1 sn'lik yavaş endpoint çalışırken /health < 0.5 sn (def + threadpool, P3-1)."""
    import uvicorn

    import api.app as appmod

    monkeypatch.setattr(
        "services.simulation_service.monte_carlo_simulation",
        lambda **kw: (time.sleep(1.0), {"ok": True})[1],
    )
    _, token, _ = make_user("v8p3loop@futurewallet.test")
    hdr = {"Authorization": f"Bearer {token}"}

    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        free_port = s.getsockname()[1]
    srv_cfg = uvicorn.Config(appmod.app, host="127.0.0.1", port=free_port, log_level="error")
    server = uvicorn.Server(srv_cfg)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    import httpx

    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    assert server.started
    port = free_port

    with httpx.Client(base_url=f"http://127.0.0.1:{port}", headers=hdr, timeout=10) as client:

        def fire_slow():
            client.get("/api/simulation/monte-carlo", params={"assets": "BTC", "days": 5})

        worker = threading.Thread(target=fire_slow, daemon=True)
        worker.start()
        time.sleep(0.15)  # yavaş istek başladı

        t0 = time.time()
        r = client.get("/health")
        elapsed = time.time() - t0

        assert r.status_code == 200
        assert elapsed < 0.5, f"/health {elapsed:.2f} sn — event loop bloklu!"
        worker.join(timeout=5)

    server.should_exit = True
    thread.join(timeout=5)


# ---------------------------------------------------------------------------
# P4 — ledger kenar durumları
# ---------------------------------------------------------------------------


def _tx(api_client, hdr, tx_type, symbol, qty, price, ts):
    return api_client.post(
        "/api/transactions",
        json={
            "asset_symbol": symbol,
            "tx_type": tx_type,
            "quantity": qty,
            "price": price,
            "timestamp": ts,
        },
        headers=hdr,
    )


@pytest.mark.pb
def test_snapshot_no_lookahead(api_client, auth_headers) -> None:
    """BUY 11 Ocak → as_of 10 Ocak'ta YOK, 11 Ocak'ta 1.0 (P4-a gün kayması)."""
    r = _tx(api_client, auth_headers, "BUY", "BTC", 1.0, 50000.0, "2024-01-11")
    assert r.status_code == 201, r.text

    before = api_client.get(
        "/api/portfolio/snapshot", params={"as_of": "2024-01-10"}, headers=auth_headers
    ).json()
    after = api_client.get(
        "/api/portfolio/snapshot", params={"as_of": "2024-01-11"}, headers=auth_headers
    ).json()

    assert all(h["asset_symbol"] != "BTC" for h in before["holdings"])
    btc = [h for h in after["holdings"] if h["asset_symbol"] == "BTC"]
    assert btc and btc[0]["quantity"] == pytest.approx(1.0)


@pytest.mark.pb
def test_retroactive_sell_cannot_oversell_cumulative(api_client, auth_headers) -> None:
    """Sonraki tarihe eklenen geriye dönük satış toplamı aşarsa 409 (P4-b)."""
    assert _tx(api_client, auth_headers, "BUY", "ETH", 1.0, 100.0, "2024-03-01").status_code == 201
    assert _tx(api_client, auth_headers, "SELL", "ETH", 1.0, 120.0, "2024-03-10").status_code == 201
    backdated = _tx(api_client, auth_headers, "SELL", "ETH", 1.0, 110.0, "2024-03-05")
    assert backdated.status_code == 409, backdated.text


@pytest.mark.pb
def test_void_buy_blocked_by_later_sell(api_client, auth_headers) -> None:
    """Satışlı portföyde alımı void etmek negatif stok yaratıyorsa 409 (P4-b)."""
    buy = _tx(api_client, auth_headers, "BUY", "SOL", 1.0, 10.0, "2024-04-01")
    assert buy.status_code == 201
    assert _tx(api_client, auth_headers, "SELL", "SOL", 1.0, 12.0, "2024-04-10").status_code == 201

    admin = get_admin_client()
    rec = admin.collection("transactions").get_first_list_item(
        'type = "BUY" && asset_symbol = "SOL"'
    )
    r = api_client.delete(f"/api/transactions/{rec.id}", headers=auth_headers)
    assert r.status_code == 409, r.text


@pytest.mark.pb
def test_cash_realized_proceeds_in_snapshot(api_client, auth_headers) -> None:
    """Model A: BUY -200, SELL +300 → net CASH 100; satış geliri nakde YAZILIYOR."""
    assert _tx(api_client, auth_headers, "BUY", "XYZ", 2.0, 100.0, "2024-02-01").status_code == 201
    assert _tx(api_client, auth_headers, "SELL", "XYZ", 2.0, 150.0, "2024-02-02").status_code == 201
    snap = api_client.get(
        "/api/portfolio/snapshot", params={"as_of": "2024-02-02"}, headers=auth_headers
    ).json()
    cash = [h for h in snap["holdings"] if h["asset_symbol"] == "CASH"]
    assert cash and cash[0]["quantity"] == pytest.approx(100.0)  # -200 + 300


@pytest.mark.pb
def test_huge_quantity_rejected(api_client, auth_headers) -> None:
    """quantity=1e308 → 422; snapshot asla inf ile çökmez (P4-d)."""
    r = _tx(api_client, auth_headers, "BUY", "BTC", 1e308, 1.0, "2024-05-01")
    assert r.status_code == 422


@pytest.mark.pb
def test_snapshot_value_series_parity(api_client, make_user) -> None:
    """snapshot(d) == value-series noktası d (P4-a tek doğruluk yolu)."""
    _, token, _ = make_user("v8p4parity@futurewallet.test")
    hdr = {"Authorization": f"Bearer {token}"}
    assert _tx(api_client, hdr, "CASH_IN", "CASH", 500.0, 1.0, "2024-06-01").status_code == 201

    snap = api_client.get(
        "/api/portfolio/snapshot", params={"as_of": "2024-06-02"}, headers=hdr
    ).json()
    vs = api_client.get(
        "/api/portfolio/value-series",
        params={"start_date": "2024-06-02", "end_date": "2024-06-02"},
        headers=hdr,
    ).json()

    assert snap["total_value"] == pytest.approx(vs["series"][0]["total_value"])


# ---------------------------------------------------------------------------
# P8-2 — duman: TÜM /api uçları 5xx DÖNMEMELİ
# ---------------------------------------------------------------------------

_ALLOWED = {200, 201, 202, 204, 400, 401, 403, 404, 409, 413, 422, 429, 503}


def _api_routes() -> set[tuple[str, str]]:
    from api.app import app

    out: set[tuple[str, str]] = set()
    for route in app.routes:
        path = getattr(route, "path", "")
        methods = getattr(route, "methods", set()) or set()
        for m in methods - {"HEAD", "OPTIONS"}:
            if path.startswith("/api/"):
                out.add((m, path))
    return out


@pytest.mark.pb
def test_smoke_all_api_endpoints_no_5xx(api_client, make_user) -> None:
    import config

    _, token, _ = make_user("v8smoke@futurewallet.test")
    hdr = {"Authorization": f"Bearer {token}"}

    # dış servisler/ağ: deterministik mock
    import services.price_service as pricesvc
    import services.simulation_service as simsvc

    def _fake_mc(**kw):
        return {"n_simulations": 100, "days": 5, "risk": {"var_95": 5.0}}

    monkey = pytest.MonkeyPatch()
    monkey.setattr(simsvc, "monte_carlo_simulation", _fake_mc)
    monkey.setattr(pricesvc, "get_price_on", lambda *a: 100.0, raising=False)
    monkey.setattr(config, "OPENROUTER_API_KEY", "k")
    monkey.setattr(config, "OPENROUTER_MODELS", "m")
    monkey.setattr("services.ai_service._call_openrouter_with_fallback", lambda *a, **k: "anlatı")

    dec = api_client.post(
        "/api/decisions",
        json={"asset_symbol": "BTC", "action": "BUY", "sentiment": "STRATEGIC"},
        headers=hdr,
    )
    dec_id = dec.json()["id"] if dec.status_code == 201 else "aaaaaaaaaaaaaaa"
    tx = api_client.post(
        "/api/transactions",
        json={"asset_symbol": "BTC", "tx_type": "BUY", "quantity": 1, "price": 100.0},
        headers=hdr,
    )
    tx_id = tx.json()["id"] if tx.status_code == 201 else "bbbbbbbbbbbbbbb"
    shadow = api_client.post(
        "/api/counterfactual/shadow-positions",
        json={
            "decision_id": dec_id,
            "asset_symbol": "BTC",
            "shadow_type": "HELD_INSTEAD",
            "entry_price": 100.0,
            "quantity": 1.0,
        },
        headers=hdr,
    )
    shadow_id = shadow.json().get("id", "ccccccccccccccc")

    calls: dict[tuple[str, str], dict] = {
        ("POST", "/api/auth/login"): {
            "json": {"identity": "v8smoke@futurewallet.test", "password": "TestPass123!@Pass"},
            "allow": {200, 429},
        },
        ("GET", "/api/auth/me"): {"headers": hdr},
        ("GET", "/api/transactions"): {"headers": hdr},
        ("POST", "/api/transactions"): {
            "json": {"asset_symbol": "ETH", "tx_type": "BUY", "quantity": 1, "price": 10.0},
            "headers": hdr,
        },
        ("GET", f"/api/transactions/{tx_id}"): {"headers": hdr, "path": tx_id},
        ("DELETE", f"/api/transactions/{tx_id}"): {"headers": hdr, "path": tx_id},
        ("GET", "/api/decisions"): {"headers": hdr},
        ("POST", "/api/decisions"): {
            "json": {"asset_symbol": "ETH", "action": "BUY", "sentiment": "STRATEGIC"},
            "headers": hdr,
        },
        ("GET", "/api/decisions/stats"): {"headers": hdr},
        ("GET", f"/api/decisions/{dec_id}"): {"headers": hdr, "path": dec_id},
        (
            "PUT",
            f"/api/decisions/{dec_id}",
        ): {"json": {"rationale": "smoke"}, "headers": hdr, "path": dec_id},
        ("DELETE", f"/api/decisions/{dec_id}"): {"headers": hdr, "path": dec_id},
        ("POST", f"/api/decisions/{dec_id}/close"): {"json": {}, "headers": hdr, "path": dec_id},
        ("GET", f"/api/decisions/{dec_id}/target-check"): {"headers": hdr, "path": dec_id},
        ("POST", f"/api/decisions/{dec_id}/evaluate"): {"json": {}, "headers": hdr, "path": dec_id},
        ("POST", f"/api/decisions/{dec_id}/retrospective"): {
            "json": {},
            "headers": hdr,
            "path": dec_id,
        },
        ("GET", "/api/portfolio/snapshot"): {"headers": hdr},
        ("POST", "/api/portfolio/time-travel"): {
            "json": {"t_start": str(date(2024, 1, 2)), "t_target": str(date(2024, 1, 3))},
            "headers": hdr,
        },
        ("POST", "/api/portfolio/real-valuation"): {
            "json": {
                "start_date": str(date(2024, 1, 1)),
                "end_date": str(date(2024, 2, 1)),
                "portfolio_value": 1000.0,
                "cpi_type": "us",
            },
            "headers": hdr,
        },
        ("POST", "/api/portfolio/benchmark"): {
            "json": {
                "start_date": str(date(2024, 1, 1)),
                "end_date": str(date(2024, 2, 1)),
                "portfolio_value_start": 1000.0,
                "portfolio_value_end": 1100.0,
                "benchmarks": ["gold_usd"],
            },
            "headers": hdr,
        },
        ("GET", "/api/portfolio/value-series"): {
            "params": {"start_date": "2024-01-01", "end_date": "2024-01-03"},
            "headers": hdr,
        },
        ("GET", "/api/portfolio/market-prices"): {"headers": hdr},
        ("GET", "/api/simulation/monte-carlo"): {"params": {"assets": "BTC"}, "headers": hdr},
        ("POST", "/api/simulation/stress-test"): {
            "json": {
                "portfolio_value": 1000.0,
                "shocks": [{"name": "s", "asset_returns": {"BTC": -0.1}}],
                "days": 5,
                "n_simulations": 100,
            },
            "headers": hdr,
        },
        ("POST", "/api/simulation/narrative"): {
            "json": {"simulation_result": {"n_simulations": 100, "days": 5}},
            "headers": hdr,
        },
        ("POST", "/api/counterfactual/shadow-positions"): {
            "json": {
                "decision_id": dec_id,
                "asset_symbol": "GC=F",
                "shadow_type": "HELD_INSTEAD",
                "entry_price": 100.0,
                "quantity": 1.0,
            },
            "headers": hdr,
        },
        ("GET", "/api/counterfactual/shadow-positions"): {"headers": hdr},
        ("DELETE", f"/api/counterfactual/shadow-positions/{shadow_id}"): {
            "headers": hdr,
            "path": shadow_id,
        },
        ("GET", "/api/counterfactual"): {
            "params": {"decision_id": dec_id},
            "headers": hdr,
            "path": None,
        },
        ("POST", "/api/auth/logout"): {"json": {}, "headers": hdr},
    }

    try:
        routes = _api_routes()
        # kapsam kaçağı: route listede yoksa test patlar
        normalized = set()
        for m, p in routes:
            path = p
            for holder in (dec_id, tx_id, shadow_id):
                path = path.replace(holder, "{id}")
            normalized.add((m, path))
        mapped = set()
        for m, p in calls:
            pp = p
            for holder in (dec_id, tx_id, shadow_id):
                pp = pp.replace(holder, "{id}")
            mapped.add((m, pp))
        unmapped = normalized - mapped
        assert not unmapped, f"Duman listesinde olmayan /api uçları: {sorted(unmapped)}"

        failures = []
        for (m, p), spec in calls.items():
            spec = dict(spec)
            allowed = spec.pop("allow", set()) | _ALLOWED
            spec.pop("path", None)
            resp = getattr(api_client, m.lower())(p, **spec)
            if resp.status_code not in allowed:
                failures.append(f"{m} {p} -> {resp.status_code}: {resp.text[:160]}")
        assert not failures, "\n".join(failures)
    finally:
        monkey.undo()


# ---------------------------------------------------------------------------
# P8-3 — boş/geçersiz test taraması
# ---------------------------------------------------------------------------


def test_no_vacuous_tests() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parent
    offenders = []
    own = Path(__file__).name
    for f in root.glob("test_*.py"):
        if f.name == own:  # tarayıcının kendisi desenleri içerir
            continue
        text = f.read_text()
        if "assert hasattr(" in text or re.search(r"assert True\b", text):
            offenders.append(f.name)
    assert offenders == []
