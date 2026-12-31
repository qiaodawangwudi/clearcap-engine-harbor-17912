"""Idempotently install ClearCap-Engine reference solution into CLEARCAP_APP_DIR."""
from __future__ import annotations

import os
from pathlib import Path
import shutil

SOL_DIR = Path(__file__).resolve().parent / "reference_app"
APP_ROOT = Path(os.environ.get("CLEARCAP_APP_DIR", "/app")).resolve() / "app"

FILES = (
    "db.py",
    "schema.py",
    "cache/clearing_cache.py",
    "services/batch_query.py",
    "services/liquidity_analytics.py",
    "services/settlement_service.py",
    "workers/hold_reaper.py",
)


def main() -> None:
    for rel in FILES:
        src = SOL_DIR / rel
        dst = APP_ROOT / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    print(f"Installed {len(FILES)} reference modules into {APP_ROOT}")


if __name__ == "__main__":
    main()
