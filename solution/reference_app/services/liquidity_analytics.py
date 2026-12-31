"""Single-pass SQL GROUP BY liquidity analytics with cross-connection fresh cache (#17912)."""
from __future__ import annotations

from pathlib import Path

from app.cache.clearing_cache import CLEARING_CACHE
from app.db import get_connection
from app.schema import ensure_performance_indexes


def _freshness_signature(conn) -> tuple[int, int, int, int, int, int]:
    sb = conn.execute(
        """
        SELECT
            COUNT(*),
            COALESCE(SUM(net_cents), 0),
            COALESCE(SUM(CASE WHEN status = 'settled' THEN 1 ELSE 0 END), 0)
        FROM settlement_batches
        """
    ).fetchone()
    mc = conn.execute(
        """
        SELECT
            COUNT(*),
            COALESCE(SUM(active_hold_cents), 0),
            COALESCE(SUM(settled_balance_cents), 0)
        FROM merchants
        """
    ).fetchone()
    return (int(sb[0]), int(sb[1]), int(sb[2]), int(mc[0]), int(mc[1]), int(mc[2]))


def compute_liquidity_rollups(db_path: str | Path | None = None, merchant_id: str | None = None) -> list[dict]:
    """Compute merchant liquidity rollups via single-pass SQL GROUP BY keeping heap << 32 MB."""
    conn = get_connection(db_path)
    try:
        ensure_performance_indexes(conn)
        sig = _freshness_signature(conn)
        cache_key = f"liq:{Path(db_path).resolve() if db_path else 'default'}:{sig}:{merchant_id}"
        cached = CLEARING_CACHE.get(cache_key)
        if cached is not None:
            return cached

        where_clause = "WHERE m.merchant_id = ?" if merchant_id is not None else ""
        params = (merchant_id,) if merchant_id is not None else ()
        rows = conn.execute(
            f"""
            SELECT
                m.merchant_id,
                m.tier,
                m.reserve_limit_cents,
                m.settled_balance_cents,
                m.active_hold_cents,
                COUNT(sb.batch_id) AS batch_count,
                COALESCE(SUM(CASE WHEN sb.status = 'settled' THEN 1 ELSE 0 END), 0) AS settled_batches,
                COALESCE(SUM(CASE WHEN sb.status = 'pending' THEN 1 ELSE 0 END), 0) AS pending_batches,
                COALESCE(SUM(sb.net_cents), 0) AS total_net_cents
            FROM merchants m
            LEFT JOIN settlement_batches sb ON sb.merchant_id = m.merchant_id
            {where_clause}
            GROUP BY m.merchant_id, m.tier, m.reserve_limit_cents, m.settled_balance_cents, m.active_hold_cents
            ORDER BY m.merchant_id ASC
            """,
            params,
        ).fetchall()

        out = [
            {
                "merchant_id": r["merchant_id"],
                "tier": r["tier"],
                "reserve_limit_cents": int(r["reserve_limit_cents"]),
                "settled_balance_cents": int(r["settled_balance_cents"]),
                "active_hold_cents": int(r["active_hold_cents"]),
                "available_headroom_cents": int(r["reserve_limit_cents"]) - int(r["active_hold_cents"]),
                "batch_count": int(r["batch_count"]),
                "settled_batches": int(r["settled_batches"]),
                "pending_batches": int(r["pending_batches"]),
                "total_net_cents": int(r["total_net_cents"]),
            }
            for r in rows
        ]
        CLEARING_CACHE.set(cache_key, out)
        return out
    finally:
        conn.close()
