# ClearCap-Engine (#17912) — Milestone DAG & Checkpoints

```text
M1: 45kClearingLoadBaseline (12 channels, 120 merchants, 4.5k batches, 45k items, 600 holds)
 ├──> M2: CompositeIndexesAndBoundedSQLAnalytics (p95 <= 45ms, tracemalloc <= 32 MB, LRU <= 256)
 └──> M3: WALZeroOverdraftAndHoldReaper (16-thread 0 overdrafts + 400 expired holds reclaimed)
       └──> M4: CrossConnFreshnessAndHTTP (cross-connection write-then-read freshness & FastAPI e2e)
```
