"""Realistic JSON examples (camelCase), reused by the stub handlers and by OpenAPI."""
PRICE_AAPL = {"symbol": "AAPL", "price": 232.41, "currency": "USD", "previousClose": 230.10, "change": 2.31,
              "changePercent": 1.0039, "volume": 41233100, "providerTime": "2026-12-04T20:44:00Z",
              "freshness": "delayed", "ageSeconds": 960}
PRICE_UNAVAILABLE = {"symbol": "ZVZZT", "price": None, "currency": "USD", "previousClose": None, "change": None,
                     "changePercent": None, "volume": None, "providerTime": "2026-12-04T18:02:00Z",
                     "freshness": "unavailable", "ageSeconds": 10680}
STOCK_AAPL = {"symbol": "AAPL", "name": "Apple Inc. Common Stock", "exchange": "XNAS", "sector": "Technology",
              "active": True, "price": PRICE_AAPL}
STOCK_MSFT = {"symbol": "MSFT", "name": "Microsoft Corporation Common Stock", "exchange": "XNAS",
              "sector": "Technology", "active": True,
              "price": {**PRICE_AAPL, "symbol": "MSFT", "price": 441.58, "previousClose": 445.02, "change": -3.44,
                        "changePercent": -0.773, "volume": 18911200}}
STOCK_DETAIL_AAPL = {**STOCK_AAPL, "industry": "Consumer Electronics", "instrumentType": "COMMON",
                     "listedOn": "1980-12-12", "delistedOn": None}
STOCK_LIST_FILTERED = {"items": [STOCK_AAPL, STOCK_MSFT], "page": {"limit": 2, "nextCursor": "eyJrIjoiTVNGVCJ9"}}
STOCK_LIST_EMPTY = {"items": [], "page": {"limit": 25, "nextCursor": None}}
TRENDING = {"asOf": "2026-12-04T20:45:00Z", "ordering": "abs(changePercent) desc, volume desc, symbol asc",
            "items": [{"rank": 1, "stock": {**STOCK_AAPL, "symbol": "SMCI", "name": "Super Micro Computer, Inc. Common Stock",
                                            "price": {**PRICE_AAPL, "symbol": "SMCI", "price": 41.12, "previousClose": 36.70,
                                                      "change": 4.42, "changePercent": 12.0436}}},
                      {"rank": 2, "stock": STOCK_AAPL}],
            "page": {"limit": 2, "nextCursor": "eyJyIjoyfQ"}}
OVERVIEW = {"asOf": "2026-12-04T20:44:00Z", "marketStatus": "closed", "advancers": 2731, "decliners": 1802,
            "unchanged": 121, "unavailable": 18, "topTrending": TRENDING["items"]}
HISTORY = {"symbol": "AAPL", "range": "1M", "interval": "1d", "lastBarDate": "2026-12-04",
           "bars": [{"date": "2026-12-03", "open": 229.1, "high": 231.0, "low": 228.4, "close": 230.10,
                     "adjustedClose": 230.10, "volume": 38800400},
                    {"date": "2026-12-04", "open": 230.5, "high": 233.2, "low": 229.8, "close": 232.41,
                     "adjustedClose": 232.41, "volume": 41233100}]}
WATCHLIST = {"itemCount": 1, "maxItems": 50,
             "items": [{"symbol": "MSFT", "addedAt": "2026-12-05T09:31:02Z", "stock": STOCK_MSFT}]}
WATCHLIST_EMPTY = {"itemCount": 0, "maxItems": 50, "items": []}
WATCHLIST_ITEM = WATCHLIST["items"][0]


def err(code, message, details=None, rid="req_01JF3Q8Z5D2X"):
    return {"error": {"code": code, "message": message, "details": details or [], "requestId": rid}}


E400 = err("INVALID_ARGUMENT", "Query parameter 'limit' is invalid.", [{"field": "limit", "issue": "must be between 1 and 100"}])
E400_SYMBOL = err("INVALID_ARGUMENT", "Path parameter 'symbol' is invalid.", [{"field": "symbol", "issue": "must match ^[A-Z][A-Z0-9.]{0,9}$"}])
E401 = err("UNAUTHENTICATED", "Missing or invalid access token.")
E404 = err("NOT_FOUND", "Stock 'ABCDE' is not supported.")
E409 = err("WATCHLIST_FULL", "A Watchlist can contain at most 50 Stocks.")
E429 = err("RATE_LIMITED", "Too many requests. Retry after the time in the Retry-After header.")
E503 = err("UNAVAILABLE", "Market data is temporarily unavailable. Retry after the time in the Retry-After header.")
