"""
PocketBase İstemci Katmanı (Prompt 5)
======================================
PocketBase Python SDK (v0.17.3) senkron istemci sarmalayıcısı.

Fonksiyonlar:
  - get_admin_client(): Arka plan ve admin işlemleri için superuser istemcisi (thread-safe, auto-refresh).
  - get_user_client(token): İstek bazlı, kullanıcı JWT'si ile yetkilendirilmiş istemci.
  - CRUD yardımcıları: list_all, get_one, create_record, update_record, delete_record.
  - verify_collections(): Gerekli koleksiyonların varlığını doğrular.
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
import time
from typing import Any

import httpx
from pocketbase import PocketBase
from pocketbase.models.record import Record

import config

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# PocketBase Bağlantı Hataları (Prompt 4)
# ---------------------------------------------------------------------------


class PocketBaseUnavailableError(Exception):
    """PocketBase erişilemez (ağ hatası, timeout, 5xx) — hassas bilgi içermez."""

    def __init__(
        self, message: str = "PocketBase şu anda erişilemiyor", *, original: Exception | None = None
    ):
        super().__init__(message)
        self.original = original


class PocketBaseAuthError(Exception):
    """PocketBase kimlik doğrulama hatası (401, 403) — token yenileme gerekli."""

    pass


# ---------------------------------------------------------------------------
# Admin Client: Otomatik Re-auth + Exponential Backoff (Prompt 4)
# ---------------------------------------------------------------------------

_admin_lock = threading.Lock()
_reauth_lock = asyncio.Lock()
_admin_client: "PocketBase | None" = None
_admin_client_sync: "PocketBase | None" = None  # sync wrapper için


class _RetryingPocketBase:
    """PocketBase istemcisi için retry wrapper (401 re-auth, exponential backoff)."""

    def __init__(self, client: "PocketBase"):
        self._client = client
        self._max_retries = 3
        self._base_delay = 0.5  # saniye

    def _is_retryable_status(self, status: int) -> bool:
        return status == 401 or status >= 500

    def _is_network_error(self, exc: Exception) -> bool:
        return isinstance(exc, (httpx.TimeoutException, httpx.ConnectError, httpx.ReadTimeout))

    async def _reauth_if_needed(self) -> None:
        """401 alırsa admin client'ı yeniden authenticate et (tek seferlik, kilitli)."""
        async with _reauth_lock:
            # Başka bir task zaten re-auth olmuş olabilir, tekrar dene
            try:
                self._client.collection("_superusers").auth_with_password(
                    config.POCKETBASE_EMAIL, config.POCKETBASE_PASSWORD
                )
                logger.info("PocketBase admin re-auth başarılı")
            except Exception as exc:
                logger.error("PocketBase admin re-auth başarısız: %s", exc)
                raise PocketBaseAuthError("Admin kimlik doğrulaması yenilenemedi") from exc

    def _request_with_retry(self, method: str, url: str, **kwargs) -> httpx.Response:
        """Sync wrapper için retry logic (threading compatible)."""
        last_exc: Exception | None = None
        for attempt in range(self._max_retries):
            try:
                # httpx client kullan (PocketBase SDK internal)
                # Doğrudan SDK metodlarını çağırıyoruz, hata durumunda retry
                raise NotImplementedError("Sync retry wrapper needs SDK method interception")
            except Exception as exc:
                last_exc = exc
                if self._is_network_error(exc) or (
                    hasattr(exc, "response") and self._is_retryable_status(exc.response.status_code)
                ):
                    if attempt < self._max_retries - 1:
                        delay = self._base_delay * (2**attempt)
                        logger.warning(
                            "PocketBase isteği başarısız (deneme %d/%d), %.1fs bekleniyor: %s",
                            attempt + 1,
                            self._max_retries,
                            delay,
                            exc,
                        )
                        time.sleep(delay)
                        continue
                # Retry edilemezse veya son denemeyse fırlat
                if self._is_network_error(exc):
                    raise PocketBaseUnavailableError(
                        "PocketBase bağlantı hatası", original=exc
                    ) from exc
                raise

        raise PocketBaseUnavailableError("Maksimum deneme sayısı aşıldı", original=last_exc)

    async def _arequest_with_retry(self, method: str, url: str, **kwargs) -> httpx.Response:
        """Async retry logic."""
        last_exc: Exception | None = None
        for attempt in range(self._max_retries):
            try:
                raise NotImplementedError("Async retry wrapper needs SDK method interception")
            except Exception as exc:
                last_exc = exc
                is_retryable = self._is_network_error(exc) or (
                    hasattr(exc, "response") and self._is_retryable_status(exc.response.status_code)
                )
                if is_retryable and hasattr(exc, "response") and exc.response.status_code == 401:
                    # 401 ise re-auth dene
                    await self._reauth_if_needed()
                    # Re-auth sonrası aynı denemeyi tekrar et (retry sayısını artırma)
                    continue
                if is_retryable and attempt < self._max_retries - 1:
                    delay = self._base_delay * (2**attempt)
                    logger.warning(
                        "PocketBase isteği başarısız (deneme %d/%d), %.1fs bekleniyor: %s",
                        attempt + 1,
                        self._max_retries,
                        delay,
                        exc,
                    )
                    await asyncio.sleep(delay)
                    continue
                if self._is_network_error(exc):
                    raise PocketBaseUnavailableError(
                        "PocketBase bağlantı hatası", original=exc
                    ) from exc
                raise

        raise PocketBaseUnavailableError("Maksimum deneme sayısı aşıldı", original=last_exc)


def _create_admin_client() -> "PocketBase":
    """Yeni admin client oluştur ve authenticate et."""
    from pocketbase import PocketBase

    client = PocketBase(config.POCKETBASE_URL)
    client.collection("_superusers").auth_with_password(
        config.POCKETBASE_EMAIL, config.POCKETBASE_PASSWORD
    )
    return client


def get_admin_client() -> "PocketBase":
    """Superuser istemcisi (thread-safe singleton, otomatik token yenileme + retry).

    Guards against admin client being polluted with user tokens by verifying
    the authenticated model belongs to _superusers collection. If not, re-auths.
    """
    global _admin_client
    with _admin_lock:
        if _admin_client is None or _admin_client.base_url != config.POCKETBASE_URL:
            _admin_client = _create_admin_client()
        elif not _admin_client.auth_store.is_valid:
            try:
                _admin_client.collection("_superusers").auth_with_password(
                    config.POCKETBASE_EMAIL, config.POCKETBASE_PASSWORD
                )
            except Exception as exc:
                logger.error("PocketBase superuser kimlik doğrulaması başarısız: %s", exc)
                _admin_client = _create_admin_client()
        else:
            # Defense in depth: verify the auth_store.model is a superuser record
            # If it's a user record (from login pollution), force re-auth as superuser
            try:
                model = _admin_client.auth_store.model
                if model is not None:
                    # Check collection name - PocketBase stores it in model.collection_name or similar
                    collection_name = getattr(model, "collection_name", None)
                    if collection_name is None and hasattr(model, "collectionId"):
                        # Fallback: try to infer from collectionId
                        pass
                    if collection_name != "_superusers":
                        logger.warning(
                            "Admin client polluted with non-superuser token (collection: %s), re-authing",
                            collection_name,
                        )
                        _admin_client.collection("_superusers").auth_with_password(
                            config.POCKETBASE_EMAIL, config.POCKETBASE_PASSWORD
                        )
            except Exception:
                # If we can't verify, assume it's fine (don't block on check failure)
                pass
        return _admin_client


# Geriye dönük uyumluluk için alias
get_client = get_admin_client

# ---------------------------------------------------------------------------
# PocketBase Filter Injection Koruması (Prompt 1)
# ---------------------------------------------------------------------------
# PocketBase filter söz dizimi: `field = 'value'` veya `field ~ 'value'`
# Tek tırnak (') ve ters eğik çizgi (\) kaçırılmalıdır.
# Alan adları sadece [a-zA-Z0-9_.] karakterlerini içerebilir.

_FIELD_NAME_RE = re.compile(r"^[a-zA-Z0-9_.]+$")

# Kullanıcı verisi içeren koleksiyonlar (user filtresi zorunlu)
_USER_SCOPED_COLLECTIONS = frozenset({"transactions", "decisions", "shadow_portfolios"})


def _format_filter_value(value: Any) -> str:
    """Format a value for PocketBase filter syntax."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    # String: escape and wrap in single quotes
    s = str(value)
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in s):
        raise ValueError("Filter value contains control characters")
    escaped = s.replace("\\", "\\\\").replace("'", "\\'")
    return f"'{escaped}'"


def pb_escape(value: Any) -> str:
    """PocketBase filter değeri için güvenli kaçırma (string değerler için).

    - Backslash -> double backslash
    - Tek tırnak (') -> escaped single quote
    - None veya kontrol karakterleri -> ValueError

    Not: Bu fonksiyon sadece string değerler için tasarlanmıştır.
    Diğer tipler (bool, int, float, None) için _format_filter_value kullanın.
    """
    if value is None:
        raise ValueError("Filter value cannot be None")
    if not isinstance(value, str):
        raise TypeError("pb_escape only accepts string values")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError("Filter value contains control characters")
    return value.replace("\\", "\\\\").replace("'", "\\'")


def pb_eq(field: str, value: Any) -> str:
    """Güvenli eşitlik filtresi: `field = formatted_value`."""
    if not _FIELD_NAME_RE.match(field):
        raise ValueError(f"Invalid field name: {field!r}")
    return f"{field} = {_format_filter_value(value)}"


def pb_compare(field: str, operator: str, value: Any) -> str:
    """Güvenli karşılaştırma filtresi: `field operator formatted_value`.

    Desteklenen operatörler: =, !=, >, >=, <, <=, ~
    """
    valid_ops = {"=", "!=", ">", ">=", "<", "<=", "~"}
    if operator not in valid_ops:
        raise ValueError(f"Invalid operator: {operator!r}. Valid: {valid_ops}")
    if not _FIELD_NAME_RE.match(field):
        raise ValueError(f"Invalid field name: {field!r}")
    return f"{field} {operator} {_format_filter_value(value)}"


def pb_filter(conditions: list[str]) -> str:
    """Koşulları ` && ` ile birleştirerek güvenli filter string'i üretir."""
    if not conditions:
        raise ValueError("Filter conditions cannot be empty")
    return " && ".join(conditions)


def ensure_user_filter(filter_str: str, user_id: str) -> str:
    """Filter string'inin `user = '<user_id>'` koşulunu içerdiğini doğrular.

    Eğer yoksa, başına ekler. Bu fonksiyon yalnızca kullanıcı kapsamlı
    koleksiyonlar (transactions, decisions, shadow_portfolios) için
    çağrılmalıdır.
    """
    user_cond = pb_eq("user", user_id)
    # Zaten user filtresi var mı kontrol et (basit contains yeterli)
    if "user =" in filter_str:
        # Mevcut user filtresinin doğru user_id için olduğunu doğrula
        m = re.search(r"user\s*=\s*'([^']*)'", filter_str)
        if m and m.group(1) != user_id:
            raise ValueError(f"Filter user mismatch: expected {user_id}, got {m.group(1)}")
        return filter_str
    return pb_filter([user_cond, filter_str])


REQUIRED_COLLECTIONS = (
    "transactions",
    "decisions",
    "shadow_portfolios",
    "macro_data",
    "price_history",
)


def get_user_client(token: str) -> PocketBase:
    """Belirli bir kullanıcının JWT token'ı ile yetkilendirilmiş PocketBase istemcisi."""
    client = PocketBase(config.POCKETBASE_URL)
    if token:
        # PB auth header formatı için token kaydedilir
        client.auth_store.save(token, None)
    return client


def new_anonymous_client() -> "PocketBase":
    """Yeni, paylaşılımlı durum içermeyen PocketBase istemcisi (giriş için)."""
    return PocketBase(config.POCKETBASE_URL)


# ---------------------------------------------------------------------------
# Retry Helper: 401 Re-auth + Exponential Backoff (Prompt 4)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Retry Helper: 401 Re-auth + Exponential Backoff (Prompt 4)
# ---------------------------------------------------------------------------

_MAX_RETRIES = 3
_BASE_RETRY_DELAY = 0.5  # saniye


def _is_network_error(exc: Exception) -> bool:
    """Ağ hatası mı kontrol et (httpx timeout, connection error)."""
    return isinstance(exc, (httpx.TimeoutException, httpx.ConnectError, httpx.ReadTimeout))


def _is_retryable_status(status: int) -> bool:
    """Yeniden denenebilir HTTP status mı (401, 5xx)."""
    return status == 401 or status >= 500


async def _async_reauth_admin() -> None:
    """Admin client'ı yeniden authenticate et (async, kilitli)."""
    global _admin_client
    async with _reauth_lock:
        try:
            if _admin_client is None:
                _admin_client = _create_admin_client()
            else:
                _admin_client.collection("_superusers").auth_with_password(
                    config.POCKETBASE_EMAIL, config.POCKETBASE_PASSWORD
                )
            logger.info("PocketBase admin re-auth başarılı (async)")
        except Exception as exc:
            logger.error("PocketBase admin re-auth başarısız (async): %s", exc)
            raise PocketBaseAuthError("Admin kimlik doğrulaması yenilenemedi") from exc


def _sync_reauth_admin() -> None:
    """Admin client'ı yeniden authenticate et (sync)."""
    global _admin_client
    with _admin_lock:
        try:
            if _admin_client is not None:
                _admin_client.collection("_superusers").auth_with_password(
                    config.POCKETBASE_EMAIL, config.POCKETBASE_PASSWORD
                )
                logger.info("PocketBase admin re-auth başarılı (sync)")
            else:
                _admin_client = _create_admin_client()
        except Exception as exc:
            logger.error("PocketBase admin re-auth başarısız (sync): %s", exc)
            _admin_client = _create_admin_client()
            raise PocketBaseAuthError("Admin kimlik doğrulaması yenilenemedi") from exc


def _with_retry_sync(func, *args, **kwargs):
    """Sync fonksiyonu retry logic ile çalıştır (401 re-auth, backoff)."""
    last_exc: Exception | None = None
    for attempt in range(_MAX_RETRIES):
        try:
            return func(*args, **kwargs)
        except Exception as exc:
            last_exc = exc
            # 401 ise re-auth dene
            if hasattr(exc, "response") and exc.response.status_code == 401:
                logger.warning(
                    "PocketBase 401 alındı, re-auth deneniyor (deneme %d/%d)",
                    attempt + 1,
                    _MAX_RETRIES,
                )
                _sync_reauth_admin()
                # Re-auth sonrası aynı denemeyi tekrar et
                continue
            # Ağ hatası veya 5xx ise backoff ile retry
            if _is_network_error(exc) or (
                hasattr(exc, "response") and _is_retryable_status(exc.response.status_code)
            ):
                if attempt < _MAX_RETRIES - 1:
                    delay = _BASE_RETRY_DELAY * (2**attempt)
                    logger.warning(
                        "PocketBase isteği başarısız (deneme %d/%d), %.1fs bekleniyor: %s",
                        attempt + 1,
                        _MAX_RETRIES,
                        delay,
                        exc,
                    )
                    time.sleep(delay)
                    continue
            # Retry edilemezse fırlat
            if _is_network_error(exc):
                raise PocketBaseUnavailableError(
                    "PocketBase bağlantı hatası", original=exc
                ) from exc
            raise
    raise PocketBaseUnavailableError("Maksimum deneme sayısı aşıldı", original=last_exc)


async def _with_retry_async(func, *args, **kwargs):
    """Async fonksiyonu retry logic ile çalıştır (401 re-auth, backoff)."""
    last_exc: Exception | None = None
    for attempt in range(_MAX_RETRIES):
        try:
            return await func(*args, **kwargs)
        except Exception as exc:
            last_exc = exc
            # 401 ise re-auth dene
            if hasattr(exc, "response") and exc.response.status_code == 401:
                logger.warning(
                    "PocketBase 401 alındı, re-auth deneniyor (deneme %d/%d)",
                    attempt + 1,
                    _MAX_RETRIES,
                )
                await _async_reauth_admin()
                continue
            # Ağ hatası veya 5xx ise backoff ile retry
            if _is_network_error(exc) or (
                hasattr(exc, "response") and _is_retryable_status(exc.response.status_code)
            ):
                if attempt < _MAX_RETRIES - 1:
                    delay = _BASE_RETRY_DELAY * (2**attempt)
                    logger.warning(
                        "PocketBase isteği başarısız (deneme %d/%d), %.1fs bekleniyor: %s",
                        attempt + 1,
                        _MAX_RETRIES,
                        delay,
                        exc,
                    )
                    await asyncio.sleep(delay)
                    continue
            if _is_network_error(exc):
                raise PocketBaseUnavailableError(
                    "PocketBase bağlantı hatası", original=exc
                ) from exc
            raise
    raise PocketBaseUnavailableError("Maksimum deneme sayısı aşıldı", original=last_exc)


def list_all(
    col: Any,
    filter_expr: str | None = None,
    sort: str | None = None,
    expand: str | None = None,
) -> list[Record]:
    """Koleksiyondaki tüm kayıtları çeker (sayfalamayı otomatik halleder)."""
    query_params: dict[str, Any] = {}
    if filter_expr:
        query_params["filter"] = filter_expr
    if sort:
        query_params["sort"] = sort
    if expand:
        query_params["expand"] = expand

    return _with_retry_sync(col.get_full_list, batch=200, query_params=query_params)


def get_one(col: Any, record_id: str, expand: str | None = None) -> Record:
    """Tekil kayıt çeker."""
    query_params: dict[str, Any] = {}
    if expand:
        query_params["expand"] = expand
    return _with_retry_sync(col.get_one, record_id, query_params=query_params)


def create_record(col: Any, body: dict[str, Any]) -> Record:
    """Kayıt oluşturur."""
    return _with_retry_sync(col.create, body)


def update_record(col: Any, record_id: str, body: dict[str, Any]) -> Record:
    """Kayıt günceller."""
    return _with_retry_sync(col.update, record_id, body)


def delete_record(col: Any, record_id: str) -> bool:
    """Kayıt siler."""
    return bool(_with_retry_sync(col.delete, record_id))


def admin_create(collection_name: str, body: dict[str, Any], user_id: str) -> Record:
    """Admin client ile kayıt oluştur, user alanını zorla."""
    client = get_admin_client()
    body = {**body, "user": user_id}
    return _with_retry_sync(client.collection(collection_name).create, body)


def admin_update(
    collection_name: str, record_id: str, body: dict[str, Any], user_id: str
) -> Record:
    """Admin client ile kayıt güncelle, sahiplik kontrolü yap."""
    client = get_admin_client()
    record = _with_retry_sync(client.collection(collection_name).get_one, record_id)
    if getattr(record, "user", None) != user_id:
        raise PermissionError("Record not owned by user")
    return _with_retry_sync(client.collection(collection_name).update, record_id, body)


def admin_delete(collection_name: str, record_id: str, user_id: str) -> bool:
    """Admin client ile kayıt sil, sahiplik kontrolü yap."""
    client = get_admin_client()
    record = _with_retry_sync(client.collection(collection_name).get_one, record_id)
    if getattr(record, "user", None) != user_id:
        raise PermissionError("Record not owned by user")
    return bool(_with_retry_sync(client.collection(collection_name).delete, record_id))


def verify_collections(client: PocketBase | None = None) -> bool:
    """Uygulama açılışında gerekli koleksiyonların varlığını doğrular."""
    if client is None:
        client = get_admin_client()

    try:
        collections = _with_retry_sync(client.collections.get_full_list)
        existing_names = {c.name for c in collections}
        missing = [c for c in REQUIRED_COLLECTIONS if c not in existing_names]
        if missing:
            raise RuntimeError(
                f"PocketBase koleksiyonları eksik: {missing}. "
                "Lütfen pb_migrations dizinindeki migration'ları uygulayın."
            )
        return True
    except Exception as exc:
        logger.error("Koleksiyon doğrulama hatası: %s", exc)
        raise
