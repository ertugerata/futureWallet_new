"""
FutureWallet – Thread-Safe Rate Limiter
========================================
Tek sınıf: RateLimiter
- threading.Lock ile thread-safe
- TTL tabanlı temizleme (süresi dolan anahtarlar silinir)
- Maksimum anahtar sayısı sınırı (bellek büyümesini engeller)
- reset() metodu testler için
- Çoklu worker (WEB_CONCURRENCY>1) için Redis gerekir (Faz 2 - README'ye not)
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class RateLimitConfig:
    """Hız sınırı yapılandırması."""

    requests: int  # İzin verilen istek sayısı
    window_seconds: int  # Zaman penceresi (saniye)
    daily_requests: int | None = None  # Günlük limit (opsiyonel)
    daily_window_seconds: int = 86400  # 24 saat


@dataclass
class _WindowData:
    """Bir zaman penceresi için veri."""

    timestamps: list[float] = field(default_factory=list)
    daily_timestamps: list[float] = field(default_factory=list)


class RateLimiter:
    """
    Thread-safe, TTL'li, bellek sınırlı hız sınırlayıcı.

    Kullanım:
        limiter = RateLimiter(
            config=RateLimitConfig(requests=10, window_seconds=60, daily_requests=100)
        )
        allowed, retry_after = limiter.check("user123:value_series")
        if not allowed:
            raise HTTPException(429, headers={"Retry-After": str(retry_after)})
    """

    def __init__(
        self,
        config: RateLimitConfig,
        max_keys: int = 10_000,
        cleanup_interval: int = 300,  # 5 dakikada bir temizlik
    ):
        self._config = config
        self._max_keys = max_keys
        self._cleanup_interval = cleanup_interval
        self._lock = threading.RLock()
        self._windows: dict[str, _WindowData] = {}
        self._last_cleanup = time.time()

    def check(self, key: str) -> tuple[bool, int | None]:
        """
        Hız sınırı kontrolü.

        Returns:
            (allowed, retry_after_seconds) - allowed=False ise retry_after saniye cinsinden
        """
        now = time.time()
        window_start = now - self._config.window_seconds
        daily_start = now - self._config.daily_window_seconds

        with self._lock:
            self._maybe_cleanup(now)

            window = self._windows.get(key)
            if window is None:
                window = _WindowData()
                self._windows[key] = window
                self._enforce_max_keys()

            # Dakikalık pencereyi temizle
            window.timestamps = [ts for ts in window.timestamps if ts > window_start]

            # Günlük pencereyi temizle
            if self._config.daily_requests is not None:
                window.daily_timestamps = [ts for ts in window.daily_timestamps if ts > daily_start]

            # Dakikalık limit kontrolü
            if len(window.timestamps) >= self._config.requests:
                oldest = window.timestamps[0]
                retry_after = int(self._config.window_seconds - (now - oldest))
                return False, max(retry_after, 1)

            # Günlük limit kontrolü
            if self._config.daily_requests is not None:
                if len(window.daily_timestamps) >= self._config.daily_requests:
                    oldest = window.daily_timestamps[0]
                    retry_after = int(self._config.daily_window_seconds - (now - oldest))
                    return False, max(retry_after, 1)

            # İzin ver - kaydet
            window.timestamps.append(now)
            if self._config.daily_requests is not None:
                window.daily_timestamps.append(now)

            return True, None

    def check_simple(
        self, key: str, max_requests: int, window_seconds: int
    ) -> tuple[bool, int | None]:
        """Basit kontrol: sadece dakikalık pencere, config kullanmadan."""
        now = time.time()
        window_start = now - window_seconds

        with self._lock:
            self._maybe_cleanup(now)

            window = self._windows.get(key)
            if window is None:
                window = _WindowData()
                self._windows[key] = window
                self._enforce_max_keys()

            window.timestamps = [ts for ts in window.timestamps if ts > window_start]

            if len(window.timestamps) >= max_requests:
                oldest = window.timestamps[0]
                retry_after = int(window_seconds - (now - oldest))
                return False, max(retry_after, 1)

            window.timestamps.append(now)
            return True, None

    def _maybe_cleanup(self, now: float) -> None:
        """Periyodik temizlik."""
        if now - self._last_cleanup < self._cleanup_interval:
            return

        window_start = now - self._config.window_seconds
        daily_start = now - self._config.daily_window_seconds

        keys_to_remove = []
        for key, window in self._windows.items():
            # Dakikalık pencereyi temizle
            window.timestamps = [ts for ts in window.timestamps if ts > window_start]
            # Günlük pencereyi temizle
            if self._config.daily_requests is not None:
                window.daily_timestamps = [ts for ts in window.daily_timestamps if ts > daily_start]

            # Boşsa işaretle
            if not window.timestamps and not window.daily_timestamps:
                keys_to_remove.append(key)

        for key in keys_to_remove:
            self._windows.pop(key, None)

        self._last_cleanup = now

    def _enforce_max_keys(self) -> None:
        """Maksimum anahtar sayısını zorla (en eski anahtarları sil)."""
        if len(self._windows) <= self._max_keys:
            return

        # En eski anahtarları bul (ilk timestamp'e göre)
        keys_by_age = []
        for key, window in self._windows.items():
            all_ts = window.timestamps + window.daily_timestamps
            if all_ts:
                oldest = min(all_ts)
            else:
                oldest = time.time()
            keys_by_age.append((oldest, key))

        keys_by_age.sort()  # En eski önce
        to_remove = len(self._windows) - self._max_keys
        for _, key in keys_by_age[:to_remove]:
            self._windows.pop(key, None)

    def reset(self) -> None:
        """Tüm limitleri sıfırla (testler için)."""
        with self._lock:
            self._windows.clear()
            self._last_cleanup = time.time()

    def get_stats(self) -> dict[str, Any]:
        """İstatistikler (debug için)."""
        with self._lock:
            return {
                "total_keys": len(self._windows),
                "max_keys": self._max_keys,
                "config": {
                    "requests": self._config.requests,
                    "window_seconds": self._config.window_seconds,
                    "daily_requests": self._config.daily_requests,
                    "daily_window_seconds": self._config.daily_window_seconds,
                },
            }


# Global limiter instances (lazy initialization)
_ai_limiter: RateLimiter | None = None
_value_series_limiter: RateLimiter | None = None
_simulation_limiter: RateLimiter | None = None
_login_ip_limiter: RateLimiter | None = None
_login_global_limiter: RateLimiter | None = None
_retrospective_limiter: RateLimiter | None = None
_narrative_limiter: RateLimiter | None = None


def get_ai_limiter() -> RateLimiter:
    """AI endpoint'leri için global limiter (AI_MINUTE_LIMIT, AI_DAILY_LIMIT)."""
    global _ai_limiter
    if _ai_limiter is None:
        from config import AI_DAILY_LIMIT_PER_USER, AI_MINUTE_LIMIT_PER_USER

        _ai_limiter = RateLimiter(
            config=RateLimitConfig(
                requests=AI_MINUTE_LIMIT_PER_USER,
                window_seconds=60,
                daily_requests=AI_DAILY_LIMIT_PER_USER,
            ),
            max_keys=10_000,
        )
    return _ai_limiter


def get_value_series_limiter() -> RateLimiter:
    """Value-series endpoint için global limiter (10/dk)."""
    global _value_series_limiter
    if _value_series_limiter is None:
        from config import VALUE_SERIES_DAILY_LIMIT, VALUE_SERIES_MINUTE_LIMIT

        _value_series_limiter = RateLimiter(
            config=RateLimitConfig(
                requests=VALUE_SERIES_MINUTE_LIMIT,
                window_seconds=60,
                daily_requests=VALUE_SERIES_DAILY_LIMIT,
            ),
            max_keys=10_000,
        )
    return _value_series_limiter


def get_simulation_limiter() -> RateLimiter:
    """Simulation (monte-carlo, stress-test) endpoint'leri için global limiter."""
    global _simulation_limiter
    if _simulation_limiter is None:
        from config import SIMULATION_DAILY_LIMIT, SIMULATION_MINUTE_LIMIT

        _simulation_limiter = RateLimiter(
            config=RateLimitConfig(
                requests=SIMULATION_MINUTE_LIMIT,
                window_seconds=60,
                daily_requests=SIMULATION_DAILY_LIMIT,
            ),
            max_keys=10_000,
        )
    return _simulation_limiter


def get_login_ip_limiter() -> RateLimiter:
    """Login IP-bazlı limiter (20/dk)."""
    global _login_ip_limiter
    if _login_ip_limiter is None:
        from config import LOGIN_IP_MINUTE_LIMIT

        _login_ip_limiter = RateLimiter(
            config=RateLimitConfig(requests=LOGIN_IP_MINUTE_LIMIT, window_seconds=60),
            max_keys=10_000,
        )
    return _login_ip_limiter


def get_login_global_limiter() -> RateLimiter:
    """Login global limiter (ör. 100/dk tüm IP'ler)."""
    global _login_global_limiter
    if _login_global_limiter is None:
        from config import LOGIN_GLOBAL_MINUTE_LIMIT

        _login_global_limiter = RateLimiter(
            config=RateLimitConfig(requests=LOGIN_GLOBAL_MINUTE_LIMIT, window_seconds=60),
            max_keys=10_000,
        )
    return _login_global_limiter


def get_retrospective_limiter() -> RateLimiter:
    """Retrospective limiter (1/dk per decision_id)."""
    global _retrospective_limiter
    if _retrospective_limiter is None:
        _retrospective_limiter = RateLimiter(
            config=RateLimitConfig(requests=1, window_seconds=60),
            max_keys=10_000,
        )
    return _retrospective_limiter


def get_narrative_limiter() -> RateLimiter:
    """Narrative limiter (AI limiti ile paylaşılabilir, ayrı kategori)."""
    global _narrative_limiter
    if _narrative_limiter is None:
        from config import NARRATIVE_DAILY_LIMIT, NARRATIVE_MINUTE_LIMIT

        _narrative_limiter = RateLimiter(
            config=RateLimitConfig(
                requests=NARRATIVE_MINUTE_LIMIT,
                window_seconds=60,
                daily_requests=NARRATIVE_DAILY_LIMIT,
            ),
            max_keys=10_000,
        )
    return _narrative_limiter


def reset_all_limiters() -> None:
    """Tüm limiterları sıfırla (testler için)."""
    global _ai_limiter, _value_series_limiter, _simulation_limiter  # noqa: PLW0602
    global _login_ip_limiter, _login_global_limiter, _retrospective_limiter, _narrative_limiter  # noqa: PLW0602

    for limiter in [
        _ai_limiter,
        _value_series_limiter,
        _simulation_limiter,
        _login_ip_limiter,
        _login_global_limiter,
        _retrospective_limiter,
        _narrative_limiter,
    ]:
        if limiter is not None:
            limiter.reset()


def reset_ai_rate_limits() -> None:
    """AI limiter'ı sıfırla (testler için, geriye dönük uyumluluk)."""
    global _ai_limiter  # noqa: PLW0602
    if _ai_limiter is not None:
        _ai_limiter.reset()
    # Also clear the retrospective limiter since it uses _ai_rate_limits internally
    global _retrospective_limiter  # noqa: PLW0602
    if _retrospective_limiter is not None:
        _retrospective_limiter.reset()


def check_ai_rate_limit(user_id: str, endpoint: str) -> tuple[bool, int | None]:
    """AI rate limit kontrolü (geriye dönük uyumluluk)."""
    limiter = get_ai_limiter()
    return limiter.check(f"{user_id}:{endpoint}")


def check_retrospective_rate_limit(user_id: str, decision_id: str) -> tuple[bool, int | None]:
    """Retrospective rate limit kontrolü (geriye dönük uyumluluk)."""
    # decision_id validasyonu: 15 karakter alphanumeric (P6)
    import re

    if not re.fullmatch(r"[a-z0-9]{15}", decision_id):
        return True, None  # Geçersiz formatta limit kontrolü atla (diğer yerlerde 422 verilecek)
    limiter = get_retrospective_limiter()
    return limiter.check(f"{user_id}:{decision_id}")


def check_value_series_rate_limit(user_id: str) -> tuple[bool, int | None]:
    """Value-series rate limit kontrolü."""
    limiter = get_value_series_limiter()
    return limiter.check(f"{user_id}:value_series")


def check_simulation_rate_limit(user_id: str) -> tuple[bool, int | None]:
    """Simulation (monte-carlo, stress-test) rate limit kontrolü."""
    limiter = get_simulation_limiter()
    return limiter.check(f"{user_id}:simulation")


def check_narrative_rate_limit(user_id: str) -> tuple[bool, int | None]:
    """Narrative rate limit kontrolü."""
    limiter = get_narrative_limiter()
    return limiter.check(f"{user_id}:narrative")


def check_login_rate_limit(ip: str, identity: str) -> tuple[bool, int | None]:
    """
    Login rate limit kontrolü: IP + identity VE IP-only VE global.
    Returns: (allowed, retry_after)
    """
    ip_limiter = get_login_ip_limiter()
    global_limiter = get_login_global_limiter()

    # IP-only check
    allowed, retry = ip_limiter.check(f"login:ip:{ip}")
    if not allowed:
        return False, retry

    # Global check
    allowed, retry = global_limiter.check("login:global")
    if not allowed:
        return False, retry

    # IP + identity check (config'tan) - check_simple ile
    from config import LOGIN_RATE_LIMIT_PER_MINUTE

    ip_id_limiter = get_login_ip_limiter()  # Reuse IP limiter with different key prefix
    allowed, retry = ip_id_limiter.check_simple(
        f"login:ip_id:{ip}:{identity.lower()}", LOGIN_RATE_LIMIT_PER_MINUTE, 60
    )
    if not allowed:
        return False, retry

    return True, None


def _prune_rate_limits(now: float | None = None) -> None:
    """Tüm limiter'ların temizliğini tetikle (geriye dönük uyumluluk)."""
    # RateLimiter.check() zaten periyodik temizlik yapıyor
    # Bu fonksiyon testler için boş bırakılıyor
    pass
