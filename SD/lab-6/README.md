# Lab 6: Dashboard Design Documents

Course: Proiectarea sistemelor informatice (System Design) · Student: Ciubotaru Stanislav · Group: TI-241

Two connected engineering design documents, built on Labs 1–5:

| Document | Level | Content |
| --- | --- | --- |
| [SYSTEM-DESIGN.md](SYSTEM-DESIGN.md) | High level, whole system | Problem and scope, MUST / SHOULD / MUST NOT, quality and workload, System and Container views, records that settle state, main journey with failures, two whole-system options and the decision, risks with owners |
| [FEATURE-DESIGN.md](FEATURE-DESIGN.md) | Medium level, one feature | **Market-data collection** with validation, saved sync progress and restart recovery: why it needs a medium-level design, requirements, targets, Component view, invariants, main and failure/recovery sequence, two options and the decision, checks and risks |

Decisions in short:

- **Whole system:** a stateless API plus a separate background Collector, instead of fetching from the provider on
  demand — User traffic (1,030 RPS at the open) must not depend on a rate-limited external provider.
  Cost: prices are up to one poll (≤ 60 s) older, and sync progress must be built and operated.
- **Feature:** polling passes with progress and a lease stored in the Market Data Store, instead of an event
  pipeline — data and progress are committed atomically in one store, and the data is already ≈ 15 min delayed.
  Cost: quota is spent even when prices do not change.
