"""
FutureWallet – Yardımcı Fonksiyonlar
===================================
UTC zaman dilimi ve veri ayrıştırma yardımcıları (Prompt 6).
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional


def utc_now() -> datetime:
    """Timezone-aware UTC now."""
    return datetime.now(timezone.utc)


def utc_today() -> date:
    """UTC today date."""
    return datetime.now(timezone.utc).date()


def parse_optional_positive_float(val: Optional[float]) -> Optional[float]:
    """PocketBase number alanını güvenli parse et.

    PB boş number alanlarını 0 olarak döndürür. Bu fonksiyon:
    - None -> None
    - 0 veya negatif -> None
    - Pozitif -> değer
    """
    if val is None or val <= 0:
        return None
    return val
