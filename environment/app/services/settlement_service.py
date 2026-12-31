"""Legacy settlement commit (BUG: non-atomic read-then-write overdraft race, no idempotency)."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import time

from app.db import get_connection


def commit_settlement_batch(
    db_path: str | Path | None,
    batch_id: str,
    hold_cents: int,
    idem_key: str,
    now_utc: str | None = None,
) -> dict:
    ts = now_utc or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn = get_connection(db_path)
    try:
        batch = conn.execute("SELECT * FROM settlement_batches WHERE batch_id = ?", (batch_id,)).fetchone()
        if batch is None:
            raise KeyError(batch_id)
        mid = str(batch["merchant_id"])
        m = conn.execute("SELECT * FROM merchants WHERE merchant_id = ?", (mid,)).fetchone()
        if m is None:
            raise KeyError(mid)
        # LEGACY RACE: non-atomic check-then-act allows concurrent overdraft!
        new_hold = int(m["active_hold_cents"]) + int(hold_cents)
        time.sleep(0.01)
        conn.execute(
            "UPDATE merchants SET active_hold_cents = ?, settled_balance_cents = settled_balance_cents + ? WHERE merchant_id = ?",
            (new_hold, int(batch["net_cents"]), mid),
        )
        conn.execute("UPDATE settlement_batches SET status = 'settled' WHERE batch_id = ?", (batch_id,))
        conn.commit()
        return {"batch_id": batch_id, "merchant_id": mid, "idem_key": idem_key, "hold_cents": int(hold_cents), "net_cents": int(batch["net_cents"]), "idempotent": False, "status": "settled"}
    finally:
        conn.close()
