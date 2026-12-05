# System Design: Personal Investment Dashboard

Author: Ciubotaru Stanislav (TI-241) · Status: proposed for review · Inputs: [Lab 2](../lab-2/README.md),
[Lab 3](../lab-3/README.md), [Lab 4](../lab-4/README.md), [Lab 5](../lab-5/README.md)

## 1. Problem and scope

Retail investors follow prices in many apps and cannot tell how old a number is. **The Dashboard must show delayed
US stock prices with an honest age label** — delayed, stale or unavailable, never a fake `0` — plus history and one
private Watchlist, and stay usable through the market-open peak.

| Item | Content |
| --- | --- |
| Product promise | Personal Investment Dashboard helps individual retail investors follow the Stocks they care about in one place, with clearly labelled delayed prices, so that they always know what they are looking at and how old it is. |
| Actors | User (authenticated investor) · Identity Provider (sign-in, tokens) · Market Data Provider (delayed prices, daily bars, reference data) |
| Goals | Market overview and trending list · filter and search ≈ 5,000 NYSE/Nasdaq common stocks · Stock detail with latest price and freshness · daily history up to 5 years · private Watchlist (≤ 50) |
| Non-goals (v1) | Trading/orders · holdings and profit/loss · price alerts · real-time streaming (SSE) · ETFs, funds, preferred, ADRs · public sharing of Watchlists |
| Main constraints | Provider data is ≈ 15 min delayed and rate-limited; provider credentials must stay on the server; one provider; peak at 09:30 ET |

## 2. Functional requirements

**MUST**
- Show every price with its provider time and a label: *delayed* (age ≤ 20 min), *stale* (≤ 60 min), *unavailable* (older or missing); *at close* outside trading hours.
- Show a missing price as unavailable, never as `0`.
- Let a User filter (exchange, sector), search (symbol or name), page through results and open a Stock with its daily history.
- Let a User read, add and remove Stocks in **their own** Watchlist; after a successful change, the User's next read shows it.
- Collect market data in the background; a User read never calls the provider.

**SHOULD**
- Rank trending Stocks by `abs(changePercent)` desc, `volume` desc, `symbol` asc.
- Keep showing cached public data (with its time) during a short store or cache failure.

**MUST NOT**
- Expose provider credentials to the browser.
- Let a User read or change another User's Watchlist.
- Let an older provider response overwrite a newer accepted price.

## 3. Quality and workload

| ID | Measure | Target | Operating condition |
| --- | --- | --- | --- |
| QR-1 | Server time from load balancer to last byte, Stock price | p95 ≤ 500 ms | Trading window, 1,030 RPS (3,000 Users, market open) |
| QR-2 | Same, other reads | p95 ≤ 2 s; hard stop at 2 s → `503` | Trading window incl. 09:30–09:40 |
| QR-3 | Usable 1-minute intervals | 99.9 % trading window (8.8 min / 30 days); 99.5 % off-hours (≈ 172 min / 30 days) | Rolling 30 days, measured separately |
| QR-4 | Age of a shown price = now − provider time | ≤ 20 min normal, ≤ 60 min stale, else unavailable | Trading window |
| QR-5 | Watchlist read after a confirmed change, same User | 100 % include the change | All windows |

Workload (Lab 2): 792 RPS steady and **1,030 RPS** market-open target at 3,000 Users (Stock price ≈ 76 %); 10,296 RPS at
30,000 Users. Storage ≈ 531 MB initial raw market data, + 0.42 MB per trading day.
Assumptions: provider delay ≈ 15 min; collector polls latest prices every 60 s; 250 RPS per app instance and 400
RPS per read replica (load-test assumptions from Lab 4, to be re-measured).

## 4. Architecture

### System View

```mermaid
flowchart LR
    user["User<br/>[Person]"]
    dash["Personal Investment Dashboard<br/>[Software System]"]
    idp["Identity Provider<br/>[External System]"]
    mdp["Market Data Provider<br/>[External System]"]
    user -->|"Browses Stocks, reads prices and history, manages own Watchlist"| dash
    user -->|"Signs in"| idp
    dash -->|"Verifies access tokens"| idp
    dash -->|"Requests delayed prices, daily bars and reference data (server credentials)"| mdp
```

### Container View (overview)

```mermaid
flowchart TB
    user["User"]
    idp["Identity Provider"]
    mdp["Market Data Provider"]
    subgraph dash["Personal Investment Dashboard"]
        web["Web App<br/>SPA: screens, freshness labels"]
        lb["Load Balancer<br/>L7, TLS, 2 s timeout"]
        app["Dashboard Application × 4<br/>Stateless API, access checks, L1 cache"]
        redis[("Redis<br/>Public read cache, no persistence")]
        col["Market Data Collector<br/>Sync, validation, progress"]
        mds[("Market Data Store<br/>Leader + 3 read replicas")]
        wls[("Watchlist Store<br/>Leader + standby")]
    end
    user --> web
    user -->|"Signs in"| idp
    web -->|"JSON /v1 with Bearer token"| lb --> app
    app -->|"Token keys"| idp
    app -->|"Public cache"| redis
    app -->|"Public reads (replicas)"| mds
    app -->|"Private reads/writes (leader)"| wls
    col -->|"Quota-limited requests"| mdp
    col -->|"Accepted data + progress, one transaction (leader)"| mds
```

**Records that settle important state**

| Fact | Settled by | Written by |
| --- | --- | --- |
| Latest accepted price and its age | `latest_price` row (`provider_time`) in the Market Data Store leader | Collector only, newer-only upsert |
| History | `daily_bar` (`stock_id`, `trading_date`) | Collector only |
| Where a sync continues | `sync_progress`, committed with the data | Collector only |
| What a User tracks | `watchlist_item` (`owner_id`, `stock_id`) on the Watchlist leader | Dashboard Application, owner from token |
| Who the User is | Identity Provider token `sub` | Identity Provider |

Redis and L1 entries settle nothing; they are disposable copies.

## 5. Main flow and failures

Journey at the system boundary: **open a Stock → see its price and chart → add it to the Watchlist.**

```mermaid
sequenceDiagram
    actor User
    participant Dash as Personal Investment Dashboard
    participant IdP as Identity Provider
    User->>IdP: Sign in
    IdP-->>User: Access token
    User->>Dash: Open SMCI (price + 1M history)
    alt Data available
        Dash-->>User: 41.12 · Delayed ~15 min · as of 15:44, chart as of 2026-12-04
    else Market Data Store unavailable and nothing cached
        Dash-->>User: "Market data temporarily unavailable — retry" (503)
    end
    User->>Dash: Add SMCI to my Watchlist
    alt Change committed
        Dash-->>User: "In Watchlist ✓" — success point: watchlist_item committed on the leader
    else Watchlist Store unavailable
        Dash-->>User: "Not saved — try again" (nothing changed, retry is safe)
    end
```

Dependency failure visible to the User: if the **Market Data Provider** is down, reads keep working from accepted
data; prices turn **stale** after 20 min and **unavailable** after 60 min — the User is never shown an old price as
current.

## 6. Solutions and decision

Both options meet the same requirements (sections 2–3).

| | **A. API application + separate background Collector** (chosen) | **B. One application that fetches from the provider on demand, behind Redis** |
| --- | --- | --- |
| How | Collector polls the provider every 60 s, validates and stores accepted data; API instances read only the store and caches | Each API instance calls the provider on a cache miss and stores the answer in Redis (and the DB for history) |
| QR-1/QR-2 | Reads never wait on the provider; latency depends on our store and caches | A miss waits on provider latency (hundreds of ms to seconds); p95 ≤ 500 ms at 09:30 depends on the provider |
| QR-3 | Provider outage only ages data | Provider outage or rate limit at peak directly fails User reads |
| QR-4 | Age from stored provider time; one controlled poll rate | Freshness depends on which User happens to miss the cache |
| Provider quota | Fixed: ≈ 50 batch requests/min for 5,000 Stocks | Grows with User traffic and number of instances; bursts at the open |
| Credentials | Only in the Collector | In every API instance |
| Cost | One more deployable, sync-progress logic, a store for accepted prices | Fewer parts; no sync progress to maintain |

**Decision: A.** Deciding reason: User traffic (1,030 RPS at the open, 10,296 at 30k Users) must not be coupled to
an external, rate-limited provider; with A the read path's latency and availability depend only on components we run.
**Negative consequence:** every price is up to one poll interval (≤ 60 s) older than in B, and we must build and
operate sync progress, validation and recovery (see [FEATURE-DESIGN.md](FEATURE-DESIGN.md)).

## 7. Risks and open questions

| Item | Owner | Next action | Must be answered by |
| --- | --- | --- | --- |
| Provider quota may not allow 5,000 symbols every 60 s | Ciubotaru S. (backend) | Get the contract limits; measure requests/min in a 1-day trial | Before choosing the provider plan |
| 250 RPS/instance and 400 RPS/replica are assumptions | Ciubotaru S. | Load test price endpoint 600 → 2,000 RPS; spike test 0 → 1,030 RPS in 10 s | Before the first production market open |
| Single Market Data Provider = single point of failure for freshness | Product owner | Decide whether a second provider is worth the cost | Before v2 planning |
| Delisting/rename handling (symbol changes while in Watchlists) | Ciubotaru S. | Confirm provider corporate-action feed; add test cases | Before reference-data sync goes live |
| Legal display terms for delayed data | Product owner | Read the provider display agreement (label wording, attribution) | Before public launch |
