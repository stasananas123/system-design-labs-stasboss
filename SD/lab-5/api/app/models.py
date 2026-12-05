"""API models (camelCase on the wire). Stored fields are snake_case in the data model (see README)."""
from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class ApiModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class Exchange(str, Enum):
    XNAS = "XNAS"
    XNYS = "XNYS"


class Freshness(str, Enum):
    delayed = "delayed"        # age <= 20 min (trading window)
    stale = "stale"            # 20 min < age <= 60 min
    at_close = "atClose"       # off-hours, last accepted close
    unavailable = "unavailable"  # no price or age > 60 min


class HistoryRange(str, Enum):
    one_month = "1M"
    six_months = "6M"
    one_year = "1Y"
    five_years = "5Y"


# ---------- errors ----------
class ErrorDetail(ApiModel):
    field: str | None = Field(None, examples=["limit"])
    issue: str = Field(..., examples=["must be between 1 and 100"])


class ErrorBody(ApiModel):
    code: str = Field(..., examples=["INVALID_ARGUMENT"])
    message: str = Field(..., examples=["Query parameter 'limit' is invalid."])
    details: list[ErrorDetail] = []
    request_id: str = Field(..., examples=["req_01JF3Q8Z5D2X"])


class ErrorResponse(ApiModel):
    error: ErrorBody


# ---------- market data ----------
class Price(ApiModel):
    symbol: str = Field(..., examples=["AAPL"])
    price: float | None = Field(..., description="Null when freshness is 'unavailable'. Never 0 for a missing price.", examples=[232.41])
    currency: Literal["USD"] = "USD"
    previous_close: float | None = Field(None, examples=[230.10])
    change: float | None = Field(None, description="Derived: price - previousClose", examples=[2.31])
    change_percent: float | None = Field(None, description="Derived, in percent", examples=[1.0039])
    volume: int | None = Field(None, examples=[41233100])
    provider_time: datetime | None = Field(..., description="When the provider observed the price", examples=["2026-12-04T20:44:00Z"])
    freshness: Freshness = Field(..., description="Derived from now - providerTime (Lab 2 Q-CON-1)")
    age_seconds: int | None = Field(None, description="Derived: now - providerTime", examples=[960])


class StockSummary(ApiModel):
    symbol: str = Field(..., examples=["AAPL"])
    name: str = Field(..., examples=["Apple Inc. Common Stock"])
    exchange: Exchange
    sector: str | None = Field(None, examples=["Technology"])
    active: bool = True
    price: Price | None = None


class StockDetail(StockSummary):
    industry: str | None = Field(None, examples=["Consumer Electronics"])
    instrument_type: Literal["COMMON"] = "COMMON"
    listed_on: date | None = Field(None, examples=["1980-12-12"])
    delisted_on: date | None = None


class Page(ApiModel):
    limit: int = Field(..., examples=[25])
    next_cursor: str | None = Field(None, description="Opaque. Null on the last page.", examples=["eyJrIjoiQUFQTCJ9"])


class StockList(ApiModel):
    items: list[StockSummary]
    page: Page


class TrendingStock(ApiModel):
    rank: int = Field(..., examples=[1])
    stock: StockSummary


class TrendingList(ApiModel):
    as_of: datetime = Field(..., examples=["2026-12-04T20:45:00Z"])
    ordering: str = Field("abs(changePercent) desc, volume desc, symbol asc")
    items: list[TrendingStock]
    page: Page


class MarketOverview(ApiModel):
    as_of: datetime | None = Field(..., description="Oldest providerTime among the counted prices")
    market_status: Literal["open", "closed"]
    advancers: int = Field(..., description="Derived count", examples=[2731])
    decliners: int = Field(..., examples=[1802])
    unchanged: int = Field(..., examples=[121])
    unavailable: int = Field(..., description="Stocks with no usable price", examples=[18])
    top_trending: list[TrendingStock]


class DailyBar(ApiModel):
    date: date
    open: float
    high: float
    low: float
    close: float
    adjusted_close: float
    volume: int


class PriceHistory(ApiModel):
    symbol: str
    range: HistoryRange
    interval: Literal["1d"] = "1d"
    last_bar_date: date | None
    bars: list[DailyBar]


# ---------- watchlist ----------
class WatchlistItem(ApiModel):
    symbol: str = Field(..., examples=["MSFT"])
    added_at: datetime = Field(..., description="Server-controlled", examples=["2026-12-05T09:31:02Z"])
    stock: StockSummary


class Watchlist(ApiModel):
    item_count: int = Field(..., description="Derived", examples=[1])
    max_items: int = 50
    items: list[WatchlistItem]
