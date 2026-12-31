# ClearCap-Engine (#17912) — Isolated Blind Model Trial Summary

- **Trial Subagent ID**: `7145368a-8180-4392-a733-7ff4a535d0f7` (`ClearCap Blind Trial Solver`)
- **Executed (UTC)**: `2026-12-31T01:31:55Z` – `2026-12-31T01:37:35Z`
- **Strict Isolation**: Workspace `trial_17912_blind/` contained **only** `task.toml`, `instruction.md`, and `environment/` (zero access to `solution/`, `tests/`, `milestones/`, `scripts/`, or `reports/`).
- **Hidden Grader Result (First Pass)**: **`19 / 19 PASSED in 4.05s` (`reward = 1.0`, `15/15` `tests/test_outputs.py` + `4/4` `milestones/checkpoints/check_m1..m4.py`)**
- **Key Empirical Metrics**:
  - Paginated query `p95 = 3.66 ms` (`<= 45 ms` target; `19.2x` speedup vs `47.83 ms` unindexed N+1 baseline)
  - Liquidity rollup peak heap `tracemalloc = 0.136 MB` (`<= 32 MB` target)
  - 16-thread cold-start concurrent settlement: `5` committed / `11` `RESERVE_OVERDRAFT`, `active_hold_cents = 5,000,000 / 5,000,000` (`0` overdrafts, `0` lock errors)
  - Expired hold reaper: `400` expired holds reclaimed (`200,000,000` cents), `200` active holds preserved
  - Cross-connection external SQLite writes reflected immediately via SQL table freshness signature
  - Token telemetry: `prompt_tokens = 231,200`, `completion_tokens = 7,960`, active execution `7,381 ms` across 11 logged steps.
- **Specification Feedback Recorded**: Blind solver noted clear cross-connection SQL freshness instructions worked on first try, and additionally included pending batch count + reserve limit sum in its freshness tuple for even broader coverage.
