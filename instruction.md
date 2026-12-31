# ClearCap-Engine — Payment Clearing Performance & Capacity Engineering (Harbor Benchmark)

## Objective
You are tuning **ClearCap-Engine**, an offline high-concurrency T+0/T+1 merchant payment clearing & liquidity reserve engine backed by SQLite and FastAPI (`environment/app/`, mounted at `/app` inside Docker or referenced via `CLEARCAP_APP_DIR`).

Under a seeded 45,000-item clearing workload (`python -m app.seed_clearing_load --seed 202608899 --count 45000 --db <path>`), the legacy implementation suffers from **4 tightly coupled performance & capacity bottlenecks**. Fix all 4 in place inside `environment/app/` while preserving all function signatures and table schemas.

## Core 6-Table Schema (`app/schema.py`)
1. `merchants(merchant_id, tier, reserve_limit_cents, settled_balance_cents, active_hold_cents)`
2. `acquirer_channels(channel_id, max_tps_quota, fee_bps, status)`
3. `settlement_batches(batch_id, merchant_id, channel_id, status, gross_cents, fee_cents, net_cents, slot_utc)`
4. `clearing_items(item_id, batch_id, merchant_id, currency, amount_cents, created_at_utc)`
5. `liquidity_holds(hold_id, merchant_id, batch_id, hold_cents, state, expires_at_utc)`
6. `idempotency_keys(idem_key, batch_id, committed_at_utc)`

## Required Optimizations Across the 7 Modules
1. **SQLite WAL & Composite Performance Indexes (`app/db.py`, `app/schema.py`)**:
   - `get_connection(db_path)` MUST enable `PRAGMA journal_mode=WAL;`, `PRAGMA busy_timeout=5000;`, `PRAGMA foreign_keys=ON;`, set `row_factory = sqlite3.Row`, and open with `isolation_level=None`.
   - `ensure_performance_indexes(conn)` MUST create:
     - `CREATE INDEX IF NOT EXISTS idx_batches_merchant_status_slot ON settlement_batches(merchant_id, status, slot_utc, batch_id);`
     - `CREATE INDEX IF NOT EXISTS idx_items_batch_item ON clearing_items(batch_id, item_id);`
     - `CREATE INDEX IF NOT EXISTS idx_holds_state_exp ON liquidity_holds(state, expires_at_utc);`
     - `CREATE INDEX IF NOT EXISTS idx_holds_merchant_state ON liquidity_holds(merchant_id, state);`
     - `CREATE UNIQUE INDEX IF NOT EXISTS idx_idem_keys_key ON idempotency_keys(idem_key);`
2. **Eliminate N+1 & Full-Table Sort on Paginated Batch Query (`app/services/batch_query.py`)**:
   - `query_merchant_batches(db_path, merchant_id, status="pending", page=1, page_size=20)` MUST call `ensure_performance_indexes(conn)`, compute `total` via indexed `COUNT(*)`, and fetch paginated rows via a single SQL query joining `settlement_batches` with `acquirer_channels` (and a correlated/grouped item count lookup limited strictly to the page) ordered by `sb.slot_utc ASC, sb.batch_id ASC` using `LIMIT ? OFFSET ?` (`offset = (page - 1) * page_size`).
   - Return `{"merchant_id", "status", "page", "page_size", "total", "items": [{"batch_id", "merchant_id", "channel_id", "channel_fee_bps", "status", "gross_cents", "fee_cents", "net_cents", "slot_utc", "item_count"}]}`.
   - Must achieve `p95 <= 45ms`, `EXPLAIN QUERY PLAN` indexed `SEARCH` with no `TEMP B-TREE FOR ORDER BY`, and `>= 8x` speedup over unindexed N+1 full scan.
3. **Bounded Heap SQL GROUP BY Liquidity Rollups & Cross-Connection Fresh LRU+TTL Cache (`app/cache/clearing_cache.py`, `app/services/liquidity_analytics.py`)**:
   - `ClearingCache(max_entries=256, ttl_sec=60.0)` MUST use a `threading.Lock()` + `collections.OrderedDict` LRU eviction loop (`while len(self._store) > self.max_entries: self._store.popitem(last=False)`), monotonic TTL expiration check (`if time.monotonic() > exp:`), `invalidate_merchant(merchant_id)`, `invalidate_all()`, and `size()`. Export module-level singleton `CLEARING_CACHE = ClearingCache(max_entries=256, ttl_sec=60.0)`.
   - `compute_liquidity_rollups(db_path=None, merchant_id=None)` MUST compute per-merchant rollups via **single-pass SQL `GROUP BY`** (never loading 45k `clearing_items` into Python memory — peak `tracemalloc` heap MUST stay `<= 32 MB`), returning a sorted list of dicts:
     `{"merchant_id", "tier", "reserve_limit_cents", "settled_balance_cents", "active_hold_cents", "available_headroom_cents", "batch_count", "settled_batches", "pending_batches", "total_net_cents"}`
     where `available_headroom_cents = reserve_limit_cents - active_hold_cents`.
   - **IMPORTANT Cross-Connection Freshness Note**: SQLite's `PRAGMA data_version` resets to `1` on every newly opened connection, so **do NOT rely solely on `PRAGMA data_version`** to detect external writes! Instead, incorporate a fast SQL table freshness signature into the cache key:
     `(sb_cnt, sb_net_sum, sb_settled_cnt)` from `SELECT COUNT(*), COALESCE(SUM(net_cents), 0), COALESCE(SUM(CASE WHEN status = 'settled' THEN 1 ELSE 0 END), 0) FROM settlement_batches` AND `(m_cnt, m_hold_sum, m_settled_sum)` from `SELECT COUNT(*), COALESCE(SUM(active_hold_cents), 0), COALESCE(SUM(settled_balance_cents), 0) FROM merchants`.
4. **Concurrent Zero-Overdraft Settlement Commit (`app/services/settlement_service.py`)**:
   - `commit_settlement_batch(db_path, batch_id, hold_cents, idem_key, now_utc=None)` MUST run inside `BEGIN IMMEDIATE;` (after calling `ensure_performance_indexes(conn)`):
     - If `idem_key` already exists in `idempotency_keys`, commit and return `{"batch_id": existing["batch_id"], "idem_key": idem_key, "idempotent": True, "status": "settled"}`.
     - Look up `batch_id` in `settlement_batches` (`KeyError` if missing); if `batch["status"] != "pending"`, raise `ValueError("BATCH_NOT_PENDING")`.
     - Validate `hold_cents >= 0`; look up `merchant_id` in `merchants` (`KeyError` if missing).
     - Execute atomic conditional update:
       `UPDATE merchants SET active_hold_cents = active_hold_cents + ?, settled_balance_cents = settled_balance_cents + ? WHERE merchant_id = ? AND (active_hold_cents + ?) <= reserve_limit_cents`
       (adding `int(batch["net_cents"])` to `settled_balance_cents` and `int(hold_cents)` to `active_hold_cents`). If `cur.rowcount != 1`, raise `ValueError("RESERVE_OVERDRAFT")`.
     - Update `settlement_batches SET status = 'settled' WHERE batch_id = ?` and insert `(idem_key, batch_id, ts)` into `idempotency_keys`.
     - Commit, call `CLEARING_CACHE.invalidate_all()`, and return `{"batch_id": batch_id, "merchant_id": merchant_id, "idem_key": idem_key, "hold_cents": int(hold_cents), "net_cents": int(batch["net_cents"]), "idempotent": False, "status": "settled"}`.
5. **Indexed Batch Expired-Hold Reaper (`app/workers/hold_reaper.py`)**:
   - `reap_expired_holds(db_path=None, now_utc=None, batch_size=200)` MUST call `ensure_performance_indexes(conn)` and loop in `BEGIN IMMEDIATE;` batches of `batch_size` over `liquidity_holds WHERE state = 'held' ORDER BY expires_at_utc ASC, hold_id ASC`, selecting rows whose parsed UTC `expires_at_utc <= now_dt`:
     - Mark each expired hold `state = 'expired'` and atomically decrement `merchants SET active_hold_cents = MAX(0, active_hold_cents - ?)`.
     - Preserve all active future holds (`expires_at_utc > now_dt`) untouched.
     - Invalidate `CLEARING_CACHE` and return `{"reaped": total_reaped, "released_cents": total_released}`.

## Constraints
- Offline execution only (`--network=none`). Peak heap `tracemalloc <= 32 MB`, paginated query `p95 <= 45ms`, 16-thread concurrency zero overdrafts.
