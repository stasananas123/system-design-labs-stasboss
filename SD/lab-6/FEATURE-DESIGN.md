# Feature Design: Market-Data Collection with Validation, Saved Progress and Restart Recovery

Author: Ciubotaru Stanislav (TI-241) · Status: proposed for review · Parent: [SYSTEM-DESIGN.md](SYSTEM-DESIGN.md)

## 1. Problem statement

Every price the User sees comes from the Market Data Collector. **The collector must keep ≈ 5,000 latest prices
within the 20-minute freshness limit during the trading window, without ever storing invalid data, without
overwriting a newer price with an older one, and without losing or duplicating work after a crash.**
Scope: latest prices (every 60 s, trading window) and daily bars (once after the close). Reference-data sync and
backfill use the same mechanism but are not detailed here.

**Why a medium-level design is needed:** it spans three parties (Collector, Market Data Provider, Market Data
Store), owns the correctness rules for the most important stored data, and has non-trivial failure modes
(rate limits, timeouts, invalid records, commits whose confirmation is lost, overlapping runs).

## 2. Functional requirements

**MUST**
- Request latest prices in batches of 100 symbols; one pass over all supported Stocks per minute in the trading window.
- Validate each record: supported symbol, `price > 0`, `day_low ≤ price ≤ day_high` when present, `provider_time` present and not more than 2 min in the future.
- Store a latest price only if its `provider_time` is newer than the stored one.
- Save each batch's accepted records **and** the next progress position in one transaction.
- After a restart, continue from the last committed position; a repeated batch must have no extra effect.
- Respect `429 Retry-After` and use exponential backoff with jitter after timeouts.

**SHOULD**
- Reject only the invalid records of a batch and keep the valid ones (one bad symbol must not delay 99 good prices).
- Expose metrics: batches ok/failed, rejected records, run duration, age of the oldest accepted price.

**MUST NOT**
- Run two passes over the same scope at the same time.
- Move saved progress backwards or skip a batch that was not committed.
- Send provider credentials outside the Collector.

## 3. Quality targets

| ID | Measure | Target | Condition |
| --- | --- | --- | --- |
| F-QR-1 | Time for one full pass (5,000 Stocks, 50 batches) | p95 ≤ 45 s | Provider healthy, trading window |
| F-QR-2 | Share of Stocks whose accepted price age ≤ 20 min | ≥ 99.5 % of minutes | Trading window, provider healthy |
| F-QR-3 | Time from Collector restart to the next committed batch | ≤ 30 s | Store and provider healthy |
| F-QR-4 | Duplicate history rows / older-overwrites-newer events | 0 | All conditions, including replays |

Workload: 50 provider requests per minute (latest prices) + 5,000 daily-bar requests once per day (or 50 batch
requests if the provider supports batches); writes ≈ 83 rows/s average to the Market Data Store leader.

## 4. Architecture and contracts

### Component view (Market Data Collector)

```mermaid
flowchart LR
    prov["Market Data Provider<br/>[External System]"]
    store[("Market Data Store — leader<br/>latest_price, daily_bar, sync_progress, sync_lease")]
    subgraph col["Market Data Collector"]
        sch["SyncScheduler<br/>Timer, lease, retry delays"]
        coord["SyncCoordinator<br/>Selects next batch, runs the pass"]
        client["ProviderClient<br/>Credentials, quota, timeouts, classified errors"]
        val["RecordValidator<br/>Checks and normalizes records"]
        writer["MarketDataWriter<br/>Newer-only upsert + progress in one transaction"]
    end
    sch -->|"Starts a pass when due and lease held"| coord
    coord -->|"Fetch batch (deadline 5 s)"| client
    client -->|"HTTPS with API key"| prov
    coord -->|"Validate"| val
    coord -->|"Commit batch + next position"| writer
    writer -->|"SQL transaction"| store
    sch -->|"Acquire/renew lease, read next_allowed_at"| store
```

### Data and invariants

| Record | Key | Invariant |
| --- | --- | --- |
| `latest_price` | `stock_id` | Updated only `WHERE new.provider_time > stored.provider_time` (part of the same SQL statement) |
| `daily_bar` | (`stock_id`, `trading_date`) | Insert or identical no-op; a different value for the same key is rejected and logged as a provider correction |
| `sync_progress` | `scope_key` | `position` advances only if the stored `(scan_id, position)` equals the batch's starting point (compare-and-set) |
| `sync_lease` | `scope_key` | One holder; `expires_at = now + 90 s`, renewed every 30 s; a pass runs only while holding it |

Provider contract (assumed): `GET /quotes?symbols=…` → per symbol `price, previousClose, high, low, volume,
timestamp`; `429` with `Retry-After`; batches of up to 100 symbols.

## 5. Main flow and failure / recovery

```mermaid
sequenceDiagram
    participant Sch as SyncScheduler
    participant Coord as SyncCoordinator
    participant Client as ProviderClient
    participant Prov as Market Data Provider
    participant Val as RecordValidator
    participant Writer as MarketDataWriter
    participant Store as Market Data Store (leader)

    Sch->>Store: Acquire lease "latest-prices" (expires in 90 s)
    Store-->>Sch: Granted
    Sch->>Coord: Start pass (scan_id = 2026-12-05T14:31)
    loop 50 batches
        Coord->>Store: Read progress (scan_id, position)
        Store-->>Coord: position = batch 07
        Coord->>Client: Fetch batch 07 (100 symbols)
        Client->>Prov: GET /quotes
        alt Data returned
            Prov-->>Client: 100 records
            Coord->>Val: Validate
            Val-->>Coord: 99 accepted, 1 rejected (price = -1)
            Coord->>Writer: Commit 99 records + position = batch 08 (expect batch 07)
            Writer->>Store: BEGIN, newer-only upserts, CAS progress, COMMIT
            alt Commit confirmed
                Store-->>Writer: OK — success point for batch 07
            else Connection lost before confirmation
                Note over Writer,Store: Outcome unknown. Do not continue blindly.
                Coord->>Store: Re-read progress
                alt position = batch 08
                    Store-->>Coord: Batch 07 was committed → continue with 08
                else position = batch 07
                    Store-->>Coord: Not committed → repeat batch 07 (safe: newer-only upsert)
                end
            end
        else 429 Retry-After 20
            Prov-->>Client: 429
            Coord->>Store: next_allowed_at = now + 20 s, end pass, release lease
        else Timeout (5 s)
            Client-->>Coord: Timeout
            Coord->>Store: next_allowed_at = now + backoff(1 s, 2 s, 4 s … max 60 s) + jitter
        end
    end
    Note over Sch,Store: Crash at any point → lease expires after ≤ 90 s → a restarted Collector resumes from the committed position
```

**User-visible effect of failures:** none immediately; accepted prices remain. If the provider stays down, prices
age into *stale* after 20 min and *unavailable* after 60 min (System QR-4). A rejected record keeps the previous
accepted price for that Stock, which then ages normally.

**Recovery checks:** after restart, the Collector (1) waits for/acquires the lease, (2) reads `sync_progress`,
(3) if the saved `scan_id` is older than 5 minutes it starts a new pass from batch 00 instead of finishing an
outdated pass, (4) honours `next_allowed_at`.

## 6. Solutions and decision

| | **A. Polling passes with progress and lease in the Market Data Store** (chosen) | **B. Event pipeline: provider pushes / Kafka topic of quotes consumed by the Collector** |
| --- | --- | --- |
| How | Timer-driven passes; progress and lease rows in the same database as the data; one transaction per batch | Subscribe to a provider stream (or poll into a Kafka topic); consumers validate and upsert; consumer offsets mark progress |
| Freshness (F-QR-2) | ≤ 60 s poll + provider delay → comfortably under 20 min | Seconds after the provider publishes |
| Restart (F-QR-3) | Read one progress row; ≤ 30 s | Resume from committed offset; fast |
| Correctness (F-QR-4) | Data and progress committed atomically in one DB → no gap or double count | Offset commit and DB write are two systems → needs idempotent upserts + careful offset handling |
| Cost / ops | Uses the existing database; no new infrastructure | New Kafka cluster (or a streaming plan from the provider), more monitoring |
| Risk | Quota limits pass frequency | Higher provider cost; stream gaps need a backfill path anyway |

**Decision: A.** Deciding reason: the data is already ≈ 15 minutes delayed, so second-level streaming does not
improve what the User sees, while A gives **atomic data + progress** in one store with no new infrastructure.
**Negative consequence:** the whole provider quota is spent on polling even when prices do not change (most Stocks
between 16:00 and 09:30), and adding many more Stocks would require a bigger quota or longer passes.

## 7. Implementation preparation, risks and questions

Checks before release: replay the same batch twice (no change), feed an older `provider_time` (ignored), kill the
Collector between `COMMIT` and the response (resumes correctly), inject `429` and timeouts (no request before
`Retry-After`), run two Collector processes (only one holds the lease).

| Risk / question | Owner | Next action | Deadline |
| --- | --- | --- | --- |
| Is the provider's batch endpoint limited to fewer than 100 symbols? | Ciubotaru S. | Read provider docs; adjust batch size and pass time | Before implementation starts |
| Clock skew between provider and our servers (2-minute future tolerance) | Ciubotaru S. | Measure skew for 1 day; alert above 30 s | Before go-live |
| Leader failover during a pass | Ciubotaru S. | Failure drill: verify lease expiry + resume | Before go-live |
| Provider corrections to daily bars (same date, different value) | Product owner | Decide: accept corrections or flag for review | Before history sync goes live |
