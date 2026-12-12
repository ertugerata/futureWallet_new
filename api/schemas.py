"""
FutureWallet – Pydantic Şemaları
=================================
Tüm request/response modelleri ve ortak doğrulayıcılar.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class CurrentUser(BaseModel):
    """Doğrulanmış PB kullanıcısı."""

    id: str
    email: str
    token: str
    pb: Any = None


class ErrorResponse(BaseModel):
    """Standart hata yanıtı."""

    detail: str


class LoginRequest(BaseModel):
    """Giriş isteği (JSON body)."""

    identity: str = Field(min_length=3, max_length=254, description="E-posta veya kullanıcı adı")
    password: str = Field(min_length=8, max_length=128, description="Parola")


class TransactionCreateRequest(BaseModel):
    asset_symbol: str = Field(
        pattern=r"^[A-Z0-9.=^\-/]{1,20}$",
        max_length=20,
        description="Varlık sembolü",
    )
    tx_type: Literal[
        "BUY",
        "SELL",
        "DIVIDEND",
        "CASH_IN",
        "CASH_OUT",
    ]
    quantity: float = Field(gt=0, description="İşlem miktarı")
    price: float = Field(ge=0, description="Birim fiyat")
    fee: float = Field(ge=0, default=0.0, description="İşlem ücreti")
    timestamp: date | None = Field(None, description="İşlem tarihi (boşsa bugün)")

    @field_validator("tx_type", mode="before")
    @classmethod
    def _upper_tx_type(cls, v: str) -> str:
        return v.upper() if isinstance(v, str) else v


class TransactionVoidRequest(BaseModel):
    transaction_id: str = Field(description="İptal edilecek işlem ID")


class DecisionCreateRequest(BaseModel):
    asset_symbol: str = Field(
        pattern=r"^[A-Z0-9.=^\-/]{1,20}$",
        max_length=20,
        description="Varlık sembolü",
    )
    action: Literal["BUY", "SELL", "HOLD"]
    sentiment: Literal["FOMO", "PANIC", "STRATEGIC", "DIVIDEND", "OPPORTUNITY"]
    rationale: str | None = Field(
        None, min_length=1, max_length=5000, description="Karar gerekçesi"
    )
    target_price: float | None = Field(None, gt=0, description="Hedef fiyat")
    target_date: date | None = Field(None, description="Hedef vade")
    decision_date: date | None = Field(None, description="Karar tarihi (geçmiş olabilir)")
    transaction_id: str | None = Field(
        None, pattern=r"^[a-z0-9]{15}$", description="İlgili işlem ID (opsiyonel)"
    )
    track_shadow: bool = Field(False, description="Gölge portföy pozisyonu oluştur")

    @field_validator("asset_symbol", mode="before")
    @classmethod
    def _upper_symbol(cls, v: str) -> str:
        return v.upper().strip() if isinstance(v, str) else v

    @field_validator("action", "sentiment", mode="before")
    @classmethod
    def _upper_enum(cls, v: str) -> str:
        return v.upper() if isinstance(v, str) else v


class DecisionUpdateRequest(BaseModel):
    """Sadece kullanıcı alanları güncellenebilir (rationale, sentiment, target_price, target_date)."""

    rationale: str | None = Field(None, min_length=1, max_length=5000)
    sentiment: Literal["FOMO", "PANIC", "STRATEGIC", "DIVIDEND", "OPPORTUNITY"] | None = None
    target_price: float | None = Field(None, ge=0)
    target_date: date | None = None

    @field_validator("sentiment", mode="before")
    @classmethod
    def _upper_sentiment(cls, v: str | None) -> str | None:
        return v.upper() if isinstance(v, str) else v


class DecisionCloseRequest(BaseModel):
    outcome_price: float | None = Field(None, ge=0, description="Kapanış fiyatı (opsiyonel)")


class DecisionRetrospectiveRequest(BaseModel):
    pass  # Boş body


class ShadowPositionCreateRequest(BaseModel):
    decision_id: str = Field(pattern=r"^[a-z0-9]{15}$", description="Kaynak karar ID")
    asset_symbol: str = Field(
        pattern=r"^[A-Z0-9.=^\-/]{1,20}$",
        max_length=20,
        description="Gölge pozisyon varlığı",
    )
    shadow_type: Literal["HELD_INSTEAD", "BOUGHT_INSTEAD"]
    entry_price: float | None = Field(None, ge=0, description="Giriş fiyatı (boşsa güncel)")
    quantity: float | None = Field(None, ge=0, description="Miktar (boşsa 0)")
    entry_date: date | None = Field(None, description="Giriş tarihi (boşsa bugün)")
    exit_date: date | None = Field(None, description="Çıkış tarihi (opsiyonel)")
    asset_type: str | None = Field(None, description="Varlık türü (opsiyonel)")

    @field_validator("asset_symbol", mode="before")
    @classmethod
    def _upper_symbol(cls, v: str) -> str:
        return v.upper().strip() if isinstance(v, str) else v

    @field_validator("shadow_type", mode="before")
    @classmethod
    def _upper_shadow_type(cls, v: str) -> str:
        return v.upper() if isinstance(v, str) else v


class MonteCarloRequest(BaseModel):
    assets: str = Field(description="Virgülle ayrılmış semboller (örn: BTC,ETH,GC=F)")
    days: int | None = Field(None, ge=1, le=756, description="Gün sayısı; boşsa 3/6/12 ay")
    simulations: int = Field(10000, ge=100, le=20000, description="Patika sayısı")
    percentiles: str = Field("5,50,95", description="Percentiller (örn: 5,50,95)")
    seed: int | None = Field(None, description="RNG seed")
    base_currency: Literal["USD", "TRY"] = Field("USD", description="Sonuç para birimi")


class StressTestRequest(BaseModel):
    portfolio_value: float = Field(gt=0, description="Portföy başlangıç değeri")
    shocks: dict[str, float] | None = Field(
        None, description="Özel şoklar (key=senaryo adı, value=şok büyüklüğü)"
    )
    days: int = Field(252, ge=1, le=756, description="Gün sayısı")
    n_simulations: int = Field(1000, ge=100, le=20000, description="Patika sayısı")
    base_currency: Literal["USD", "TRY"] = Field("USD", description="Portföy değerinin para birimi")


class NarrativeRequest(BaseModel):
    simulation_result: dict | None = Field(None, description="Monte Carlo simülasyon sonucu")
    portfolio_context: dict | None = Field(None, description="Portföy bağlamı")


class SnapshotRequest(BaseModel):
    as_of: date | None = Field(None, description="Snapshot tarihi (boşsa bugün)")
    base_currency: Literal["USD", "TRY"] = Field("USD", description="Sonuç para birimi")


class TimeTravelRequest(BaseModel):
    t_start: date = Field(description="Başlangıç tarihi")
    t_target: date = Field(description="Hedef tarih")
    base_currency: Literal["USD", "TRY"] = Field("USD", description="Sonuç para birimi")


class RealValuationRequest(BaseModel):
    portfolio_value_start: float = Field(gt=0)
    portfolio_value_end: float = Field(gt=0)
    date_start: date
    date_end: date
    cpi_type: Literal["us", "tr"] = "tr"


class BenchmarkCompareRequest(BaseModel):
    portfolio_value_start: float = Field(gt=0)
    portfolio_value_end: float = Field(gt=0)
    date_start: date
    date_end: date
    benchmark_gold: bool = True
    benchmark_sp500: bool = True
    benchmark_gold_try_gram: bool = True
    benchmark_housing_index: bool = True


class CounterfactualRequest(BaseModel):
    decision_id: str | None = Field(None, description="Filtrelenecek karar ID")


class ValueSeriesRequest(BaseModel):
    start_date: date = Field(description="Başlangıç tarihi")
    end_date: date | None = Field(None, description="Bitiş tarihi (boşsa bugün)")
    step: Literal["daily", "weekly", "monthly"] = "daily"
    base_currency: Literal["USD", "TRY"] = "USD"


class MacroRefreshRequest(BaseModel):
    start: date | None = Field(None, description="Başlangıç tarihi (boşsa 1 yıl öncesi)")
    end: date | None = Field(None, description="Bitiş tarihi (boşsa bugün)")
    save_gold_usd: bool = True
    save_gold_try_gram: bool = True
    save_tr_cpi: bool = True
    save_us_cpi: bool = True
    save_housing_index: bool = True


class HealthResponse(BaseModel):
    status: str
    pb: str


# Re-export for backward compatibility
__all__ = [
    "BenchmarkCompareRequest",
    "CounterfactualRequest",
    "CurrentUser",
    "DecisionCloseRequest",
    "DecisionCreateRequest",
    "DecisionRetrospectiveRequest",
    "DecisionUpdateRequest",
    "ErrorResponse",
    "HealthResponse",
    "LoginRequest",
    "MacroRefreshRequest",
    "MonteCarloRequest",
    "NarrativeRequest",
    "RealValuationRequest",
    "ShadowPositionCreateRequest",
    "SnapshotRequest",
    "StressTestRequest",
    "TimeTravelRequest",
    "TransactionCreateRequest",
    "TransactionVoidRequest",
    "ValueSeriesRequest",
]
