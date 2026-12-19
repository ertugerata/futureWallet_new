"""v8 Prompt 7 regresyonları: ölü kod yok, tek CurrentUser/IP çözümleyici, config senkronu,
/health gerçek PB yoklaması (503), production cookie zorlaması, print yok."""

from __future__ import annotations

import re
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# 1-3: tekil sınımlar + ölü kod yok
# ---------------------------------------------------------------------------


def test_single_currentuser_and_ip_resolver() -> None:
    api_files = list((ROOT / "api").rglob("*.py"))
    cu_defs = [
        f for f in api_files if re.search(r"^class CurrentUser\b", f.read_text(), re.MULTILINE)
    ]
    ip_defs = [
        f for f in api_files if re.search(r"^def get_client_ip\b", f.read_text(), re.MULTILINE)
    ]
    assert [f.name for f in cu_defs] == ["schemas.py"]
    assert [f.name for f in ip_defs] == ["dependencies.py"]


@pytest.mark.parametrize("module_path", ["api.app", "api.dependencies", "services.pb", "web_app"])
def test_dead_symbols_removed(module_path: str) -> None:
    __import__(module_path)
    import importlib

    mod = importlib.import_module(module_path)
    for dead in (
        "_RetryingPocketBase",
        "RateLimitHeadersMiddleware",
        "_RETRO_RATE_LIMITS",
        "_SchedulerProxy",
        "mount_web",
        "check_ai_rate_limit_dependency",
    ):
        assert not hasattr(mod, dead), f"{module_path}.{dead} hâlâ var"


def test_no_print_or_notimplemented_in_api_services() -> None:
    bad = []
    for f in list((ROOT / "api").rglob("*.py")) + list((ROOT / "services").rglob("*.py")):
        text = f.read_text()
        if re.search(r"^\s*print\(", text, re.MULTILINE) or "NotImplementedError" in text:
            bad.append(str(f.relative_to(ROOT)))
    assert bad == []


# ---------------------------------------------------------------------------
# 4: config.py ↔ .env.example ↔ docker-compose senkronu
# ---------------------------------------------------------------------------


def _config_env_keys() -> set[str]:
    text = (ROOT / "config.py").read_text()
    return set(re.findall(r'environ\.get\(\s*"([A-Z0-9_]+)"', text))


def _env_example_keys() -> set[str]:
    text = (ROOT / ".env.example").read_text()
    return {
        line.split("=", 1)[0].strip()
        for line in text.splitlines()
        if re.match(r"^[A-Z][A-Z0-9_]*=", line)
    }


def _compose_app_env_keys() -> set[str]:
    text = (ROOT / "docker-compose.yml").read_text()
    block = text.split("futurewallet:", 1)[1]
    return set(re.findall(r"^\s+- ([A-Z0-9_]+)=", block, re.MULTILINE))


def test_env_example_keys_match_config() -> None:
    cfg = _config_env_keys()
    ex = _env_example_keys()
    assert cfg - ex == set(), f".env.example'da eksik: {sorted(cfg - ex)}"
    assert ex - cfg == set(), f".env.example'da config'de olmayan var: {sorted(ex - cfg)}"


def test_compose_app_env_subset_of_config() -> None:
    cfg = _config_env_keys()
    comp = _compose_app_env_keys()
    assert comp - cfg == set(), f"compose, config'de olmayan env geçiyor: {sorted(comp - cfg)}"


# ---------------------------------------------------------------------------
# 5: /health — PB up: 200 pb:ok hızlı; PB down: 503 degraded
# ---------------------------------------------------------------------------


@pytest.mark.pb
def test_health_ok_fast_when_pb_up(api_client, pb_server) -> None:
    t0 = time.time()
    r = api_client.get("/health")
    assert r.status_code == 200
    assert r.json()["pb"] == "ok"
    assert time.time() - t0 < 0.5


@pytest.mark.pb
def test_health_503_when_pb_down(api_client, pb_server, monkeypatch) -> None:
    monkeypatch.setattr("api.app.POCKETBASE_URL", "http://127.0.0.1:1")  # kapalı port
    r = api_client.get("/health")
    assert r.status_code == 503
    assert r.json() == {"status": "degraded", "pb": "down"}


# ---------------------------------------------------------------------------
# 4 (APP_ENV): production + COOKIE_SECURE=false → açılışta hata
# ---------------------------------------------------------------------------


@pytest.mark.pb
def test_production_requires_secure_cookie(monkeypatch) -> None:
    from fastapi.testclient import TestClient

    import api.app as appmod
    import config

    monkeypatch.setattr(config, "APP_ENV", "production")
    monkeypatch.setattr(config, "COOKIE_SECURE", False)
    with pytest.raises(RuntimeError, match="COOKIE_SECURE"):
        with TestClient(appmod.app):
            pass


# ---------------------------------------------------------------------------
# 8: requirements ayrımı — üretim dosyasında test aracı yok
# ---------------------------------------------------------------------------


def test_requirements_split() -> None:
    prod = (ROOT / "requirements.txt").read_text()
    dev = (ROOT / "requirements-dev.txt").read_text()
    for tool in ("pytest", "pip-audit", "ruff", "mypy", "bandit"):
        assert not re.search(rf"^{tool}==", prod, re.MULTILINE), f"{tool} üretimde var"
        assert re.search(rf"^{tool}==", dev, re.MULTILINE), f"{tool} dev'de yok"


def test_dockerfile_installs_prod_only() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text()
    assert "-r requirements.txt" in dockerfile
    assert "requirements-dev" not in dockerfile


# ---------------------------------------------------------------------------
# 7 (doc): README tablosu config anahtarlarını içerir
# ---------------------------------------------------------------------------


def test_readme_documents_all_env_keys() -> None:
    readme = (ROOT / "README.md").read_text()
    missing = [k for k in sorted(_config_env_keys()) if k not in readme]
    assert missing == [], f"README'de geçmeyen env değişkenleri: {missing}"


def test_ci_uses_dev_requirements_and_audits_both() -> None:
    """CI: dev requirements + pip-audit hem prod hem dev dosyasına uygulanmalı."""
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert ci.count("requirements-dev.txt") >= 3
    assert "pip-audit -r requirements.txt" in ci
    assert "pip-audit -r requirements-dev.txt" in ci
