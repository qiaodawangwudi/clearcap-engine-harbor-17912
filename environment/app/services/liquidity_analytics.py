"""Legacy full-memory liquidity rollup (BUG: loads 45k items into Python memory >32MB & stale cache)."""
from __future__ import annotations

from pathlib import Path

from app.cache.clearing_cache import CLEARING_CACHE
from app.db import get_connection


def compute_liquidity_rollups(db_path: str | Path | None = None, merchant_id: str | None = None) -> list[dict]:
    key = f"stale_liq:{merchant_id}"
    cached = CLEARING_CACHE.get(key)
    if cached is not None:
        return cached
    conn = get_connection(db_path)
    try:
        # LEGACY BUG: materializes all 45k items into verbose Python objects bloating heap >32 MB!
        all_items = [dict(r) for r in conn.execute("SELECT * FROM clearing_items").fetchall()]
        _bloat = [{**x, "audit_copy": str(x) * 4} for x in all_items]
        merchants = [dict(r) for r in conn.execute("SELECT * FROM merchants ORDER BY merchant_id").fetchall()]
        batches = [dict(r) for r in conn.execute("SELECT * FROM settlement_batches").fetchall()]
        out = []
        for m in merchants:
            if merchant_id is not None and m["merchant_id"] != merchant_id:
                continue
            mb = [b for b in batches if b["merchant_id"] == m["merchant_id"]]
            out.append({
                "merchant_id": m["merchant_id"],
                "tier": m["tier"],
                "reserve_limit_cents": int(m["reserve_limit_cents"]),
                "settled_balance_cents": int(m["settled_balance_cents"]),
                "active_hold_cents": int(m["active_hold_cents"]),
                "available_headroom_cents": int(m["reserve_limit_cents"]) - int(m["active_hold_cents"]),
                "batch_count": len(mb),
                "settled_batches": sum(1 for b in mb if b["status"] == "settled"),
                "pending_batches": sum(1 for b in mb if b["status"] == "pending"),
                "total_net_cents": sum(int(b["net_cents"]) for b in mb),
            })
        CLEARING_CACHE.set(key, out)
        _ = len(_bloat)
        return out
    finally:
        conn.close()
