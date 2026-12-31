"""Legacy hold reaper (BUG: no-op leaving expired holds blocking merchant liquidity)."""
from __future__ import annotations

from pathlib import Path


def reap_expired_holds(
    db_path: str | Path | None = None,
    now_utc: str | None = None,
    batch_size: int = 200,
) -> dict:
    _ = (db_path, now_utc, batch_size)
    return {"reaped": 0, "released_cents": 0}
