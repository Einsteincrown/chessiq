from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Coin(BaseModel):
    id: str
    symbol: str
    name: str
    image: str | None = None
    current_price: float | None = None
    market_cap: float | None = None
    total_volume: float | None = None
    platforms: dict[str, str] | None = None


class CoinDetail(BaseModel):
    id: str
    symbol: str
    name: str
    platforms: dict[str, str] = Field(default_factory=dict)
    market_data: dict[str, Any] | None = None

    model_config = ConfigDict(extra="ignore")


class MarketPoint(BaseModel):
    timestamp: datetime
    value: float


class HistoryResponse(BaseModel):
    coin_id: str
    vs_currency: str
    from_date: datetime
    to_date: datetime
    prices: list[MarketPoint]
    market_caps: list[MarketPoint]
    total_volumes: list[MarketPoint]


class SnapshotCreate(BaseModel):
    coin_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9-]+$")
    vs_currency: str = Field(default="usd", min_length=2, max_length=20, pattern=r"^[a-zA-Z0-9-]+$")
    from_date: datetime
    to_date: datetime


class SnapshotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    provider: str
    source_endpoint: str
    request_parameters: dict[str, Any]
    asset_identifiers: list[str]
    range_start: datetime
    range_end: datetime
    retrieved_at: datetime
    raw_response: dict[str, Any]
    normalized_dataset: dict[str, Any]
    schema_version: str
    sha256: str
    created_at: datetime


class VerifyOut(BaseModel):
    snapshot_id: UUID
    valid: bool
    expected_sha256: str
    actual_sha256: str
