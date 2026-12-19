"""v8 Prompt 6 regresyonları: ortak girdi doğrulama (Symbol/PBId/tarih/para birimi/step).

Simülasyon çekirdeği mock'lu (ağ/CPU yok); PB gerçek. P6 öncesi: regex'siz assets, patternsiz
path ID'ler, str tarih query'leri (bozuk tarih 500 ya da sessiz 200), 400-nokta döngü SONRASI.
"""

from __future__ import annotations

from datetime import date

import pytest

from api.routers.portfolio import _generate_dates, _validate_date_range

ALL_ID_ENDPOINTS = [
    ("put", "/api/decisions/bozuk_id"),
    ("delete", "/api/decisions/bozuk_id"),
    ("post", "/api/decisions/bozuk_id/close"),
    ("get", "/api/decisions/bozuk_id/target-check"),
    ("post", "/api/decisions/bozuk_id/evaluate"),
    ("post", "/api/decisions/bozuk_id/retrospective"),
    ("delete", "/api/counterfactual/shadow-positions/bozuk_id"),
]


# ---------------------------------------------------------------------------
# Path ID matrisi: tüm endpoint'lerde tutarlı 422
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("method,path", ALL_ID_ENDPOINTS)
@pytest.mark.pb
def test_path_id_rejects_malformed(api_client, auth_headers, method, path) -> None:
    kwargs = {"json": {}} if method in ("post", "put") else {}
    resp = getattr(api_client, method)(path, headers=auth_headers, **kwargs)
    assert resp.status_code == 422, f"{method.upper()} {path} -> {resp.status_code}"


# ---------------------------------------------------------------------------
# Monte Carlo assets doğrulaması
# ---------------------------------------------------------------------------

_MC = "services.simulation_service.monte_carlo_simulation"


@pytest.mark.pb
def test_monte_carlo_rejects_invalid_symbols(api_client, auth_headers, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(_MC, lambda **kw: calls.append(kw) or {})

    resp = api_client.get(
        "/api/simulation/monte-carlo",
        params={"assets": "BTC,<script>alert(1)</script>,../../etc/passwd"},
        headers=auth_headers,
    )

    assert resp.status_code == 422
    assert calls == []  # doğrulama servisten ÖNCE


@pytest.mark.pb
def test_monte_carlo_dedups_and_accepts_regex_symbols(
    api_client, auth_headers, monkeypatch
) -> None:
    captured = {}

    def fake_mc(**kw):
        captured.update(kw)
        return {"ok": True}

    monkeypatch.setattr(_MC, fake_mc)

    resp = api_client.get(
        "/api/simulation/monte-carlo",
        params={"assets": "BTC,btc,ETH,GC=F", "days": 21, "simulations": 100},
        headers=auth_headers,
    )

    assert resp.status_code == 200
    assert [a["symbol"] for a in captured["asset_list"]] == ["BTC", "ETH", "GC=F"]


@pytest.mark.pb
def test_monte_carlo_max_15_symbols(api_client, auth_headers, monkeypatch) -> None:
    monkeypatch.setattr(_MC, lambda **kw: {})
    syms = ",".join(f"SYM{i}" for i in range(16))
    resp = api_client.get(
        "/api/simulation/monte-carlo", params={"assets": syms}, headers=auth_headers
    )
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Snapshot / transactions / list query tipleri
# ---------------------------------------------------------------------------


@pytest.mark.pb
def test_snapshot_bad_date_and_currency_422(api_client, auth_headers) -> None:
    r1 = api_client.get(
        "/api/portfolio/snapshot", params={"as_of": "bozuk-tarih"}, headers=auth_headers
    )
    r2 = api_client.get(
        "/api/portfolio/snapshot", params={"base_currency": "EUR"}, headers=auth_headers
    )
    assert r1.status_code == 422 and r2.status_code == 422
    assert "isoformat" not in r1.text  # iç hata ayrıntısı sızmaz


@pytest.mark.pb
def test_transactions_typed_filters(api_client, auth_headers) -> None:
    bad_date = api_client.get(
        "/api/transactions", params={"start_date": "xx"}, headers=auth_headers
    )
    bad_type = api_client.get(
        "/api/transactions", params={"tx_type": "MAGIC"}, headers=auth_headers
    )
    bad_sym = api_client.get(
        "/api/transactions", params={"asset_symbol": "<img>"}, headers=auth_headers
    )
    good = api_client.get(
        "/api/transactions",
        params={"start_date": "2024-01-01", "end_date": "2024-02-01", "tx_type": "BUY"},
        headers=auth_headers,
    )
    assert bad_date.status_code == 422
    assert bad_type.status_code == 422
    assert bad_sym.status_code == 422
    assert good.status_code == 200


@pytest.mark.pb
def test_decisions_list_typed_filters(api_client, auth_headers) -> None:
    r1 = api_client.get("/api/decisions", params={"sentiment": "LOL"}, headers=auth_headers)
    r2 = api_client.get(
        "/api/decisions", params={"asset_symbol": "bad symbol!"}, headers=auth_headers
    )
    r3 = api_client.get("/api/decisions", params={"sentiment": "FOMO"}, headers=auth_headers)
    assert r1.status_code == 422
    assert r2.status_code == 422
    assert r3.status_code == 200


# ---------------------------------------------------------------------------
# value-series: 20 yıl + 400 nokta DÖNGÜDEN ÖNCE, tipli step/currency
# ---------------------------------------------------------------------------


@pytest.mark.pb
def test_value_series_20y_rejected_before_any_loop(api_client, auth_headers, monkeypatch) -> None:
    called = []
    monkeypatch.setattr(
        "services.ledger_service.get_portfolio_snapshots",
        lambda **kw: called.append(kw) or {},
    )

    resp = api_client.get(
        "/api/portfolio/value-series",
        params={"start_date": "2000-01-01", "end_date": "2024-01-01"},
        headers=auth_headers,
    )

    assert resp.status_code == 422
    assert "20 yıl" in resp.text
    assert called == []  # snapshot döngüsüne hiç girilmedi


@pytest.mark.pb
def test_value_series_400_points_rejected_before_loop(
    api_client, auth_headers, monkeypatch
) -> None:
    called = []
    monkeypatch.setattr(
        "services.ledger_service.get_portfolio_snapshots",
        lambda **kw: called.append(kw) or {},
    )

    resp = api_client.get(
        "/api/portfolio/value-series",
        params={"start_date": "2020-01-01", "end_date": "2023-01-01", "step": "daily"},
        headers=auth_headers,
    )

    assert resp.status_code == 422
    assert called == []


@pytest.mark.pb
def test_value_series_bad_step_and_currency(api_client, auth_headers) -> None:
    r1 = api_client.get(
        "/api/portfolio/value-series",
        params={"start_date": "2024-01-01", "step": "hourly"},
        headers=auth_headers,
    )
    r2 = api_client.get(
        "/api/portfolio/value-series",
        params={"start_date": "2024-01-01", "base_currency": "EUR"},
        headers=auth_headers,
    )
    assert r1.status_code == 422 and r2.status_code == 422


@pytest.mark.pb
def test_value_series_happy_path_small_range(api_client, make_user) -> None:
    _, token, _ = make_user("p6vs@futurewallet.test")
    headers = {"Authorization": f"Bearer {token}"}

    resp = api_client.get(
        "/api/portfolio/value-series",
        params={"start_date": "2024-01-01", "end_date": "2024-01-05"},
        headers=headers,
    )

    assert resp.status_code == 200
    body = resp.json()
    assert len(body["series"]) == 5  # 1-5 Ocak daily = 5 nokta
    assert body["series"][0]["date"].startswith("2024-01-01")


# ---------------------------------------------------------------------------
# Birim: takvim ayı + aralık doğrulayıcıları
# ---------------------------------------------------------------------------


def test_generate_dates_monthly_is_calendar_month() -> None:
    # 31 Ocak -> 29 Şubat (2024 artık yıl; 30 günlük sahte adım 2 Mart verirdi) -> 15 Mart yok
    dates = _generate_dates(date(2024, 1, 31), date(2024, 3, 15), "monthly")
    assert dates == [date(2024, 1, 31), date(2024, 2, 29)]


def test_generate_dates_daily_exact() -> None:
    dates = _generate_dates(date(2024, 1, 1), date(2024, 1, 5), "daily")
    assert len(dates) == 5 and dates[2] == date(2024, 1, 3)


def test_validate_date_range_rules() -> None:
    from fastapi import HTTPException

    with pytest.raises(HTTPException):
        _validate_date_range(date(1899, 1, 1), None)
    with pytest.raises(HTTPException):
        _validate_date_range(date(2024, 5, 1), date(2024, 1, 1))  # start > end
    start, end = _validate_date_range(date(2024, 1, 1), None)
    assert start == date(2024, 1, 1) and end >= start
