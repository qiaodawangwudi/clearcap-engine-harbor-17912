"""Indexed batch expired liquidity-hold reaper restoring merchant reserve capacity (#17912)."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from app.cache.clearing_cache import CLEARING_CACHE
from app.db import get_connection
from app.schema import ensure_performance_indexes


def _parse_utc(ts: str) -> datetime:
    s = str(ts).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def reap_expired_holds(
    db_path: str | Path | None = None,
    now_utc: str | None = None,
    batch_size: int = 200,
) -> dict:
    """Reclaim expired liquidity_holds in bounded batches and atomically release active_hold_cents."""
    now_dt = _parse_utc(now_utc) if now_utc else datetime.now(timezone.utc)
    batch_size = max(1, int(batch_size))
    total_reaped = 0
    total_released = 0

    conn = get_connection(db_path)
    try:
        ensure_performance_indexes(conn)
        while True:
            conn.execute("BEGIN IMMEDIATE;")
            try:
                rows = conn.execute(
                    """
                    SELECT hold_id, merchant_id, hold_cents, expires_at_utc
                    FROM liquidity_holds
                    WHERE state = 'held'
                    ORDER BY expires_at_utc ASC, hold_id ASC
                    """
                ).fetchall()
                expired = [
                    r for r in rows if _parse_utc(r["expires_at_utc"]) <= now_dt
                ][:batch_size]
                if not expired:
                    conn.execute("COMMIT;")
                    break

                for r in expired:
                    hc = int(r["hold_cents"])
                    conn.execute(
                        "UPDATE liquidity_holds SET state = 'expired' WHERE hold_id = ?",
                        (r["hold_id"],),
                    )
                    conn.execute(
                        "UPDATE merchants SET active_hold_cents = MAX(0, active_hold_cents - ?) WHERE merchant_id = ?",
                        (hc, r["merchant_id"]),
                    )
                    total_reaped += 1
                    total_released += hc
                conn.execute("COMMIT;")
            except Exception:
                conn.execute("ROLLBACK;")
                raise

        CLEARING_CACHE.invalidate_all()
        return {"reaped": total_reaped, "released_cents": total_released}
    finally:
        conn.close()
