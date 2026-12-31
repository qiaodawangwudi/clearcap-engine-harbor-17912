"""Legacy N+1 unindexed batch query service (BUG: full-table scan + N+1 item queries)."""
from __future__ import annotations

from pathlib import Path

from app.db import get_connection


def query_merchant_batches(
    db_path: str | Path | None,
    merchant_id: str,
    status: str = "pending",
    page: int = 1,
    page_size: int = 20,
) -> dict:
    conn = get_connection(db_path)
    try:
        all_rows = [dict(r) for r in conn.execute("SELECT * FROM settlement_batches").fetchall()]
        filtered = [r for r in all_rows if r["merchant_id"] == merchant_id and r["status"] == status]
        filtered.sort(key=lambda r: (r["slot_utc"], r["batch_id"]))
        start = (max(1, page) - 1) * page_size
        page_rows = filtered[start : start + page_size]
        items = []
        for r in page_rows:
            # LEGACY N+1: scans entire clearing_items & acquirer_channels per batch!
            ch = conn.execute("SELECT fee_bps FROM acquirer_channels WHERE channel_id = ?", (r["channel_id"],)).fetchone()
            cnt = conn.execute("SELECT COUNT(*) FROM clearing_items WHERE batch_id = ?", (r["batch_id"],)).fetchone()[0]
            items.append({
                "batch_id": r["batch_id"],
                "merchant_id": r["merchant_id"],
                "channel_id": r["channel_id"],
                "channel_fee_bps": int(ch["fee_bps"]) if ch else 0,
                "status": r["status"],
                "gross_cents": int(r["gross_cents"]),
                "fee_cents": int(r["fee_cents"]),
                "net_cents": int(r["net_cents"]),
                "slot_utc": r["slot_utc"],
                "item_count": int(cnt),
            })
        return {"merchant_id": merchant_id, "status": status, "page": page, "page_size": page_size, "total": len(filtered), "items": items}
    finally:
        conn.close()
