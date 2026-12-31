"""Milestone M1 Checkpoint: Deterministic 45k payment clearing seed."""
import os, sys
from pathlib import Path
APP_DIR = Path(os.environ.get("CLEARCAP_APP_DIR", "/app")).resolve()
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from app.seed_clearing_load import seed_clearing_load_db


def test_m1_seed_45k(tmp_path: Path) -> None:
    r1 = seed_clearing_load_db(tmp_path / "a.sqlite", seed=202608899, count=45000)
    r2 = seed_clearing_load_db(tmp_path / "b.sqlite", seed=202608899, count=45000)
    assert r1["clearing_items"] == 45000 and r1["sha256_logical"] == r2["sha256_logical"]
