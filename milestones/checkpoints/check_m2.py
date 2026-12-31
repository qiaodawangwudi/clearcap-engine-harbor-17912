"""Milestone M2 Checkpoint: Composite indexes & bounded-heap SQL liquidity rollup."""
import os, sys, tracemalloc
from pathlib import Path
APP_DIR = Path(os.environ.get("CLEARCAP_APP_DIR", "/app")).resolve()
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from app.db import get_connection
from app.seed_clearing_load import seed_clearing_load_db
from app.services.batch_query import query_merchant_batches
from app.services.liquidity_analytics import compute_liquidity_rollups


def test_m2_indexes_and_bounded_memory(tmp_path: Path) -> None:
    db = tmp_path / "m2.sqlite"
    seed_clearing_load_db(db, seed=202608899, count=45000)
    query_merchant_batches(db, "M_0001", status="pending", page=1, page_size=10)
    conn = get_connection(db)
    plan = " ".join(str(r["detail"]) for r in conn.execute("EXPLAIN QUERY PLAN SELECT * FROM settlement_batches WHERE merchant_id='M_0001' AND status='pending' ORDER BY slot_utc ASC, batch_id ASC LIMIT 10").fetchall())
    conn.close()
    assert "SEARCH" in plan.upper() and "TEMP B-TREE" not in plan.upper()
    tracemalloc.start()
    try:
        rows = compute_liquidity_rollups(db)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert len(rows) == 120 and (peak / (1024 * 1024)) <= 32.0
