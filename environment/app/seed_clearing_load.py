"""Fast deterministic 45,000-item payment clearing load generator for ClearCap-Engine (#17912)."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

from app.schema import init_schema

TIERS = ("enterprise", "growth", "standard")
CURRENCIES = ("USD", "EUR", "GBP", "SGD")
BASE_UTC = datetime(2026, 12, 20, 8, 0, 0, tzinfo=timezone.utc)
SNAPSHOT_NOW_UTC = datetime(2026, 12, 26, 12, 0, 0, tzinfo=timezone.utc)


def seed_clearing_load_db(db_path: str | Path, seed: int = 202608899, count: int = 45000) -> dict:
    """Deterministically seed 12 channels, 120 merchants, 4,500 batches, 45k clearing items & 600 holds."""
    if count < 500:
        raise ValueError("count must be >= 500")
    target = Path(db_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target.unlink()
    for sfx in ("-wal", "-shm"):
        sc = Path(str(target) + sfx)
        if sc.exists():
            sc.unlink()

    conn = sqlite3.connect(str(target))
    conn.execute("PRAGMA synchronous=OFF;")
    conn.execute("PRAGMA journal_mode=DELETE;")
    init_schema(conn)

    # 1. 12 Acquirer Channels
    channels = [(f"CH_{i + 1:02d}", 400 + (i % 4) * 150, 180 + (i % 4) * 40, "active") for i in range(12)]
    conn.executemany("INSERT INTO acquirer_channels VALUES (?, ?, ?, ?)", channels)

    # 2. 120 Merchants (M_0001..M_0100 hold 4x500,000 expired + 2x250,000 active = 2,500,000c; M_0101..M_0120 hold 0)
    merchants = []
    for midx in range(120):
        mid = f"M_{midx + 1:04d}"
        hold_c = 2_500_000 if midx < 100 else 0
        merchants.append((mid, TIERS[midx % 3], 5_000_000, 1_000_000, hold_c))
    conn.executemany("INSERT INTO merchants VALUES (?, ?, ?, ?, ?)", merchants)

    # 3. 4,500 Settlement Batches + 45,000 Clearing Items (10 items per batch for count=45000)
    n_batches = max(100, count // 10)
    items_per_batch = count // n_batches
    day_strs = [(BASE_UTC + timedelta(days=d)).strftime("%Y-%m-%d") for d in range(5)]
    salt = seed % 997

    batches = []
    items = []
    item_seq = 0
    for bidx in range(n_batches):
        bid = f"SB_{bidx + 1:05d}"
        mid_idx = bidx % 120
        mid = f"M_{mid_idx + 1:04d}"
        ch_idx = bidx % 12
        cid = f"CH_{ch_idx + 1:02d}"
        fee_bps = 180 + (ch_idx % 4) * 40
        day_str = day_strs[(bidx // 120) % 5]
        hour = 8 + ((bidx * 7 + salt) % 12)
        minute = (bidx * 13 + salt) % 60
        slot_utc = f"{day_str}T{hour:02d}:{minute:02d}:00Z"

        bucket = (bidx // 120) % 10
        if bucket < 3:
            st = "pending"
        elif bucket < 4:
            st = "processing"
        elif bucket < 9:
            st = "settled"
        else:
            st = "failed"

        gross = 0
        for j in range(items_per_batch):
            item_seq += 1
            amt = 500 + ((item_seq * 137 + salt) % 9500)
            gross += amt
            curr = CURRENCIES[(item_seq + ch_idx) % 4]
            items.append((f"CI_{item_seq:05d}", bid, mid, curr, amt, slot_utc))
        fee = (gross * fee_bps) // 10000
        net = gross - fee
        batches.append((bid, mid, cid, st, gross, fee, net, slot_utc))

    # Any remainder items attached to final batch if count not divisible by 10
    while item_seq < count:
        item_seq += 1
        items.append((f"CI_{item_seq:05d}", f"SB_{n_batches:05d}", "M_0001", "USD", 1000, f"{day_strs[0]}T08:00:00Z"))

    conn.executemany("INSERT INTO settlement_batches VALUES (?, ?, ?, ?, ?, ?, ?, ?)", batches)
    conn.executemany("INSERT INTO clearing_items VALUES (?, ?, ?, ?, ?, ?)", items)

    # 4. 600 Liquidity Holds: 400 expired (500,000c each = 200,000,000c) + 200 active future (250,000c each = 50,000,000c)
    holds = []
    exp_ts_1 = (SNAPSHOT_NOW_UTC - timedelta(minutes=90)).strftime("%Y-%m-%dT%H:%M:%SZ")
    exp_ts_2 = (SNAPSHOT_NOW_UTC - timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    fut_ts = (SNAPSHOT_NOW_UTC + timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for midx in range(100):
        mid = f"M_{midx + 1:04d}"
        for k in range(4):
            hid = f"LH_{midx * 4 + k + 1:04d}"
            ts = exp_ts_1 if k < 2 else exp_ts_2
            holds.append((hid, mid, f"SB_{midx + 1:05d}", 500_000, "held", ts))
    for midx in range(100):
        mid = f"M_{midx + 1:04d}"
        for k in range(2):
            hid = f"LH_{400 + midx * 2 + k + 1:04d}"
            holds.append((hid, mid, f"SB_{100 + midx + 1:05d}", 250_000, "held", fut_ts))
    conn.executemany("INSERT INTO liquidity_holds VALUES (?, ?, ?, ?, ?, ?)", holds)

    conn.commit()
    conn.close()

    digest = compute_seed_digest(target)
    return {
        "db_path": str(target),
        "seed": seed,
        "acquirer_channels": 12,
        "merchants": 120,
        "settlement_batches": len(batches),
        "clearing_items": len(items),
        "holds_total": 600,
        "holds_expired": 400,
        "holds_active": 200,
        "expired_hold_cents": 200_000_000,
        "sha256_logical": digest,
    }


def compute_seed_digest(db_path: str | Path) -> str:
    conn = sqlite3.connect(str(db_path))
    h = hashlib.sha256()
    for sql in (
        "SELECT COUNT(*), SUM(reserve_limit_cents), SUM(settled_balance_cents), SUM(active_hold_cents) FROM merchants",
        "SELECT status, COUNT(*), SUM(gross_cents), SUM(net_cents) FROM settlement_batches GROUP BY status ORDER BY status",
        "SELECT currency, COUNT(*), SUM(amount_cents) FROM clearing_items GROUP BY currency ORDER BY currency",
        "SELECT state, expires_at_utc, COUNT(*), SUM(hold_cents) FROM liquidity_holds GROUP BY state, expires_at_utc ORDER BY state, expires_at_utc",
    ):
        for r in conn.execute(sql).fetchall():
            h.update(json.dumps(list(r)).encode("utf-8"))
    conn.close()
    return h.hexdigest()


def main() -> None:
    p = argparse.ArgumentParser(description="Seed deterministic 45k ClearCap-Engine database.")
    p.add_argument("--seed", type=int, default=202608899)
    p.add_argument("--count", type=int, default=45000)
    p.add_argument("--db", type=str, default="/app/data/clearcap.sqlite")
    a = p.parse_args()
    print(json.dumps(seed_clearing_load_db(a.db, seed=a.seed, count=a.count), indent=2))


if __name__ == "__main__":
    main()
