"""All client endpoints. Handlers are STUBS: they validate input and access, then return the
example payloads. Data access (Market Data Store, Watchlist Store, Redis) is NOT IMPLEMENTED."""
from __future__ import annotations

import re

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from . import examples as ex
from .models import (HistoryRange, MarketOverview, PriceHistory, Price, StockDetail, StockList, TrendingList,
                     Watchlist, WatchlistItem, ErrorResponse)
from .registry import Param, Resp, operation

SYMBOL_RE = re.compile(r"^[A-Z][A-Z0-9.]{0,9}$")
SYMBOL = Param("symbol", "path", {"type": "string", "pattern": SYMBOL_RE.pattern}, "Ticker symbol, upper case", True, "AAPL")
LIMIT = Param("limit", "query", {"type": "integer", "minimum": 1, "maximum": 100, "default": 25}, "Page size")
CURSOR = Param("cursor", "query", {"type": "string"}, "Opaque cursor from page.nextCursor")


class ApiError(Exception):
    def __init__(self, status, body, headers=None):
        self.status, self.body, self.headers = status, body, headers or {}


def E(status, desc, example, name="error"):
    return Resp(status, desc, ErrorResponse, {name: example})


COMMON_ERRORS = [E(400, "Invalid input", ex.E400), E(401, "Missing or invalid token", ex.E401),
                 E(429, "Rate limited (see Retry-After)", ex.E429), E(503, "Data store unavailable (see Retry-After)", ex.E503)]


# ---------- helpers ----------
def require_user(request: Request) -> str:
    """Owner comes ONLY from the verified token, never from the URL or body."""
    auth = request.headers.get("authorization", "")
    if not auth.startswith("Bearer ") or len(auth) < 20:
        raise ApiError(401, ex.E401)
    # NOT IMPLEMENTED: verify JWT signature, issuer, audience, expiry with the Identity Provider keys.
    return "idp|5f3c9a"  # subject claim of the token


def int_param(request, name, default, lo, hi):
    raw = request.query_params.get(name)
    if raw is None:
        return default
    if not raw.isdigit() or not lo <= int(raw) <= hi:
        raise ApiError(400, ex.err("INVALID_ARGUMENT", f"Query parameter '{name}' is invalid.",
                                   [{"field": name, "issue": f"must be between {lo} and {hi}"}]))
    return int(raw)


def symbol_param(request):
    s = request.path_params["symbol"]
    if not SYMBOL_RE.match(s):
        raise ApiError(400, ex.E400_SYMBOL)
    return s


# ---------- market ----------
@operation("GET", "/v1/market/overview", operation_id="getMarketOverview", tag="Market",
           summary="Market overview: breadth counts and top trending Stocks",
           responses=[Resp(200, "Overview", MarketOverview, {"overview": ex.OVERVIEW}), *COMMON_ERRORS[1:]])
async def market_overview(request):
    require_user(request)
    return ex.OVERVIEW


@operation("GET", "/v1/stocks/trending", operation_id="listTrendingStocks", tag="Market",
           summary="Trending Stocks, ordered by abs(changePercent) desc, volume desc, symbol asc",
           params=[LIMIT, CURSOR],
           responses=[Resp(200, "Trending page", TrendingList, {"firstPage": ex.TRENDING}), *COMMON_ERRORS])
async def trending(request):
    require_user(request)
    int_param(request, "limit", 25, 1, 100)
    return ex.TRENDING


@operation("GET", "/v1/stocks", operation_id="listStocks", tag="Market",
           summary="Filter and search supported Stocks",
           description="Search `q` matches the symbol prefix or words of the name (case-insensitive). "
                       "Filters combine with AND. Default order: symbol asc.",
           params=[Param("q", "query", {"type": "string", "minLength": 1, "maxLength": 50}, "Symbol prefix or name words", example="app"),
                   Param("exchange", "query", {"type": "string", "enum": ["XNAS", "XNYS"]}, "Exchange MIC"),
                   Param("sector", "query", {"type": "string", "maxLength": 40}, "Sector name", example="Technology"),
                   Param("includeDelisted", "query", {"type": "boolean", "default": False}, "Also return delisted Stocks"),
                   Param("sort", "query", {"type": "string", "enum": ["symbol", "-changePercent", "-volume"], "default": "symbol"}, "Sort key"),
                   LIMIT, CURSOR],
           responses=[Resp(200, "Page of Stocks", StockList, {"filteredPage": ex.STOCK_LIST_FILTERED, "emptyResult": ex.STOCK_LIST_EMPTY}),
                      *COMMON_ERRORS])
async def list_stocks(request):
    require_user(request)
    int_param(request, "limit", 25, 1, 100)
    q = request.query_params.get("q")
    if q is not None and not 1 <= len(q) <= 50:
        raise ApiError(400, ex.err("INVALID_ARGUMENT", "Query parameter 'q' is invalid.", [{"field": "q", "issue": "length 1..50"}]))
    if request.query_params.get("exchange") not in (None, "XNAS", "XNYS"):
        raise ApiError(400, ex.err("INVALID_ARGUMENT", "Query parameter 'exchange' is invalid.", [{"field": "exchange", "issue": "XNAS or XNYS"}]))
    if q == "zzzz":
        return ex.STOCK_LIST_EMPTY
    return ex.STOCK_LIST_FILTERED


@operation("GET", "/v1/stocks/{symbol}", operation_id="getStock", tag="Market",
           summary="Stock detail with the latest accepted price", params=[SYMBOL],
           responses=[Resp(200, "Stock", StockDetail, {"aapl": ex.STOCK_DETAIL_AAPL}),
                      E(400, "Invalid symbol", ex.E400_SYMBOL), E(401, "Missing or invalid token", ex.E401),
                      E(404, "Stock not supported", ex.E404), COMMON_ERRORS[2], COMMON_ERRORS[3]])
async def get_stock(request):
    require_user(request)
    symbol_param(request)
    return ex.STOCK_DETAIL_AAPL


@operation("GET", "/v1/stocks/{symbol}/price", operation_id="getStockPrice", tag="Market",
           summary="Latest accepted price with freshness label", params=[SYMBOL],
           responses=[Resp(200, "Price (may be 'unavailable' with price null)", Price,
                           {"delayed": ex.PRICE_AAPL, "unavailable": ex.PRICE_UNAVAILABLE}),
                      E(400, "Invalid symbol", ex.E400_SYMBOL), E(401, "Missing or invalid token", ex.E401),
                      E(404, "Stock not supported", ex.E404), COMMON_ERRORS[2], COMMON_ERRORS[3]])
async def get_price(request):
    require_user(request)
    symbol_param(request)
    return ex.PRICE_AAPL


@operation("GET", "/v1/stocks/{symbol}/history", operation_id="getPriceHistory", tag="Market",
           summary="Daily price history",
           params=[SYMBOL, Param("range", "query", {"type": "string", "enum": [r.value for r in HistoryRange], "default": "1M"}, "Time range")],
           responses=[Resp(200, "Daily bars, oldest first", PriceHistory, {"oneMonth": ex.HISTORY}),
                      E(400, "Invalid symbol or range", ex.E400_SYMBOL), E(401, "Missing or invalid token", ex.E401),
                      E(404, "Stock not supported", ex.E404), COMMON_ERRORS[2], COMMON_ERRORS[3]])
async def history(request):
    require_user(request)
    symbol_param(request)
    if request.query_params.get("range", "1M") not in [r.value for r in HistoryRange]:
        raise ApiError(400, ex.err("INVALID_ARGUMENT", "Query parameter 'range' is invalid.", [{"field": "range", "issue": "1M, 6M, 1Y or 5Y"}]))
    return ex.HISTORY


# ---------- watchlist (private) ----------
@operation("GET", "/v1/me/watchlist", operation_id="getMyWatchlist", tag="Watchlist",
           summary="Read the caller's private Watchlist (read from the leader: read-your-writes)",
           responses=[Resp(200, "Watchlist", Watchlist, {"oneItem": ex.WATCHLIST, "empty": ex.WATCHLIST_EMPTY}), *COMMON_ERRORS[1:]])
async def get_watchlist(request):
    require_user(request)
    return ex.WATCHLIST


@operation("PUT", "/v1/me/watchlist/items/{symbol}", operation_id="addWatchlistItem", tag="Watchlist",
           summary="Add a Stock to the caller's Watchlist (idempotent)",
           description="Returns 201 when added, 200 when it was already present. No request body.",
           params=[SYMBOL],
           responses=[Resp(201, "Added", WatchlistItem, {"added": ex.WATCHLIST_ITEM}),
                      Resp(200, "Already in the Watchlist", WatchlistItem, {"alreadyPresent": ex.WATCHLIST_ITEM}),
                      E(400, "Invalid symbol", ex.E400_SYMBOL), E(401, "Missing or invalid token", ex.E401),
                      E(404, "Stock not supported", ex.E404), E(409, "Watchlist full (50)", ex.E409),
                      COMMON_ERRORS[2], COMMON_ERRORS[3]])
async def add_item(request):
    require_user(request)
    symbol_param(request)
    # NOT IMPLEMENTED: transaction — check Stock exists, count < 50, insert (owner_id, stock_id) if absent.
    return JSONResponse(ex.WATCHLIST_ITEM, status_code=201)


@operation("DELETE", "/v1/me/watchlist/items/{symbol}", operation_id="removeWatchlistItem", tag="Watchlist",
           summary="Remove a Stock from the caller's Watchlist (idempotent)",
           description="Returns 204 whether or not the Stock was in the Watchlist.",
           params=[SYMBOL],
           responses=[Resp(204, "Removed (or was not present)"), E(400, "Invalid symbol", ex.E400_SYMBOL),
                      E(401, "Missing or invalid token", ex.E401), COMMON_ERRORS[2], COMMON_ERRORS[3]])
async def remove_item(request):
    require_user(request)
    symbol_param(request)
    return Response(status_code=204)
