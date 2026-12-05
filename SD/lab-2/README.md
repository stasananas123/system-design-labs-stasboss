# Lab 2: Quantify the Dashboard Reads

Course: Proiectarea sistemelor informatice (System Design) · Student: Ciubotaru Stanislav · Group: TI-241

## Starting point and changes since Lab 1

This lab uses the reviewed Lab 1 starting point given in the lab brief:

- The authenticated User is the direct human actor; the Market Data Provider is the external system.
- Version 1 supports Overview, Filter, Search, Stock detail, price history and one private Watchlist.
- A market price always shows the provider time or the delay. A missing price is *unavailable*, never zero.
- A User cannot read or change another User's Watchlist.

**Change compared to my Lab 1:** price alerts (DASH-3, DASH-4) and the portfolio value summary (DASH-5) are moved out of
version 1. They are new non-goals for now, because the course scope for Labs 2–6 is the read path of the Dashboard
plus the private Watchlist. DASH-1 (Watchlist) and DASH-2 (quotes, with the "unavailable, not zero" rule) stay.

Reads analysed in this lab: **Overview, Filter, Stock price, History, Watchlist, Search.**

---

## 1. Quality requirements

Every requirement is written as **measure + target + operating condition**. A fast *unavailable* response is counted
separately from a correct response: it can meet the latency target and still break availability or consistency.

### Definitions used below

| Term | Definition |
| --- | --- |
| Trading window | Exchange trading days (NYSE/Nasdaq calendar), **09:15–16:15 America/New_York**: the regular session 09:30–16:00 ([NYSE hours](https://www.nyse.com/markets/hours-calendars)) plus 15 minutes before the open and after the close, when Users prepare and review the day. |
| Off-hours window | All other time: nights, weekends and exchange holidays. |
| Correct read | HTTP 2xx whose body contains the requested data, with every price inside the freshness rule of section 1.3, or a correctly labelled *stale* value. |
| Unavailable read | Any 5xx, any request that hits the 2 s limit, or a 2xx that explicitly says the data is unavailable. |
| Usable Dashboard | In a 1-minute interval, synthetic probes of Overview, Stock price and Watchlist from two regions all return correct reads, **and** ≥ 99% of real User reads in that minute are correct. |

### 1.1 Read latency

| ID | Measure | Target | Operating condition |
| --- | --- | --- | --- |
| Q-LAT-1 | Server-side time from the moment the load balancer receives the request until the last byte of the response is sent, for **Stock price** reads. | **p95 ≤ 500 ms**, p99 ≤ 1 s ("must feel immediate"). | Trading window, up to the market-open target of section 3 (1,030 RPS at 3,000 Users). |
| Q-LAT-2 | Same start/end points, for **Overview, Filter, Search, History, Watchlist** reads. | **p95 ≤ 2 s** ("most correct reads in ≤ 2 s"). | Trading window, including 09:30–09:40 market open, at the 3,000-User tier. |
| Q-LAT-3 | Requests still running at 2 s. | The server stops the request at **2 s** and returns `503` with `Retry-After`; the UI shows "Data temporarily unavailable — retry". It is counted as an **unavailable read**, not as a slow success. | All windows. |

The percentile is computed per 5-minute bucket over correct reads only. Unavailable reads are tracked by Q-AV-1/2.

### 1.2 Availability (uptime)

| ID | Measure | Target | Budget over 30 days |
| --- | --- | --- | --- |
| Q-AV-1 | Share of 1-minute intervals in the **trading window** where the Dashboard is usable. | **99.9 % (three nines)** | ≈ 21 trading days × 7 h = **147 h** → 0.001 × 147 h = **8.8 minutes** of unusable time |
| Q-AV-2 | Share of 1-minute intervals in the **off-hours window** where the Dashboard is usable. | **99.5 % (two and a half nines)** | 720 h − 147 h = **573 h** → 0.005 × 573 h = **171.9 minutes (≈ 2 h 52 min)** |

Both windows are measured **separately** on a rolling 30-day period. Why different targets: during the trading window
prices change and Users act on them, so an outage costs the most and the traffic peak (market open) is there.
Off-hours the Dashboard only shows closing prices; this window is where planned maintenance, backfills and releases
go, so a looser target is cheaper without hurting the product promise.

### 1.3 Consistency

| ID | Measure | Target | Operating condition |
| --- | --- | --- | --- |
| Q-CON-1 | Age of a displayed Stock price = now − **provider time** (not fetch time). | Age ≤ **20 min** → shown normally with "Delayed ~15 min · as of hh:mm". 20 min < age ≤ **60 min** → shown with a visible **Stale** badge. Age > 60 min → **Unavailable** (no number shown). | Trading window. The provider's own delay is ≈ 15 min, so 20 min leaves 5 min for sync. |
| Q-CON-2 | Price shown outside trading hours. | The last accepted **closing** price is shown as "At close · date". It becomes stale if the provider time is older than the previous trading day's close. | Off-hours window. |
| Q-CON-3 | After a Watchlist change returned **2xx**, the next Watchlist read by the **same User**. | **100 %** of those reads contain the change (read-your-writes). A change that returned an error must not appear. | All windows, checked by synthetic add → read → remove → read probes every minute. |
| Q-CON-4 | Missing price. | Always shown as "Unavailable", never `0` or an empty number. | All windows. |

---

## 2. Steady-state RPS estimates

Formula: `RPS = concurrent Users × participating share × actions per User / seconds`.
Every listed User action creates one request to the Dashboard. Provider traffic is **not** derived from these numbers.

| Read | Formula per User | 300 Users | 3,000 Users | 30,000 Users |
| --- | --- | --- | --- | --- |
| Overview | N × 0.70 × 1 / 30 s | 300×0.7/30 = **7.0** | 3,000×0.7/30 = **70.0** | 30,000×0.7/30 = **700.0** |
| Filter | N × 0.50 × 3 / 60 s | 300×0.5×3/60 = **7.5** | **75.0** | **750.0** |
| Stock price | N × 0.20 × 1 / 1 s | 300×0.2 = **60.0** | **600.0** | **6,000.0** |
| History | N × 0.20 × 1 / 300 s | 300×0.2/300 = **0.2** | **2.0** | **20.0** |
| Watchlist | N × 0.60 × 1 / 60 s | 300×0.6/60 = **3.0** | **30.0** | **300.0** |
| Search | N × 0.10 × 3 / 60 s | 300×0.1×3/60 = **1.5** | **15.0** | **150.0** |
| **Total steady state** | sum | **79.2 RPS** | **792.0 RPS** | **7,920.0 RPS** |

Units: requests per second (req/s). No rounding is applied to these values. Stock price alone is **75.8 %** of the
steady traffic in every tier (60 / 79.2).

---

## 3. Market-open RPS estimates

At the open, 30 % of Users refresh Overview once within 10 s, and 60 % of that group also refresh the Watchlist.
These requests are **added** to the steady traffic (the steady Overview/Watchlist rows are not counted twice).

| Market-open calculation | 300 Users | 3,000 Users | 30,000 Users |
| --- | --- | --- | --- |
| Steady read traffic (section 2) | 79.2 | 792.0 | 7,920.0 |
| Extra Overview refresh flow = N × 0.30 × 1 / 10 s | 300×0.3/10 = 9.0 | 90.0 | 900.0 |
| Extra Watchlist refresh flow = N × 0.30 × 0.60 × 1 / 10 s | 300×0.18/10 = 5.4 | 54.0 | 540.0 |
| **Market-open subtotal** | **93.6** | **936.0** | **9,360.0** |
| 10 % capacity margin | 9.36 | 93.6 | 936.0 |
| Subtotal + margin (unrounded) | 102.96 | 1,029.6 | 10,296.0 |
| **Rounded-up market-open target** | **103 RPS** | **1,030 RPS** | **10,296 RPS** |

Only the final target is rounded up (ceil).

---

## 4. Storage estimates

### 4.1 Research: what is a "Stock" for this Dashboard?

Sources (screenshots below, observed on **2026-12-05**):

1. **Instrument definition** — Investor.gov (SEC): stocks give a share of ownership; the two main kinds are
   *common stock* (voting rights, dividends) and *preferred stock* (usually no vote, dividend priority).
   <https://www.investor.gov/introduction-investing/investing-basics/investment-products/stocks>
2. **Number of listed instruments** — Nasdaq Trader symbol directory, files `nasdaqlisted.txt` and `otherlisted.txt`
   (file creation time **12/04/2026 21:32**). I downloaded both files in the browser and counted the rows by
   exchange, ETF flag and security name:
   <https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt> ·
   <https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt>

| Count (2026-12-04 files) | Value |
| --- | --- |
| Nasdaq symbols (non-test) | 5,596, of which 1,302 ETFs |
| Nasdaq common / ordinary shares | **3,027** |
| NYSE (exchange `N`) symbols | 2,859 |
| NYSE common / ordinary shares | **1,645** |
| NYSE American common shares | 202 (excluded) |
| ADRs / depositary shares, both files | 515 (excluded) |

![Count of common stocks from the Nasdaq Trader symbol directory](assets/nasdaqtrader-symbol-directory-count.jpg)

![Investor.gov: common vs preferred stock](assets/investor-gov-stock-types.jpg)

**Product decisions for version 1**

| Decision | Choice | Reason |
| --- | --- | --- |
| Country / exchanges | United States, **NYSE and Nasdaq** only | One currency (USD), one trading calendar and one timezone; these two exchanges hold almost all US common stocks Users search for. |
| Included instruments | **Common stock and ordinary shares** (all share classes, e.g. Class A/B) | Matches the SEC definition of ownership shares that retail Users track. |
| Excluded instruments | Preferred stock, warrants, rights, units, ADRs, ETFs and funds, NYSE American | Different price semantics (funds, NAV), different data products, or low demand; adding them later only adds reference rows. |
| Inactive / delisted | Kept **read-only for 5 years** (history and identity visible, marked "Delisted", not searchable by default) | A User who had a Stock in the Watchlist still sees why it stopped updating; history stays explainable. |
| Supported Stocks | 3,027 + 1,645 = **4,672** today → planning number **5,000** | ≈ 7 % headroom for new listings and retained delisted Stocks. |

**What changed because of the research:** I first planned "all US stocks". The symbol directory shows that more than
half of the symbols are ETFs, warrants, units and depositary shares. This **changed** the scope to common stock on
NYSE + Nasdaq and **confirmed** that ~5,000 instruments is the right planning size.

### 4.2 Synced data and why it is stored

Sync frequency is an assumption: latest prices every **60 s** during the trading window; one daily bar per Stock after
the close (≈ 16:30 ET); reference data once per day before the open.

| Dataset | Fields stored (bytes) | Product need |
| --- | --- | --- |
| Stock reference | stock_id 16, symbol 8, name 48, exchange 4, instrument_type 12, currency 3, sector 24, industry 32, active 1, listed_on 4, delisted_on 4, provider_symbol 8, updated_at 8 = **172 B** | Search (symbol, name), Filter (exchange, sector, industry), Stock detail header, "Delisted" label. |
| Latest price | stock_id 16, last_price 8, previous_close 8, day_open 8, day_high 8, day_low 8, volume 8, currency 3, provider_time 8, fetched_at 8, accepted_at 8 = **91 B** | Stock price, Overview, Watchlist rows, daily change %, freshness label (provider_time). |
| Price history (daily bar) | stock_id 16, trading_date 4, open 8, high 8, low 8, close 8, adjusted_close 8, volume 8, provider_time 8, accepted_at 8 = **84 B** | History chart 1M/6M/1Y/5Y; adjusted close keeps splits correct. |
| Sync progress | scope_key 48, dataset 12, scan_id 16, position 32, status 8, last_attempt_at 8, last_success_at 8, next_allowed_at 8, failure_reason 32 = **172 B** | Resume a sync after a crash, respect provider retry time, show "last successful sync". |

Not stored: news, fundamentals, order book, intraday ticks — no version 1 flow needs them.

Representative stored records (JSON only for reading; sizes above are field sizes):

```json
{"stock_id":"7f1c…","symbol":"AAPL","name":"Apple Inc. Common Stock","exchange":"XNAS","instrument_type":"COMMON",
 "currency":"USD","sector":"Technology","industry":"Consumer Electronics","active":true,"listed_on":"1980-12-12"}
{"stock_id":"7f1c…","last_price":232.41,"previous_close":230.10,"volume":41233100,"provider_time":"2026-12-04T20:59:00Z","fetched_at":"2026-12-04T21:14:07Z"}
{"stock_id":"7f1c…","trading_date":"2026-12-04","open":230.5,"high":233.2,"low":229.8,"close":232.41,"adjusted_close":232.41,"volume":41233100}
```

### 4.3 Calculation

`history records = supported Stocks × history points per Stock per day × retained days`
History retention: **5 years ≈ 5 × 252 = 1,260 trading days**, loaded by a backfill at launch.

| Dataset | Product decision and retention | Record count calculation | Bytes / record | Raw storage |
| --- | --- | --- | --- | --- |
| Stock reference | One row per supported Stock, delisted kept 5 y | 5,000 | 172 | 860,000 B ≈ **0.86 MB** |
| Latest prices | One row per Stock, overwritten (newer provider_time only) | 5,000 | 91 | 455,000 B ≈ **0.46 MB** |
| Price history | Daily bar, 5 years | 5,000 × 1 × 1,260 = 6,300,000 | 84 | 529,200,000 B ≈ **529.2 MB** |
| Other: sync progress | 5,000 history scopes + 100 latest-price batch scopes | 5,100 | 172 | 877,200 B ≈ **0.88 MB** |
| **Total (initial, after backfill)** | | | | **531,392,200 B ≈ 531.4 MB** |

Growth:

| Period | Calculation | Raw growth |
| --- | --- | --- |
| Per trading day | 5,000 new daily bars × 84 B (latest prices are overwritten, not added) | **420,000 B ≈ 0.42 MB/day** |
| Per year | 5,000 × 252 × 84 B | **105,840,000 B ≈ 105.8 MB/year** |
| After 1 year (if old bars beyond 5 y are not yet purged) | 531.4 MB + 105.8 MB | **≈ 637.2 MB** |

Raw data only: indexes, replicas, backups and the Watchlist store are not included. The conclusion is that storage
**size** is not a design pressure; the pressure is on read rate and freshness.

---

## 5. Possible bottlenecks

| Quality | Possible bottleneck | Evidence from this lab | Possible effect | What to measure next |
| --- | --- | --- | --- | --- |
| Latency | **Stock price read path** to the Market Data Store | Stock price = 600 of 792 RPS (3k tier), 6,000 RPS at 30k; target p95 ≤ 500 ms | Store CPU or connection pool saturates → queueing → p95 above 500 ms, then 2 s timeouts | Load test the Stock price endpoint alone: p95/p99 and DB time per request at 600, 1,030 and 2,000 RPS |
| Consistency | **Sync interval + provider delay** for latest prices | Provider delay ≈ 15 min; my sync every 60 s; Q-CON-1 allows 20 min | A missed or slow sync run pushes prices past 20 min → "Stale" badges in the trading window | Distribution of `now − provider_time` per Stock during trading; sync run duration and failures |
| Consistency | **Watchlist read after write** if reads go to a lagging replica | Q-CON-3 needs 100 % read-your-writes | User adds a Stock, refreshes, and it is missing | Replica lag; synthetic add→read probe failure rate |
| Throughput | **Market-open burst** | Subtotal jumps from 792 to 936 RPS (+18 %) in 10 s; target 1,030 RPS; 10,296 RPS at 30k | Instances or DB pool cannot absorb the 10-second spike → 503s exactly at 09:30 | Spike test 0 → 1,030 RPS in 10 s; queue length, rejected requests, autoscaling reaction time |
| Availability | **Single Market Data Provider** and a single store node | Only one external source in the System Context; Q-AV-1 budget is just 8.8 min per 30 days | Provider outage → after 60 min all prices "Unavailable" (counted as unusable); one DB node failure = full outage | Provider error/timeout rate and rate-limit responses per hour; DB failover time in a failure drill |

For each row:
1. **Path/dependency:** Stock price read path; provider → collector sync path; Watchlist write/read path; whole read path at 09:30; provider and store as single dependencies.
2. **How it breaks the target:** queueing raises p95; old provider_time crosses 20/60 min; replica lag hides a confirmed write; spike exceeds capacity; outage converts every read into an unavailable read.
3. **Evidence:** RPS tables above, freshness rule Q-CON-1, availability budgets Q-AV-1/2.
4. **Measurement:** listed in the last column; a high RPS value only tells me *where to look*, it does not prove the bottleneck.

## Checklist

- [x] Measurable requirements for latency, availability, consistency (plus the 2 s limit).
- [x] Uptime targets for both parts of the day, with justification and 30-day budgets.
- [x] Steady-state and market-open RPS for 300 / 3,000 / 30,000 Users, with formulas.
- [x] Researched and defined the supported Stocks (sources, dates, screenshots).
- [x] Initial, daily and one-year raw storage.
- [x] Assumptions, units, intervals and final rounding stated.
- [x] One possible bottleneck per quality.
