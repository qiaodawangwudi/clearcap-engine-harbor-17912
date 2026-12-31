"""Milestone M3 Checkpoint: WAL zero-overdraft settlement & hold reaper."""
import os, sys
from pathlib import Path
import pytest
APP_DIR = Path(os.environ.get("CLEARCAP_APP_DIR", "/app")).resolve()
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from app.seed_clearing_load import seed_clearing_load_db
from app.services.settlement_service import commit_settlement_batch
from app.workers.hold_reaper import reap_expired_holds


def test_m3_reaper_and_zero_overdraft(tmp_path: Path) -> None:
    db = tmp_path / "m3.sqlite"
    seed_clearing_load_db(db, seed=202608899, count=45000)
    res = reap_expired_holds(db, now_utc="2026-12-26T12:00:00Z")
    assert res == {"reaped": 400, "released_cents": 200_000_000}
    with pytest.raises(ValueError, match="RESERVE_OVERDRAFT"):
        commit_settlement_batch(db, "SB_00001", hold_cents=4_900_000, idem_key="m3_od")
