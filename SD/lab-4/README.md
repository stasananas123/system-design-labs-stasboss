# Lab 4: Scale the Dashboard Read Path

Course: Proiectarea sistemelor informatice (System Design) · Student: Ciubotaru Stanislav · Group: TI-241

Kept from earlier labs: the quality targets of [Lab 2](../lab-2/README.md) (Stock price p95 ≤ 500 ms, other reads
p95 ≤ 2 s, price freshness from provider time: ≤ 20 min delayed, ≤ 60 min stale, then unavailable; read-your-writes
for the Watchlist) and the system boundary of [Lab 3](../lab-3/README.md).

**Changes to earlier decisions:** (1) the single Dashboard Application becomes **4 identical stateless instances**
behind a load balancer; (2) the Market Data Store gets **read replicas**; public reads go to replicas, the leader is
kept for the collector's writes; (3) a **Redis** cache and a small in-process **L1** cache are added in front of the
two busiest public reads. The Watchlist path is unchanged and still reads from its leader (read-your-writes).

---

## 1. Scale the service and route requests

### 1.1 Number of Dashboard instances

| Step | Calculation | Result |
| --- | --- | --- |
| Stock price load at 3,000 Users | given | 600 RPS |
| Target with 20 % margin | 600 × 1.20 | **720 RPS** |
| Safe capacity per instance (load test, HPA example resources) | given | 250 RPS |
| Instances needed to carry the target | ⌈720 / 250⌉ = ⌈2.88⌉ | 3 |
| Keep the target after one instance stops (N + 1) | 3 + 1 | **4 ready instances** |
| Check with one instance down | 3 × 250 = 750 RPS ≥ 720 RPS | ✔ |

No cache hit rate is assumed: the cache may be empty (cold start, Redis restart), so the instances must carry
720 RPS on their own.

### 1.2 Traffic distribution

**Choice: L7 (HTTP) load balancer with round robin over ready instances only.**

- *Why it fits:* the instances are stateless (identity comes from the access token, no server session), and price
  requests have similar cost, so spreading requests evenly is enough. L7 sees each HTTP request — not just each TCP
  connection — so one browser that keeps a long HTTP/2 connection does not pin all its requests to one instance. L7
  also terminates TLS, adds the 2 s timeout, and removes an instance from rotation when its readiness check fails.
- *Main limit:* round robin ignores how busy an instance is. If one instance slows down (GC pause, noisy neighbour,
  cold L1), it still gets 1/4 of the requests and its queue grows. Mitigation: readiness check that fails on high
  latency, and switch to *least outstanding requests* if load tests show uneven latency.
- *Not chosen:* hash by client IP gives sticky Users, which we do not need, and it concentrates traffic behind NAT or
  corporate proxies.

### 1.3 State that must survive losing an instance

| Must survive (durable, outside the instance) | May live only in the instance (lost without harm) |
| --- | --- |
| Watchlist entries → Watchlist Store (leader + standby) | L1 cache entries (rebuilt from Redis or the Market Data Store) |
| Accepted prices, history, reference data, sync progress → Market Data Store | In-flight requests (client retries GET; Watchlist `PUT`/`DELETE` are idempotent) |
| Identity → Identity Provider and the token in the browser | Cached signing keys of the Identity Provider (re-fetched) |
| Shared cache → Redis (but it is only a cache and may be lost too) | Connection pools, metrics buffers |

---

## 2. Scale the Market Data Store

Read replicas for public price reads, not counting the leader:

| Step | Calculation | Result |
| --- | --- | --- |
| Public read target | 720 RPS (same target, no cache hits assumed) | 720 RPS |
| Capacity per replica | given | 400 RPS |
| Replicas needed | ⌈720 / 400⌉ = ⌈1.8⌉ | 2 |
| Keep the target after one replica stops | 2 + 1 | **3 read replicas** (2 × 400 = 800 ≥ 720 ✔) |
| Leader | collector writes + reads that need its latest value (sync progress, coverage checks) | 1 leader, not in the read capacity |

Replica lag is acceptable for public prices because freshness is judged from the stored **provider time**, not from
when the row was written: a replica that is 2 s behind shows an older provider time, which is labelled correctly.

Updated Container view:

```mermaid
flowchart TB
    user["User<br/>[Person]"]
    idp["Identity Provider<br/>[External System]"]
    mdp["Market Data Provider<br/>[External System]"]

    subgraph dash["Personal Investment Dashboard"]
        web["Web App<br/>[SPA in browser]"]
        lb["Load Balancer<br/>[L7, round robin, TLS, 2 s timeout]"]
        subgraph apps["Dashboard Application — 4 ready instances"]
            a1["Instance 1<br/>L1 cache"]
            a2["Instance 2<br/>L1 cache"]
            a3["Instance 3<br/>L1 cache"]
            a4["Instance 4<br/>L1 cache"]
        end
        redis[("Redis<br/>[Shared cache, no persistence]")]
        col["Market Data Collector<br/>[1 active process]"]
        subgraph mds["Market Data Store"]
            leader[("Leader<br/>writes, sync progress")]
            r1[("Read replica 1")]
            r2[("Read replica 2")]
            r3[("Read replica 3")]
        end
        subgraph wls["Watchlist Store"]
            wl[("Leader<br/>Watchlist reads and writes")]
            ws[("Standby<br/>failover only")]
        end
    end

    user -->|"HTTPS"| web
    user -->|"Signs in"| idp
    web -->|"JSON API with access token"| lb
    lb -->|"Routes to ready instances"| apps
    apps -->|"Verifies tokens with cached keys"| idp
    apps -->|"GET/SET public cache entries"| redis
    apps -->|"Public market reads on cache miss"| r1
    apps -->|"Public market reads on cache miss"| r2
    apps -->|"Public market reads on cache miss"| r3
    apps -->|"Watchlist reads and writes (read-your-writes)"| wl
    wl -->|"Synchronous replication"| ws
    col -->|"Requests data within quota"| mdp
    col -->|"Writes accepted data and progress"| leader
    leader -->|"Asynchronous replication"| r1
    leader -->|"Asynchronous replication"| r2
    leader -->|"Asynchronous replication"| r3
```

---

## 3. Cache two public reads

Both cases contain **only public market data**. The Watchlist (private) is never put in a shared cache.

### 3.1 Use case 1 — Stock price

Repeated work removed: at 3,000 Users, 600 requests/s ask for prices, but the price of one Stock changes in the
store at most once per sync (every 60 s). Popular symbols are read hundreds of times between two syncs; the cache
turns those into one database read per symbol per few seconds.

| Decision | Contract |
| --- | --- |
| Key and value | Key `price:v1:{SYMBOL}` (upper-case symbol; `v1` = value format version). Value JSON: `symbol, price, currency, previousClose, providerTime, cachedAt`. No User id, no Watchlist data. |
| Source | `latest_price` row in the Market Data Store (read replica) — rebuilds an empty cache. |
| L1 lifetime | **2 s** in each instance's memory. |
| Freshness | **Plain TTL:** Redis `EX 15` s. Max extra age added by caches = 2 s + 15 s = 17 s, far below the 5 min slack between the provider delay (15 min) and the 20 min limit. The freshness label is still computed **on every response** from `providerTime`, never from `cachedAt`. |
| Failure result | L1 miss + Redis down → read replica directly (bounded, see 3.3). Replicas unavailable or the bounded fallback full → `503 Retry-After: 5`, UI shows "Price temporarily unavailable". A cached value whose provider time is > 60 min old is shown as **Unavailable**, not as a price. |

```mermaid
sequenceDiagram
    participant App as Dashboard Application (instance)
    participant L1 as L1 cache (in-process)
    participant Redis as Redis
    participant DB as Market Data Store (read replica)

    App->>L1: get price:v1:AAPL
    alt L1 hit (age ≤ 2 s)
        L1-->>App: value
    else L1 miss
        App->>Redis: GET price:v1:AAPL
        alt Redis hit
            Redis-->>App: value
            App->>L1: put (2 s)
        else Redis miss or Redis unavailable
            Redis-->>App: (nil) or error
            App->>App: Take a fallback permit (single-flight per key)
            alt Permit granted
                App->>DB: SELECT latest price for AAPL
                alt Source returns a row
                    DB-->>App: price, provider_time
                    App->>Redis: SET price:v1:AAPL ... EX 15 (ignore errors)
                    App->>L1: put (2 s)
                else Source unavailable
                    DB-->>App: error / timeout
                    App-->>App: 503 Retry-After 5 → "Price temporarily unavailable"
                end
            else No permit (fallback capacity exhausted)
                App-->>App: 503 Retry-After 5 → "Price temporarily unavailable"
            end
        end
    end
    Note over App: Label delayed / stale / unavailable from providerTime on every response
```

### 3.2 Use case 2 — Price history (daily bars)

Repeated work removed: a History read scans up to 1,260 bars (5 Y) and is the most expensive query per request,
while the data changes only **once per trading day** (after the close). Every User who opens AAPL's 1Y chart gets
the same bytes until the next close.

| Decision | Contract |
| --- | --- |
| Key and value | Key `history:v1:{SYMBOL}:{RANGE}:{INTERVAL}`, e.g. `history:v1:AAPL:1M:1d`. RANGE ∈ {1M, 6M, 1Y, 5Y}, INTERVAL = `1d`. Value JSON: `symbol, range, interval, bars[], lastBarDate, providerTime, cachedAt, freshUntil`. |
| Source | `daily_bar` rows in the Market Data Store (read replica). |
| L1 lifetime | **60 s**. |
| Freshness | **Stale-while-revalidate:** fresh for **10 min** (`freshUntil`); from 10 min to **26 h** the stale value may be served while one background refresh runs; Redis `EX 93600` (26 h) is the hard expiry. 26 h covers one missed daily bar plus slack; an older value is never served. Stale history is acceptable because only the newest bar can differ and the chart shows `lastBarDate`. |
| Failure result | Source down + value in cache → serve the cached (possibly stale) value with "History as of {lastBarDate}". Source down + no cached value → `503`, UI shows "History temporarily unavailable" and still shows the price. |

```mermaid
sequenceDiagram
    participant App as Dashboard Application (instance)
    participant L1 as L1 cache (in-process)
    participant Redis as Redis
    participant DB as Market Data Store (read replica)

    App->>L1: get history:v1:AAPL:1M:1d
    alt L1 hit (≤ 60 s)
        L1-->>App: value
    else L1 miss
        App->>Redis: GET history:v1:AAPL:1M:1d
        alt Redis hit and fresh (now < freshUntil)
            Redis-->>App: value
            App->>L1: put (60 s)
        else Redis hit but stale (freshUntil ≤ now < 26 h)
            Redis-->>App: stale value
            App-->>App: Return stale value immediately ("as of lastBarDate")
            App->>DB: Background refresh (one per key)
            alt Refresh succeeds
                DB-->>App: bars
                App->>Redis: SET ... EX 93600 with new freshUntil
            else Refresh fails
                DB-->>App: error
                Note over App,Redis: Keep the stale value, retry on a later request after 30 s
            end
        else Redis miss or Redis unavailable
            Redis-->>App: (nil) or error
            App->>DB: SELECT bars for AAPL, last month (fallback permit)
            alt Source returns bars
                DB-->>App: bars
                App->>Redis: SET history:v1:AAPL:1M:1d ... EX 93600
                App->>L1: put (60 s)
            else Source unavailable
                DB-->>App: error
                App-->>App: 503 → "History temporarily unavailable"
            end
        end
    end
```

### 3.3 Prewarming and bounded fallback

**Prewarm (09:00 ET on trading days, and after a Redis restart or failover):**
- Stock price keys for the **Overview list (50 Stocks) + the 950 Stocks that appear in the most Watchlists** →
  at most **1,000 keys**.
- History keys `1M` and `1Y` for the **top 200** of those Stocks → at most **400 keys**.
- Loaded by one job at **≤ 100 keys/s** from the read replicas (≈ 14 s in total), so the warm-up itself can never
  use more than a quarter of one replica.
- Incomplete prewarm (job stopped, replica slow): nothing is shown wrongly — missing keys are just cache misses that
  go through the bounded fallback; the job logs the percentage loaded.

**Bounded fallback to the source:** each instance allows at most **150 source reads per second** to the replicas
for cache misses (4 × 150 = 600 RPS < 3 replicas × 400), with single-flight per key so 1,000 Users asking for the same
missing key cause one database read. When the permits are exhausted, the request gets `503 Retry-After: 5` and the
UI shows "Data temporarily unavailable — retrying" while keeping any value it already shows (marked with its time).
This protects the replicas exactly at 09:30 when the cache may be cold.

---

## 4. Redis cache path with commands

Redis 7.0 run locally with `redis-server --save "" --appendonly no`. Transcript (real output, copied from the terminal; the long history value in the second `GET` is shortened with `[...]`):

```text
$ redis-cli PING
PONG
# --- Use case 1: Stock price (plain TTL) ---
127.0.0.1:6379> GET price:v1:AAPL
(nil)
127.0.0.1:6379> SET price:v1:AAPL '{"symbol":"AAPL","price":232.41,"currency":"USD","previousClose":230.10,"providerTime":"2026-12-04T20:44:00Z","cachedAt":"2026-12-04T21:00:03Z"}' EX 15
OK
127.0.0.1:6379> GET price:v1:AAPL
"{\"symbol\":\"AAPL\",\"price\":232.41,\"currency\":\"USD\",\"previousClose\":230.10,\"providerTime\":\"2026-12-04T20:44:00Z\",\"cachedAt\":\"2026-12-04T21:00:03Z\"}"
127.0.0.1:6379> TTL price:v1:AAPL
(integer) 12
# --- Use case 2: Price history, 1M daily bars (stale-while-revalidate) ---
127.0.0.1:6379> GET history:v1:AAPL:1M:1d
(nil)
127.0.0.1:6379> SET history:v1:AAPL:1M:1d '{"symbol":"AAPL","range":"1M","interval":"1d","bars":[{"date":"2026-11-05","close":224.10},{"date":"2026-11-06","close":225.32},{"date":"2026-12-04","close":232.41}],"lastBarDate":"2026-12-04","providerTime":"2026-12-04T21:00:00Z","cachedAt":"2026-12-04T21:35:12Z","freshUntil":"2026-12-04T21:45:12Z"}' EX 93600
OK
127.0.0.1:6379> GET history:v1:AAPL:1M:1d
"{\"symbol\":\"AAPL\",\"range\":\"1M\",\"interval\":\"1d\",\"bars\":[...],\"lastBarDate\":\"2026-12-04\",\"providerTime\":\"2026-12-04T21:00:00Z\",\"cachedAt\":\"2026-12-04T21:35:12Z\",\"freshUntil\":\"2026-12-04T21:45:12Z\"}"
127.0.0.1:6379> TTL history:v1:AAPL:1M:1d
(integer) 93598
# --- Persistence check (cache only) ---
127.0.0.1:6379> CONFIG GET save
1) "save"
2) ""
127.0.0.1:6379> CONFIG GET appendonly
1) "appendonly"
2) "no"
```

**`cachedAt` vs `providerTime`.** `providerTime` (20:44) is when the provider observed the price; `cachedAt` (21:00:03)
is when this copy was written to Redis. The UI label uses only `providerTime`.

**Why a Redis TTL does not prove freshness.** `TTL 12` only says the *copy* will be deleted in 12 s. If the collector
has been failing for an hour, the source row itself is an hour old; re-caching it gives a brand-new TTL to an old
price. Freshness must always be computed from `providerTime` against the Lab 2 limits.

**Persistence choice: none (no RDB, no AOF).** Redis holds only copies that can be rebuilt from the Market Data
Store. After a restart Redis is empty: every first request is a miss, goes through the bounded fallback, and the
prewarm job (section 3.3) refills the hot keys. Persistence would add disk writes and the risk of loading old
values after a restart, without making any data safer.

## Checklist

- [x] Instance count includes the 20 % margin and the loss of one instance (4 instances).
- [x] L7 + round robin, with reason and limit.
- [x] Updated Container view: load balancer, service instances, database instances; durable state survives an instance loss.
- [x] Two cache cases (Stock price, History) with contract and sequence (L1, Redis, durable source).
- [x] No private User data in keys or values.
- [x] Sequences show hits, misses, source failure and stale-while-revalidate with a failed background refresh.
- [x] Bounded prewarm and fallback with User-visible results.
- [x] redis-cli transcript per case: `GET` miss, `SET … EX`, `GET` hit, `TTL`, JSON values, persistence choice.
- [x] Explained why a Redis TTL does not prove source freshness.
- [x] Mermaid diagrams render without errors.
