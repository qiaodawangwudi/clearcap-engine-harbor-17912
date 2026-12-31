"""6-table SQLite schema + composite performance indexes for ClearCap-Engine (#17912)."""
from __future__ import annotations

import sqlite3

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS merchants (
    merchant_id TEXT PRIMARY KEY,
    tier TEXT NOT NULL,
    reserve_limit_cents INTEGER NOT NULL,
    settled_balance_cents INTEGER NOT NULL,
    active_hold_cents INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS acquirer_channels (
    channel_id TEXT PRIMARY KEY,
    max_tps_quota INTEGER NOT NULL,
    fee_bps INTEGER NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settlement_batches (
    batch_id TEXT PRIMARY KEY,
    merchant_id TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    status TEXT NOT NULL,
    gross_cents INTEGER NOT NULL,
    fee_cents INTEGER NOT NULL,
    net_cents INTEGER NOT NULL,
    slot_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS clearing_items (
    item_id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL,
    merchant_id TEXT NOT NULL,
    currency TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    created_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS liquidity_holds (
    hold_id TEXT PRIMARY KEY,
    merchant_id TEXT NOT NULL,
    batch_id TEXT NOT NULL,
    hold_cents INTEGER NOT NULL,
    state TEXT NOT NULL,
    expires_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS idempotency_keys (
    idem_key TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL,
    committed_at_utc TEXT NOT NULL
);
"""

INDEX_STATEMENTS = (
    "CREATE INDEX IF NOT EXISTS idx_batches_merchant_status_slot ON settlement_batches(merchant_id, status, slot_utc, batch_id);",
    "CREATE INDEX IF NOT EXISTS idx_items_batch_item ON clearing_items(batch_id, item_id);",
    "CREATE INDEX IF NOT EXISTS idx_holds_state_exp ON liquidity_holds(state, expires_at_utc);",
    "CREATE INDEX IF NOT EXISTS idx_holds_merchant_state ON liquidity_holds(merchant_id, state);",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_idem_keys_key ON idempotency_keys(idem_key);",
)


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)
    conn.commit()


def ensure_performance_indexes(conn: sqlite3.Connection) -> None:
    """Idempotently install composite query, hold-reaper, and unique idempotency indexes."""
    for stmt in INDEX_STATEMENTS:
        conn.execute(stmt)
