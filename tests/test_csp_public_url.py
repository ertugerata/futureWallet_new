"""v8 P7: UI yalnızca kendi origin'ine istek atar; CSP connect-src 'self' olmalı,
PB (pocketbase:8090 / POCKETBASE_URL) ve OpenRouter origin'leri connect-src'de YER
ALMAZ — sunucu taraflı çağrılar CSP'yi ilgilendirmez."""

from __future__ import annotations

import pytest

import config as cfg


@pytest.mark.pb
def test_csp_connect_src_self_only_no_pb_no_openrouter(api_client, pb_server, monkeypatch) -> None:
    # servis-içi PB URL docker-internal ad bile olsa CSP'ye sızmamalı
    monkeypatch.setattr(cfg, "POCKETBASE_URL", "http://pocketbase:8090")

    r = api_client.get("/web/login")
    assert r.status_code == 200
    csp = r.headers["content-security-policy"]

    assert "connect-src 'self'" in csp
    assert "pocketbase" not in csp
    assert "openrouter.ai" not in csp


@pytest.mark.pb
def test_pages_have_no_browser_pb_reference(api_client, pb_server) -> None:
    for path in ("/web/login", "/web/", "/web/decisions/new"):
        html = api_client.get(path).text
        assert 'name="pb-base"' not in html, path
        assert "pocketbase:8090" not in html, path
