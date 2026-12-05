# Lab 3: Draw the Dashboard Boundary

Course: Proiectarea sistemelor informatice (System Design) · Student: Ciubotaru Stanislav · Group: TI-241

Inputs: the reviewed Lab 1 product (scope as stated at the top of [Lab 2](../lab-2/README.md)) and the Lab 2 targets:
market-open target **1,030 RPS** at 3,000 Users (Stock price ≈ 76 % of reads), Stock price p95 ≤ 500 ms,
other reads p95 ≤ 2 s, price freshness ≤ 20 min (stale ≤ 60 min, then unavailable), read-your-writes for the Watchlist.

Names used in all six diagrams:

| Name | Kind | Responsibility |
| --- | --- | --- |
| User | Person | Authenticated retail investor |
| Identity Provider | External system | Signs the User in and issues access tokens (OpenID Connect) |
| Market Data Provider | External system | Delayed prices, daily bars and Stock reference data; may return invalid data, rate-limit or time out |
| Web App | Container (runs in the browser) | Screens for Overview, Filter/Search, Stock detail, History and Watchlist; shows freshness labels |
| Dashboard Application | Container | HTTP API: checks identity and input, reads accepted market data, owns the Watchlist rules |
| Market Data Collector | Container | Only part that talks to the provider: schedules sync, validates records, saves accepted data and progress |
| Market Data Store | Container (database) | Accepted Stock reference data, latest prices, daily history, sync progress |
| Watchlist Store | Container (database) | Private Watchlist entries, owned by User id |

---

## 1. System Context

```mermaid
flowchart LR
    user["User<br/>[Person]<br/>Authenticated retail investor"]
    dash["Personal Investment Dashboard<br/>[Software System]<br/>Delayed market data and a private Watchlist"]
    idp["Identity Provider<br/>[External System]"]
    mdp["Market Data Provider<br/>[External System]"]

    user -->|"Browses, filters and searches Stocks, reads prices and history, manages own Watchlist"| dash
    user -->|"Signs in"| idp
    dash -->|"Verifies the User's access token"| idp
    dash -->|"Requests delayed prices, daily bars and reference data with server-side credentials"| mdp
    mdp -->|"Returns data with provider time, or invalid data, rate limit or timeout"| dash
```

No internal parts are shown. The provider owns its source values; the Dashboard owns how they are labelled
(delayed, stale, unavailable) for the User.

## 2. Container view

Smallest set that meets the requirements: one API application, one background collector (so User traffic never
spends provider quota and provider credentials never reach the browser), and two stores with different rules
(public market data written only by the collector; private Watchlist that needs read-your-writes).

```mermaid
flowchart TB
    user["User<br/>[Person]"]
    idp["Identity Provider<br/>[External System]"]
    mdp["Market Data Provider<br/>[External System]"]

    subgraph dash["Personal Investment Dashboard"]
        web["Web App<br/>[Container: SPA in browser]<br/>Screens and freshness labels"]
        app["Dashboard Application<br/>[Container: HTTP API]<br/>Identity and input checks, market reads, Watchlist rules"]
        col["Market Data Collector<br/>[Container: background service]<br/>Sync, validation, saving accepted data"]
        mds[("Market Data Store<br/>[Container: database]<br/>Reference data, latest prices, history, sync progress")]
        wls[("Watchlist Store<br/>[Container: database]<br/>Private Watchlist entries by User id")]
    end

    user -->|"Uses, HTTPS"| web
    user -->|"Signs in"| idp
    web -->|"Calls JSON API with access token, HTTPS"| app
    app -->|"Validates token signature and issuer (cached keys)"| idp
    app -->|"Reads accepted prices, history and reference data (read-only)"| mds
    app -->|"Reads and changes the caller's Watchlist"| wls
    col -->|"Requests data with server credentials, within quota"| mdp
    col -->|"Saves validated records and progress atomically"| mds
```

A User read **never** calls the provider. The Dashboard Application reads only accepted data; freshness is decided
from the stored provider time.

## 3. Component view: Dashboard Application

```mermaid
flowchart LR
    web["Web App<br/>[Container]"]
    idp["Identity Provider<br/>[External System]"]
    mds[("Market Data Store<br/>[Container]")]
    wls[("Watchlist Store<br/>[Container]")]

    subgraph app["Dashboard Application"]
        api["API Router<br/>Maps HTTP routes, deadlines and error format"]
        auth["Access Guard<br/>Verifies token, extracts User id"]
        val["Input Validator<br/>Checks symbols, filters, page size, ranges"]
        mq["Market Query<br/>Overview, Filter, Search, Stock detail, History"]
        fp["Freshness Policy<br/>Delayed / stale / unavailable from provider time"]
        wl["Watchlist Service<br/>Owner check, add, remove, limit of 50"]
        mrepo["Market Data Reader<br/>Read-only queries"]
        wrepo["Watchlist Repository<br/>Reads and writes by owner"]
    end

    web -->|"HTTP requests"| api
    api -->|"Authenticates each request"| auth
    auth -->|"Fetches signing keys"| idp
    api -->|"Validates parameters and body"| val
    api -->|"Market reads"| mq
    api -->|"Watchlist reads and changes"| wl
    mq -->|"Labels each price"| fp
    mq -->|"Queries accepted data"| mrepo
    wl -->|"Checks the Stock exists and is supported"| mrepo
    wl -->|"Loads and saves entries for one owner"| wrepo
    mrepo -->|"SQL reads"| mds
    wrepo -->|"SQL reads and transactional writes"| wls
```

These are code modules inside one deployable application, not separate services.

---

## 4. Sequence diagrams

### A. Sync market data

```mermaid
sequenceDiagram
    participant Sched as Market Data Collector (Scheduler)
    participant Client as Market Data Collector (Provider Client)
    participant Prov as Market Data Provider
    participant Val as Market Data Collector (Validator)
    participant MDS as Market Data Store

    Note over Sched: Timer fires every 60 s in the trading window
    Sched->>MDS: Read sync progress for "latest-prices" scope
    MDS-->>Sched: Next batch position and next allowed time
    alt Next allowed time is in the future (earlier rate limit)
        Note over Sched: Skip this run, keep accepted data
    else Allowed to run
        Sched->>Client: Fetch batch of 100 symbols, deadline 5 s
        Client->>Prov: GET quotes (API key added on the server)
        alt Provider returns data
            Prov-->>Client: Quotes with provider time
            Client-->>Sched: Batch
            Sched->>Val: Validate records
            alt All records valid
                Val-->>Sched: Accepted records
                Sched->>MDS: In one transaction: upsert prices only if provider_time is newer + save next position
                alt Commit confirmed
                    MDS-->>Sched: Committed
                    Note over MDS: Accepted data is visible to later User reads from this point
                else Store unavailable
                    MDS-->>Sched: Error
                    Note over Sched: Stop run, progress unchanged, retry next tick
                end
            else Some records invalid (negative price, unknown symbol, time in the future)
                Val-->>Sched: Valid subset + rejected list
                Sched->>MDS: Save valid subset + progress, log rejected symbols
                MDS-->>Sched: Committed
            end
        else Provider rate-limits (429 + Retry-After)
            Prov-->>Client: 429
            Client-->>Sched: Rate limited until T
            Sched->>MDS: Save next allowed time = T
        else Provider times out
            Note over Client,Prov: 5 s deadline expires
            Client-->>Sched: Timeout
            Sched->>MDS: Save next allowed time = now + backoff with jitter
        end
    end
```

Assumptions: one active collector process; the API key lives only in the collector's server configuration;
an invalid record is dropped individually so one bad symbol does not block 99 good ones. When a sync fails,
**previously accepted data stays unchanged** and keeps its old provider time, so it ages naturally into "Stale"
and later "Unavailable" according to Lab 2 Q-CON-1. Re-saving the same observation has no effect (idempotent upsert).

### B. Read the price of a Stock

```mermaid
sequenceDiagram
    actor User
    participant Web as Web App
    participant App as Dashboard Application
    participant IdP as Identity Provider
    participant MDS as Market Data Store

    User->>Web: Opens Stock detail for AAPL
    Web->>App: GET /v1/stocks/AAPL/price (Bearer token)
    App->>IdP: Get signing keys (cached, refreshed hourly)
    IdP-->>App: Keys
    alt Token missing or invalid
        App-->>Web: 401 Unauthorized
        Web-->>User: Sign in again
    else Symbol malformed
        App-->>Web: 400 Invalid symbol
        Web-->>User: "Check the symbol"
    else Valid request
        App->>MDS: Read latest accepted price for AAPL (deadline 400 ms)
        alt Store fails or deadline expires
            MDS-->>App: Error or no answer
            App-->>Web: 503 Retry-After 5
            Web-->>User: "Price temporarily unavailable"
        else Stock not supported
            MDS-->>App: No Stock row
            App-->>Web: 404 Stock not found
        else No price stored yet
            MDS-->>App: Stock row, no price
            App-->>Web: 200 status "unavailable", price null
            Web-->>User: "Price unavailable" (never 0)
        else Price stored
            MDS-->>App: 232.41, provider time 15:44 ET
            App->>App: Age = now − provider time
            alt Age ≤ 20 min
                App-->>Web: 200 status "delayed", price, providerTime
                Web-->>User: 232.41 · Delayed ~15 min · as of 15:44
            else 20 min < age ≤ 60 min
                App-->>Web: 200 status "stale", price, providerTime
                Web-->>User: 232.41 with Stale badge
            else Age > 60 min
                App-->>Web: 200 status "unavailable", price null, lastProviderTime
                Web-->>User: "Price unavailable · last update 13:02"
            end
        end
    end
```

Assumptions: a User read **does not need a new provider request**; it only reads accepted data. The age is
computed from the provider time, not from the fetch time. Off-hours, the closing price is labelled "At close".

### C. Change a private Watchlist

```mermaid
sequenceDiagram
    actor User
    participant Web as Web App
    participant App as Dashboard Application
    participant MDS as Market Data Store
    participant WLS as Watchlist Store

    User->>Web: Adds MSFT to Watchlist
    Web->>App: PUT /v1/me/watchlist/items/MSFT (Bearer token)
    alt Token invalid
        App-->>Web: 401 Unauthorized
    else Request targets another User's Watchlist (e.g. /v1/users/42/watchlist)
        App-->>Web: 403 Forbidden, nothing changed
    else Symbol malformed
        App-->>Web: 400 Invalid symbol
    else Valid request, owner = User id from the token
        App->>MDS: Does MSFT exist and is it supported?
        MDS-->>App: Yes
        App->>WLS: In one transaction: count owner's items, insert (owner, MSFT) if absent and count < 50
        alt Commit confirmed
            WLS-->>App: Inserted or already present
            Note over App,WLS: Success point: the change is durable in the Watchlist Store (leader)
            App-->>Web: 201 added (200 if already present)
            Web-->>User: "MSFT added"
        else Limit of 50 reached
            WLS-->>App: Limit reached, rolled back
            App-->>Web: 409 Watchlist full
        else Store fails or deadline expires
            WLS-->>App: Error
            App-->>Web: 503 Retry-After 5
            Web-->>User: "Not saved, try again"
        end
    end
    User->>Web: Refreshes the Watchlist
    Web->>App: GET /v1/me/watchlist
    App->>WLS: Read owner's items from the leader
    WLS-->>App: Items including MSFT
    App-->>Web: 200 list
```

Assumptions: the owner is always taken from the token, never from the URL or body, so a request cannot reach
another User's Watchlist. `PUT` on an item is idempotent: repeating it after a lost response gives the same state.
Success is reported **only after the commit is confirmed**; the next read by the same User comes from the leader and
must contain MSFT (Lab 2 Q-CON-3). After a failed change, the next read must not show MSFT.

## Checklist

- [x] System Context, Container and Component diagrams.
- [x] Three sequence diagrams (sync, price read, Watchlist change).
- [x] All six Mermaid blocks render without errors (checked with Mermaid CLI 11 before publishing).
- [x] The Component view opens only the Dashboard Application.
- [x] Normal results, rejected actions and failure results are shown.
- [x] Covers normal reads, private data, provider sync and failures.
