"""Milestone M4 Checkpoint: Cross-connection write-then-read cache freshness."""
import os, sqlite3, sys
from pathlib import Path
APP_DIR = Path(os.environ.get("CLEARCAP_APP_DIR", "/app")).resolve()
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from app.seed_clearing_load import seed_clearing_load_db
from app.services.liquidity_analytics import compute_liquidity_rollups


def test_m4_cross_conn_freshness(tmp_path: Path) -> None:
    db = tmp_path / "m4.sqlite"
    seed_clearing_load_db(db, seed=202608899, count=45000)
    _ = compute_liquidity_rollups(db, merchant_id="M_0001")
    ext = sqlite3.connect(str(db))
    ext.execute("UPDATE merchants SET active_hold_cents = 777777 WHERE merchant_id='M_0001'")
    ext.commit()
    ext.close()
    after = compute_liquidity_rollups(db, merchant_id="M_0001")[0]
    assert after["active_hold_cents"] == 777777
