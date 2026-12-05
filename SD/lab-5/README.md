# Lab 5: Model the Dashboard and Define its API

Course: Proiectarea sistemelor informatice (System Design) · Student: Ciubotaru Stanislav · Group: TI-241

This README is the `SOLUTION.md` of the lab (the course rules ask for one `README.md` per lab folder).
Source code and the generated OpenAPI are in [`api/`](api/).

```text
Data model -> endpoints -> source definitions -> OpenAPI -> client flow
```

Kept from Labs 2–4: Stock = NYSE/Nasdaq common stock (≈ 5,000), freshness from **provider time** (≤ 20 min delayed,
≤ 60 min stale, then unavailable; "at close" off-hours), daily bars for 5 years, Watchlist ≤ 50 Stocks with
read-your-writes, collector is the only writer of market data, caches hold only public data.

---

## 1. Data model

Stored fields are **snake_case**; API fields are **camelCase**. The User is an **external identity** (the `sub` claim
of the Identity Provider token), so there is no local `user` table.

### 1.1 Entities

**Stock** — a supported instrument. Identity: `stock_id` (internal UUID; the symbol can change after a rename).
Owner: Market Data Collector.

| Field | Meaning | Example | When missing |
| --- | --- | --- | --- |
| stock_id | Internal identity | `7f1c2e0a-…` | Never missing |
| symbol | Current ticker, unique among active Stocks | `AAPL` | Never missing |
| name | Security name from the provider | `Apple Inc. Common Stock` | Never missing |
| exchange | Listing exchange (MIC) | `XNAS` | Never missing |
| instrument_type | Always `COMMON` in v1 | `COMMON` | Never missing |
| currency | Trading currency | `USD` | Never missing |
| sector / industry | Classification for Filter | `Technology` / `Consumer Electronics` | `null` → shown as "Unclassified", excluded from sector filters |
| active | Still listed | `true` | Never missing |
| listed_on / delisted_on | Listing dates | `1980-12-12` / `null` | `null` = unknown / still listed |
| provider_symbol | Provider's own id | `AAPL.O` | Never missing |
| updated_at | Last reference update accepted | `2026-12-05T13:05:00Z` | Never missing |

**LatestPrice** — the newest accepted observation for one Stock (0..1 per Stock). Identity: `stock_id`.

| Field | Meaning | Example | When missing |
| --- | --- | --- | --- |
| stock_id | FK → Stock | `7f1c…` | — |
| last_price | Last trade price | `232.41` | Row absent → price **unavailable** (never 0) |
| previous_close | Close of previous trading day | `230.10` | `null` → change not computed |
| day_open, day_high, day_low | Session values | `230.50` … | `null` before the first trade |
| volume | Shares traded today | `41233100` | `null` |
| provider_time | When the provider observed the price | `2026-12-04T20:44:00Z` | Never missing (record rejected without it) |
| fetched_at | When the collector received it | `2026-12-04T21:14:07Z` | Never missing |
| accepted_at | When it was stored | `2026-12-04T21:14:08Z` | Never missing |

Rule: a row is updated only if the new `provider_time` is **newer** (an old response cannot overwrite a newer price).

**DailyBar** — one trading day of history. Identity: (`stock_id`, `trading_date`).
Fields: `open, high, low, close, adjusted_close, volume, provider_time, accepted_at` (e.g. `2026-12-04, 230.5, 233.2,
229.8, 232.41, 232.41, 41233100`). Missing day (holiday, halt) = no row; the chart does not invent a value.
Kept 5 years.

**SyncProgress** — internal; where a sync scan continues after a crash and when the next attempt is allowed.
Identity: `scope_key` (e.g. `latest-prices:batch-07`, `history:AAPL`). Fields: `dataset, scan_id, position, status,
last_attempt_at, last_success_at, next_allowed_at, failure_reason` (example: `latest-prices`, `scan-2026-12-04-1530`,
`AMZN`, `ok`, …, `next_allowed_at = 2026-12-04T20:31:00Z` after a 429). `failure_reason` is `null` when the last run
succeeded. Saved in the **same transaction** as the data it describes.

**WatchlistItem** — one Stock in one User's private Watchlist. Identity: (`owner_id`, `stock_id`).

| Field | Meaning | Example | When missing |
| --- | --- | --- | --- |
| owner_id | `sub` claim of the token (external identity) | `idp\|5f3c9a` | Never missing; never taken from the request body or URL |
| stock_id | FK → Stock | `a41b…` (MSFT) | — |
| added_at | Server time of the add | `2026-12-05T09:31:02Z` | Never missing; controlled by the server |

Rules: at most 50 items per owner; adding an existing pair changes nothing; a delisted Stock stays in the list with
its last price marked unavailable.

### 1.2 ER diagram

```mermaid
erDiagram
    STOCK ||--o| LATEST_PRICE : "has at most one"
    STOCK ||--o{ DAILY_BAR : "has history"
    STOCK ||--o{ WATCHLIST_ITEM : "is tracked in"
    EXTERNAL_USER_IDENTITY ||--o{ WATCHLIST_ITEM : "owns (owner_id = token sub)"
    SYNC_PROGRESS }o--o| STOCK : "history scope may refer to"

    STOCK {
        uuid stock_id PK
        string symbol "unique among active"
        string name
        string exchange "XNAS | XNYS"
        string instrument_type "COMMON"
        string currency "USD"
        string sector "nullable"
        string industry "nullable"
        boolean active
        date listed_on "nullable"
        date delisted_on "nullable"
        string provider_symbol
        timestamp updated_at
    }
    LATEST_PRICE {
        uuid stock_id PK, FK
        decimal last_price
        decimal previous_close "nullable"
        decimal day_open "nullable"
        decimal day_high "nullable"
        decimal day_low "nullable"
        bigint volume "nullable"
        timestamp provider_time
        timestamp fetched_at
        timestamp accepted_at
    }
    DAILY_BAR {
        uuid stock_id PK, FK
        date trading_date PK
        decimal open
        decimal high
        decimal low
        decimal close
        decimal adjusted_close
        bigint volume
        timestamp provider_time
        timestamp accepted_at
    }
    SYNC_PROGRESS {
        string scope_key PK
        string dataset
        string scan_id
        string position
        string status
        timestamp last_attempt_at
        timestamp last_success_at
        timestamp next_allowed_at
        string failure_reason "nullable"
    }
    WATCHLIST_ITEM {
        string owner_id PK "external identity"
        uuid stock_id PK, FK
        timestamp added_at
    }
    EXTERNAL_USER_IDENTITY {
        string sub "Identity Provider subject, not stored as a table"
    }
```

Data ownership: STOCK, LATEST_PRICE, DAILY_BAR and SYNC_PROGRESS live in the **Market Data Store** and are written only
by the Market Data Collector. WATCHLIST_ITEM lives in the **Watchlist Store** and is written only by the Dashboard
Application. (`stock_id` crosses the two stores as a logical reference; the add checks that the Stock exists.)

### 1.3 Stored vs derived values

| Derived value (API) | Computed from | Why not stored |
| --- | --- | --- |
| `change`, `changePercent` | `last_price`, `previous_close` | Changes with every price; one source of truth |
| `freshness` (`delayed` / `stale` / `atClose` / `unavailable`) and `ageSeconds` | `now − provider_time`, trading calendar | Depends on the time of the **read** |
| `itemCount` | count of the owner's WATCHLIST_ITEM rows | Avoids a second counter that can drift |
| `advancers`, `decliners`, `unchanged`, `unavailable` | sign of `changePercent` over Stocks with a usable price | Overview aggregate |
| Trending `rank` | ordering below | Recomputed per page (cached as a public list) |

**Trending ordering:** Stocks with a usable price (`delayed` or `atClose`) and `volume ≥ 100,000`, ordered by
`abs(changePercent)` **desc**, then `volume` desc, then `symbol` asc (stable tie-break, so pagination is deterministic).

---

## 2. Client endpoints

Base URL `https://api.dashboard.example.com`, every call with `Authorization: Bearer <access token>`.

| Product action | Method and versioned path | Parameters or body | Success | Access rule |
| --- | --- | --- | --- | --- |
| Market overview | `GET /v1/market/overview` | — | 200 `MarketOverview` | Any signed-in User |
| Trending Stocks | `GET /v1/stocks/trending` | `limit` 1–100 (25), `cursor` | 200 `TrendingList` | Any signed-in User |
| Filter Stocks | `GET /v1/stocks` | `exchange`, `sector`, `includeDelisted` (false), `sort` (`symbol`), `limit`, `cursor` | 200 `StockList` | Any signed-in User |
| Search by name or symbol | `GET /v1/stocks?q=…` (same endpoint) | `q` 1–50 chars + filters | 200 `StockList` | Any signed-in User |
| Stock detail | `GET /v1/stocks/{symbol}` | `symbol` `^[A-Z][A-Z0-9.]{0,9}$` | 200 `StockDetail` | Any signed-in User |
| Latest price | `GET /v1/stocks/{symbol}/price` | `symbol` | 200 `Price` | Any signed-in User |
| Daily history | `GET /v1/stocks/{symbol}/history` | `symbol`, `range` ∈ 1M/6M/1Y/5Y (1M) | 200 `PriceHistory` | Any signed-in User |
| Read my Watchlist | `GET /v1/me/watchlist` | — | 200 `Watchlist` | Owner = token `sub` |
| Add a Stock | `PUT /v1/me/watchlist/items/{symbol}` | `symbol`, **no body** | 201 added / 200 already present | Owner = token `sub` |
| Remove a Stock | `DELETE /v1/me/watchlist/items/{symbol}` | `symbol` | 204 (also if absent) | Owner = token `sub` |

Notes per operation:

- **Input:** unknown query parameters are ignored; invalid values → `400`. Path symbol must be upper case.
  Server-controlled fields (`addedAt`, `itemCount`, `freshness`, `providerTime`) are never accepted as input —
  the Watchlist add has no body at all.
- **Access:** there is no `/users/{id}/…` route. The owner is always the token `sub`, and every Watchlist query has
  `WHERE owner_id = :sub`, so another User's data cannot be addressed.
- **Status codes:** 200/201/204 success · 400 invalid input · 401 missing/invalid token · 404 unsupported Stock ·
  409 Watchlist full · 429 rate limited · 503 store unavailable / 2 s deadline (with `Retry-After`).
- **Error body (single format for all errors):**

```json
{"error": {"code": "INVALID_ARGUMENT", "message": "Query parameter 'limit' is invalid.",
           "details": [{"field": "limit", "issue": "must be between 1 and 100"}], "requestId": "req_01JF3Q8Z5D2X"}}
```

### 2.1 JSON examples

Filtered page — `GET /v1/stocks?q=app&exchange=XNAS&sector=Technology&limit=2`:

```json
{"items": [
  {"symbol": "AAPL", "name": "Apple Inc. Common Stock", "exchange": "XNAS", "sector": "Technology", "active": true,
   "price": {"symbol": "AAPL", "price": 232.41, "currency": "USD", "previousClose": 230.10, "change": 2.31,
             "changePercent": 1.0039, "volume": 41233100, "providerTime": "2026-12-04T20:44:00Z",
             "freshness": "delayed", "ageSeconds": 960}},
  {"symbol": "MSFT", "name": "Microsoft Corporation Common Stock", "exchange": "XNAS", "sector": "Technology", "active": true,
   "price": {"symbol": "MSFT", "price": 441.58, "previousClose": 445.02, "change": -3.44, "changePercent": -0.773, "…": "…"}}],
 "page": {"limit": 2, "nextCursor": "eyJrIjoiTVNGVCJ9"}}
```

Empty result — `GET /v1/stocks?q=zzzz` → `200 {"items": [], "page": {"limit": 25, "nextCursor": null}}`

Unavailable price (never 0) — `GET /v1/stocks/ZVZZT/price`:

```json
{"symbol": "ZVZZT", "price": null, "currency": "USD", "previousClose": null, "change": null, "changePercent": null,
 "volume": null, "providerTime": "2026-12-04T18:02:00Z", "freshness": "unavailable", "ageSeconds": 10680}
```

Watchlist add — `PUT /v1/me/watchlist/items/MSFT` → `201`:

```json
{"symbol": "MSFT", "addedAt": "2026-12-05T09:31:02Z",
 "stock": {"symbol": "MSFT", "name": "Microsoft Corporation Common Stock", "exchange": "XNAS", "sector": "Technology", "active": true, "price": {"…": "…"}}}
```

Watchlist full → `409 {"error": {"code": "WATCHLIST_FULL", "message": "A Watchlist can contain at most 50 Stocks.", "details": [], "requestId": "…"}}`

All other examples (overview, trending, detail, history, empty Watchlist, every error) are in
[`api/openapi.yaml`](api/openapi.yaml).

### 2.2 Common API policies

1. **Versioning:** major version in the path (`/v1`). *Compatible change:* adding an optional query parameter or a new
   response field (e.g. `marketCap`) — clients ignore unknown fields. *Incompatible change:* renaming `price` or
   changing `price` from number to string, or making `cursor` required → only in `/v2`, with `/v1` kept for 6 months.
2. **Authentication:** OpenID Connect; the Web App gets a short-lived JWT access token from the Identity Provider and
   sends it as a Bearer token. The API checks signature (cached JWKS), issuer, audience and expiry on every request.
3. **Pagination:** cursor-based. `limit` 1–100, default 25; the response has `page.nextCursor` (opaque, encodes the
   last sort key) or `null` on the last page. Order is always total (ties broken by `symbol`), so pages do not
   repeat or skip items when prices move.
4. **Rate limits:** 300 requests/minute per User; above that `429` with `Retry-After`. The client waits at least
   `Retry-After` seconds, retries **only GET / PUT / DELETE** (all idempotent), with exponential backoff + jitter, at
   most 3 times, and keeps showing the last data it has with its time.
5. **Collector integrations (server-side, not client endpoints):** the Market Data Collector calls the provider's
   quote, daily-bar and reference endpoints with the API key from server configuration, validates records and writes
   STOCK / LATEST_PRICE / DAILY_BAR + SYNC_PROGRESS in one transaction. Redis/L1 copies have no client endpoints.

---

## 3. OpenAPI generated from the source

Framework: **Starlette** (the ASGI toolkit FastAPI is built on) + **Pydantic v2** models. Each operation is declared
once in [`api/app/routes.py`](api/app/routes.py) with its parameters, validation, access check and response models;
both the HTTP routes and the OpenAPI document are generated from those declarations
([`api/app/openapi.py`](api/app/openapi.py)). Handlers are **stubs** marked `NOT IMPLEMENTED`: they validate input and
access, then return the example payloads.

| File | Content |
| --- | --- |
| `api/app/models.py` | Pydantic models (camelCase aliases, examples, nullable rules) |
| `api/app/routes.py` | 9 operations, validation, Bearer check, stub handlers |
| `api/app/openapi.py` | Builds OpenAPI 3.1 from the registry + `models_json_schema` |
| `api/export_openapi.py` | Generation command |
| `api/check_openapi.py` | Validates every example against its schema |
| `api/requirements.txt` | `starlette, pydantic, uvicorn, PyYAML` |
| `api/openapi.yaml` | Generated document |

Commands:

```bash
cd SD/lab-5/api
pip install -r requirements.txt
python export_openapi.py          # -> openapi.yaml
python check_openapi.py           # 51 examples checked, 0 invalid
uvicorn app.main:app --port 8000  # Swagger UI at http://localhost:8000/docs
```

Output:

```text
$ python export_openapi.py
OpenAPI 3.1.0: 9 operations, 8 paths, 18 schemas -> openapi.yaml
$ python check_openapi.py
51 examples checked, 0 invalid
$ curl -H "Authorization: Bearer <token>" "localhost:8000/v1/stocks?q=zzzz"
[HTTP 200] {"items":[],"page":{"limit":25,"nextCursor":null}}
$ curl -H "Authorization: Bearer <token>" "localhost:8000/v1/stocks?limit=500"
[HTTP 400] {"error":{"code":"INVALID_ARGUMENT","message":"Query parameter 'limit' is invalid.",...}}
$ curl "localhost:8000/v1/me/watchlist"      # no token
[HTTP 401] {"error":{"code":"UNAUTHENTICATED","message":"Missing or invalid access token.",...}}
```

Comparison with the inventory: the generated document has the same 9 operations and 8 paths as the table in
section 2; `check_openapi.py` validates every example (51) against its schema, so an example that drifts from the
source models fails the check before the document is published.

Inspection in a viewer (Swagger UI): every endpoint of the inventory is present, the `listStocks` 200 response shows
the **filteredPage** and **emptyResult** examples, and every error uses `ErrorResponse`.

![OpenAPI opened in Swagger UI](assets/swagger-ui-openapi.png)

---

## 4. Client flow

```text
Open trending Stocks -> open one Stock for more market data -> add it to Watchlist
```

| # | Call | Why |
| --- | --- | --- |
| 1 | `GET /v1/stocks/trending?limit=20` | Trending list screen |
| 2 | `GET /v1/stocks/SMCI` | Detail header + latest price (user taps SMCI) |
| 3 | `GET /v1/stocks/SMCI/history?range=1M` | Chart on the detail screen (in parallel with 2) |
| 4 | `GET /v1/me/watchlist` | Decide whether the button says "Add" or "In Watchlist" (in parallel with 2–3) |
| 5 | `PUT /v1/me/watchlist/items/SMCI` | User taps "Add to Watchlist" |

```http
GET https://api.dashboard.example.com/v1/stocks/trending?limit=20
Authorization: Bearer eyJhbGciOiJSUzI1NiIsImtpZCI6Ik…

200 {"asOf":"2026-12-04T20:45:00Z","ordering":"abs(changePercent) desc, volume desc, symbol asc",
     "items":[{"rank":1,"stock":{"symbol":"SMCI","name":"Super Micro Computer, Inc. Common Stock","exchange":"XNAS",
               "price":{"price":41.12,"changePercent":12.0436,"providerTime":"2026-12-04T20:44:00Z","freshness":"delayed"}}}, …],
     "page":{"limit":20,"nextCursor":"eyJyIjoyMH0"}}

GET /v1/stocks/SMCI                     -> 200 StockDetail (industry, listedOn, price with freshness)
GET /v1/stocks/SMCI/history?range=1M    -> 200 {"symbol":"SMCI","range":"1M","interval":"1d","lastBarDate":"2026-12-04","bars":[…]}
GET /v1/me/watchlist                    -> 200 {"itemCount":1,"maxItems":50,"items":[{"symbol":"MSFT",…}]}

PUT /v1/me/watchlist/items/SMCI         -> 201 {"symbol":"SMCI","addedAt":"2026-12-05T09:31:40Z","stock":{…}}
```

What the UI shows:

| State | Trending list | Stock detail | Add to Watchlist |
| --- | --- | --- | --- |
| Loading | Skeleton rows | Skeleton header, chart placeholder | Button shows a spinner, disabled |
| Success | Rows with price, change %, "Delayed ~15 min · as of 15:44" | Price with freshness label; chart with "as of {lastBarDate}" | Button becomes "In Watchlist ✓" (`201` or `200`) |
| Empty | "No trending Stocks right now" (`items: []`) | Price `null` → "Price unavailable"; no bars → "No history available" | — |
| Failure | `503`/network: "Market data temporarily unavailable — retry" + retry button; `401`: sign-in screen | Same; a failed history call does not hide the price | `409`: "Watchlist is full (50)"; `503`/timeout: "Not saved — try again" (retrying the `PUT` is safe) |

## Deliverables

1. This README (data model, ER diagram, endpoint inventory, JSON examples, API policies, client flow).
2. Source definitions and dependencies: [`api/`](api/) (`requirements.txt`).
3. Generated [`openapi.yaml`](api/openapi.yaml), the generation command, and the viewer screenshot above.
