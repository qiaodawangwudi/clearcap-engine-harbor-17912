"""Indexed single-query paginated settlement batch lookup service (#17912)."""
from __future__ import annotations

from pathlib import Path

from app.db import get_connection
from app.schema import ensure_performance_indexes


def query_merchant_batches(
    db_path: str | Path | None,
    merchant_id: str,
    status: str = "pending",
    page: int = 1,
    page_size: int = 20,
) -> dict:
    """Fetch paginated merchant settlement batches via indexed SQL JOIN with zero N+1 scans."""
    page = max(1, int(page))
    page_size = max(1, min(500, int(page_size)))
    offset = (page - 1) * page_size

    conn = get_connection(db_path)
    try:
        ensure_performance_indexes(conn)
        total = int(
            conn.execute(
                "SELECT COUNT(*) FROM settlement_batches WHERE merchant_id = ? AND status = ?",
                (merchant_id, status),
            ).fetchone()[0]
        )
        rows = conn.execute(
            """
            SELECT
                sb.batch_id,
                sb.merchant_id,
                sb.channel_id,
                COALESCE(ac.fee_bps, 0) AS channel_fee_bps,
                sb.status,
                sb.gross_cents,
                sb.fee_cents,
                sb.net_cents,
                sb.slot_utc,
                (SELECT COUNT(*) FROM clearing_items ci WHERE ci.batch_id = sb.batch_id) AS item_count
            FROM settlement_batches sb
            LEFT JOIN acquirer_channels ac ON ac.channel_id = sb.channel_id
            WHERE sb.merchant_id = ? AND sb.status = ?
            ORDER BY sb.slot_utc ASC, sb.batch_id ASC
            LIMIT ? OFFSET ?
            """,
            (merchant_id, status, page_size, offset),
        ).fetchall()

        items = [
            {
                "batch_id": r["batch_id"],
                "merchant_id": r["merchant_id"],
                "channel_id": r["channel_id"],
                "channel_fee_bps": int(r["channel_fee_bps"]),
                "status": r["status"],
                "gross_cents": int(r["gross_cents"]),
                "fee_cents": int(r["fee_cents"]),
                "net_cents": int(r["net_cents"]),
                "slot_utc": r["slot_utc"],
                "item_count": int(r["item_count"]),
            }
            for r in rows
        ]
        return {
            "merchant_id": merchant_id,
            "status": status,
            "page": page,
            "page_size": page_size,
            "total": total,
            "items": items,
        }
    finally:
        conn.close()
