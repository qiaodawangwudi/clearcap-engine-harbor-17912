# ClearCap-Engine (#17912) — Mutation Testing Report

- **Executed (UTC)**: `2026-12-31T01:31:50Z`
- **Total AST-Validated Mutants**: `24` | **Killed**: `24` | **Survived**: `0` | **Kill Rate**: **`100.00%`** (Target >= `85.0%` -> **PASSED**)
- **Total Wall Time**: `79.03s`

| Mutant ID | Module | Category | Mutation Description | Status | Killed By | Time |
|---|---|---|---|---|---|---:|
| `M_DB_01` | `app/db.py` | `wal_journal_mode` | Disable WAL mode (WAL -> DELETE) | **KILLED** | `tests/test_outputs.py::test_batch_query_p95_and_index_plan` | 2947ms |
| `M_DB_02` | `app/db.py` | `busy_timeout` | Zero out busy_timeout (5000 -> 0) | **KILLED** | `tests/test_outputs.py::test_batch_query_p95_and_index_plan` | 2613ms |
| `M_DB_03` | `app/db.py` | `foreign_keys` | Disable foreign_keys (ON -> OFF) | **KILLED** | `tests/test_outputs.py::test_batch_query_p95_and_index_plan` | 3150ms |
| `M_SCH_01` | `app/schema.py` | `batches_composite_index` | Drop composite index on settlement_batches | **KILLED** | `tests/test_outputs.py::test_batch_query_p95_and_index_plan` | 2724ms |
| `M_SCH_02` | `app/schema.py` | `items_batch_index` | Drop index on clearing_items(batch_id, item_id) | **KILLED** | `tests/test_outputs.py::test_batch_query_p95_and_index_plan` | 2542ms |
| `M_SCH_03` | `app/schema.py` | `holds_composite_index` | Drop composite index on liquidity_holds(state, expires_at_utc) | **KILLED** | `tests/test_outputs.py::test_batch_query_p95_and_index_plan` | 2943ms |
| `M_CAC_01` | `app/cache/clearing_cache.py` | `lru_capacity_eviction` | Disable max_entries LRU eviction loop | **KILLED** | `tests/test_outputs.py::test_04_clearing_cache_lru_eviction_and_ttl` | 3077ms |
| `M_CAC_02` | `app/cache/clearing_cache.py` | `cache_invalidation` | Make invalidate_all a no-op | **KILLED** | `tests/test_outputs.py::test_04_clearing_cache_lru_eviction_and_ttl` | 2862ms |
| `M_CAC_03` | `app/cache/clearing_cache.py` | `cache_ttl_expiry` | Ignore TTL expiration check on get() | **KILLED** | `tests/test_outputs.py::test_04_clearing_cache_lru_eviction_and_ttl` | 2717ms |
| `M_QRY_01` | `app/services/batch_query.py` | `batch_sort_order` | Reverse batch ORDER BY to DESC | **KILLED** | `tests/test_outputs.py::test_03_batch_query_pagination_and_item_counts` | 2469ms |
| `M_QRY_02` | `app/services/batch_query.py` | `pagination_offset` | Ignore page offset (always offset=0) | **KILLED** | `tests/test_outputs.py::test_03_batch_query_pagination_and_item_counts` | 2546ms |
| `M_QRY_03` | `app/services/batch_query.py` | `query_index_ensure` | Skip ensure_performance_indexes in query_merchant_batches | **KILLED** | `tests/test_outputs.py::test_batch_query_p95_and_index_plan` | 2648ms |
| `M_LIQ_01` | `app/services/liquidity_analytics.py` | `settled_batches_predicate` | Corrupt settled_batches SQL predicate | **KILLED** | `tests/test_outputs.py::test_06_liquidity_rollup_exact_sql_parity` | 3113ms |
| `M_LIQ_02` | `app/services/liquidity_analytics.py` | `pending_batches_predicate` | Corrupt pending_batches SQL predicate | **KILLED** | `tests/test_outputs.py::test_06_liquidity_rollup_exact_sql_parity` | 2830ms |
| `M_LIQ_03` | `app/services/liquidity_analytics.py` | `headroom_formula` | Corrupt available_headroom_cents formula | **KILLED** | `tests/test_outputs.py::test_06_liquidity_rollup_exact_sql_parity` | 2998ms |
| `M_LIQ_04` | `app/services/liquidity_analytics.py` | `cross_conn_freshness_sig` | Disable cross-connection SQL freshness signature | **KILLED** | `tests/test_outputs.py::test_12_write_then_read_freshness_cross_connection` | 3722ms |
| `M_SET_01` | `app/services/settlement_service.py` | `settlement_idempotency` | Skip idempotency_keys deduplication check | **KILLED** | `tests/test_outputs.py::test_07_settlement_idempotency_and_unique_index` | 2893ms |
| `M_SET_02` | `app/services/settlement_service.py` | `pending_status_guard` | Allow committing already-settled batches | **KILLED** | `tests/test_outputs.py::test_08_settlement_rejects_non_pending_and_overdraft` | 3019ms |
| `M_SET_03` | `app/services/settlement_service.py` | `reserve_limit_enforcement` | Relax reserve_limit_cents guard allowing overdraft | **KILLED** | `tests/test_outputs.py::test_08_settlement_rejects_non_pending_and_overdraft` | 2911ms |
| `M_SET_04` | `app/services/settlement_service.py` | `settled_balance_credit` | Skip crediting merchant settled_balance_cents | **KILLED** | `tests/test_outputs.py::test_write_then_read_freshness_dynamic_merchant` | 3795ms |
| `M_SET_05` | `app/services/settlement_service.py` | `batch_status_transition` | Keep settlement_batches status pending after commit | **KILLED** | `tests/test_outputs.py::test_concurrent_settlement_zero_overdraft` | 3240ms |
| `M_REAP_01` | `app/workers/hold_reaper.py` | `active_hold_protection` | Reap active future holds alongside expired holds | **KILLED** | `tests/test_outputs.py::test_liquidity_hold_reaper_reclaim` | 3597ms |
| `M_REAP_02` | `app/workers/hold_reaper.py` | `expired_hold_reclaim` | Disable expired hold selection predicate | **KILLED** | `tests/test_outputs.py::test_liquidity_hold_reaper_reclaim` | 3560ms |
| `M_REAP_03` | `app/workers/hold_reaper.py` | `active_hold_release` | Skip decrementing merchant active_hold_cents on hold expiry | **KILLED** | `tests/test_outputs.py::test_liquidity_hold_reaper_reclaim` | 3506ms |
