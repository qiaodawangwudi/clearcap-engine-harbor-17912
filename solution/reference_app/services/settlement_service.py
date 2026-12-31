"""Atomic zero-overdraft concurrent merchant settlement service (#17912)."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from app.cache.clearing_cache import CLEARING_CACHE
from app.db import get_connection
from app.schema import ensure_performance_indexes


def commit_settlement_batch(
    db_path: str | Path | None,
    batch_id: str,
    hold_cents: int,
    idem_key: str,
    now_utc: str | None = None,
) -> dict:
    """Atomically commit a pending settlement batch inside BEGIN IMMEDIATE with zero-overdraft SQL guard."""
    ts = now_utc or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    hold_val = int(hold_cents)
    if hold_val < 0:
        raise ValueError("NEGATIVE_HOLD_CENTS")

    conn = get_connection(db_path)
    try:
        ensure_performance_indexes(conn)
        conn.execute("BEGIN IMMEDIATE;")
        try:
            existing = conn.execute(
                "SELECT idem_key, batch_id FROM idempotency_keys WHERE idem_key = ?",
                (idem_key,),
            ).fetchone()
            if existing is not None:
                conn.execute("COMMIT;")
                return {
                    "batch_id": existing["batch_id"],
                    "idem_key": existing["idem_key"],
                    "idempotent": True,
                    "status": "settled",
                }

            batch = conn.execute("SELECT * FROM settlement_batches WHERE batch_id = ?", (batch_id,)).fetchone()
            if batch is None:
                raise KeyError(f"Unknown batch_id: {batch_id}")
            if batch["status"] != "pending":
                raise ValueError("BATCH_NOT_PENDING")

            merchant_id = str(batch["merchant_id"])
            merchant = conn.execute("SELECT * FROM merchants WHERE merchant_id = ?", (merchant_id,)).fetchone()
            if merchant is None:
                raise KeyError(f"Unknown merchant_id: {merchant_id}")

            net_cents = int(batch["net_cents"])
            cur = conn.execute(
                """
                UPDATE merchants
                SET active_hold_cents = active_hold_cents + ?,
                    settled_balance_cents = settled_balance_cents + ?
                WHERE merchant_id = ?
                  AND (active_hold_cents + ?) <= reserve_limit_cents
                """,
                (hold_val, net_cents, merchant_id, hold_val),
            )
            if cur.rowcount != 1:
                raise ValueError("RESERVE_OVERDRAFT")

            conn.execute(
                "UPDATE settlement_batches SET status = 'settled' WHERE batch_id = ?",
                (batch_id,),
            )
            conn.execute(
                "INSERT INTO idempotency_keys(idem_key, batch_id, committed_at_utc) VALUES (?, ?, ?)",
                (idem_key, batch_id, ts),
            )
            conn.execute("COMMIT;")
        except Exception:
            conn.execute("ROLLBACK;")
            raise

        CLEARING_CACHE.invalidate_all()
        return {
            "batch_id": batch_id,
            "merchant_id": merchant_id,
            "idem_key": idem_key,
            "hold_cents": hold_val,
            "net_cents": net_cents,
            "idempotent": False,
            "status": "settled",
        }
    finally:
        conn.close()
