"""15 Independent Black-Box Performance, Capacity, Concurrency & Anti-Cheat Tests for ClearCap-Engine (#17912)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import importlib
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import time
import tracemalloc

from fastapi.testclient import TestClient
import pytest

APP_DIR = Path(os.environ.get("CLEARCAP_APP_DIR", "/app")).resolve()
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))


def _load_modules():
    for name in list(sys.modules):
        if name == "app" or name.startswith("app."):
            del sys.modules[name]
    importlib.invalidate_caches()
    import app.db as db_mod
    import app.schema as schema_mod
    import app.seed_clearing_load as seed_mod
    import app.cache.clearing_cache as cache_mod
    import app.services.batch_query as query_mod
    import app.services.liquidity_analytics as liq_mod
    import app.services.settlement_service as settle_mod
    import app.workers.hold_reaper as reap_mod
    import app.main as main_mod
    return db_mod, schema_mod, seed_mod, cache_mod, query_mod, liq_mod, settle_mod, reap_mod, main_mod


@pytest.fixture(scope="module")
def golden_45k_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    _, _, seed_mod, *_ = _load_modules()
    p = tmp_path_factory.mktemp("golden_45k_cc") / "golden_clearcap.sqlite"
    seed_mod.seed_clearing_load_db(p, seed=202608899, count=45000)
    return p


@pytest.fixture
def work_db(golden_45k_db: Path, tmp_path: Path) -> Path:
    dst = tmp_path / "clearcap.sqlite"
    shutil.copy2(golden_45k_db, dst)
    return dst


def test_01_deterministic_45k_seed_parity(tmp_path: Path) -> None:
    """AC1: Double deterministic seed generates identical 45k payment clearing DB."""
    _, _, seed_mod, *_ = _load_modules()
    r1 = seed_mod.seed_clearing_load_db(tmp_path / "a.sqlite", seed=202608899, count=45000)
    r2 = seed_mod.seed_clearing_load_db(tmp_path / "b.sqlite", seed=202608899, count=45000)
    assert r1["clearing_items"] == 45000
    assert r1["settlement_batches"] == 4500
    assert r1["holds_expired"] == 400 and r1["holds_active"] == 200
    assert r1["sha256_logical"] == r2["sha256_logical"]


def test_batch_query_p95_and_index_plan(work_db: Path) -> None:
    """Bottleneck 1: WAL + composite indexes created & used without temp B-tree, p95 <= 45ms."""
    db_mod, _, _, _, query_mod, *_ = _load_modules()
    raw = sqlite3.connect(str(work_db))
    for (iname,) in raw.execute("SELECT name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL").fetchall():
        raw.execute(f'DROP INDEX IF EXISTS "{iname}"')
    raw.commit()
    raw.close()

    query_mod.query_merchant_batches(work_db, "M_0001", status="pending", page=1, page_size=10)
    conn = db_mod.get_connection(work_db)
    try:
        assert str(conn.execute("PRAGMA journal_mode;").fetchone()[0]).lower() == "wal"
        assert int(conn.execute("PRAGMA busy_timeout;").fetchone()[0]) >= 5000
        assert int(conn.execute("PRAGMA foreign_keys;").fetchone()[0]) == 1

        plan_sb = " ".join(
            str(r["detail"])
            for r in conn.execute(
                "EXPLAIN QUERY PLAN SELECT * FROM settlement_batches WHERE merchant_id = 'M_0001' AND status = 'pending' ORDER BY slot_utc ASC, batch_id ASC LIMIT 20"
            ).fetchall()
        )
        assert "SEARCH" in plan_sb.upper() and "SCAN settlement_batches" not in plan_sb
        assert "USE TEMP B-TREE FOR ORDER BY" not in plan_sb.upper()

        plan_items = " ".join(
            str(r["detail"])
            for r in conn.execute("EXPLAIN QUERY PLAN SELECT COUNT(*) FROM clearing_items WHERE batch_id = 'SB_00001'").fetchall()
        )
        assert "SEARCH" in plan_items.upper() and "SCAN clearing_items" not in plan_items

        plan_holds = " ".join(
            str(r["detail"])
            for r in conn.execute(
                "EXPLAIN QUERY PLAN SELECT * FROM liquidity_holds WHERE state = 'held' AND expires_at_utc <= '2026-12-26T12:00:00Z'"
            ).fetchall()
        )
        assert "SEARCH" in plan_holds.upper() and "SCAN liquidity_holds" not in plan_holds
    finally:
        conn.close()

    lat_ms = []
    for _ in range(20):
        t0 = time.perf_counter()
        res = query_mod.query_merchant_batches(work_db, "M_0001", status="pending", page=1, page_size=10)
        lat_ms.append((time.perf_counter() - t0) * 1000.0)
        assert len(res["items"]) > 0
    lat_ms.sort()
    p95 = lat_ms[int(0.95 * len(lat_ms)) - 1]
    assert p95 <= 45.0, f"p95 latency {p95:.2f}ms exceeded 45ms target"


def test_03_batch_query_pagination_and_item_counts(work_db: Path) -> None:
    """Bottleneck 1: Exact pagination order, offset parity, and joined acquirer fee_bps + item_count."""
    _, _, _, _, query_mod, *_ = _load_modules()
    p1 = query_mod.query_merchant_batches(work_db, "M_0001", status="settled", page=1, page_size=5)
    p2 = query_mod.query_merchant_batches(work_db, "M_0001", status="settled", page=2, page_size=5)
    assert p1["total"] >= 15
    assert len(p1["items"]) == 5 and len(p2["items"]) == 5
    assert p1["items"][0]["batch_id"] != p2["items"][0]["batch_id"]
    keys1 = [(x["slot_utc"], x["batch_id"]) for x in p1["items"]]
    keys2 = [(x["slot_utc"], x["batch_id"]) for x in p2["items"]]
    assert keys1 == sorted(keys1) and keys2 == sorted(keys2) and keys1[-1] < keys2[0]
    assert all(x["item_count"] == 10 and x["channel_fee_bps"] >= 180 for x in p1["items"])


def test_04_clearing_cache_lru_eviction_and_ttl() -> None:
    """Bottleneck 2: ClearingCache strictly bounds entries <= max_entries, expires TTL, and invalidates."""
    _, _, _, cache_mod, *_ = _load_modules()
    c = cache_mod.ClearingCache(max_entries=16, ttl_sec=0.05)
    for i in range(40):
        c.set(f"k_{i}", i)
    assert c.size() == 16
    assert c.get("k_0") is None and c.get("k_39") == 39
    time.sleep(0.08)
    assert c.get("k_39") is None
    c.set("m:M_0001", {"v": 1})
    c.invalidate_all()
    assert c.size() == 0 and c.get("m:M_0001") is None


def test_bounded_heap_and_lru_cache(work_db: Path) -> None:
    """Bottleneck 2: Single-pass SQL GROUP BY keeps tracemalloc peak <= 32 MB & cache <= 256."""
    _, _, _, cache_mod, _, liq_mod, *_ = _load_modules()
    cache_mod.CLEARING_CACHE.invalidate_all()

    tracemalloc.start()
    try:
        rows = liq_mod.compute_liquidity_rollups(work_db)
        for i in range(300):
            cache_mod.CLEARING_CACHE.set(f"probe_{i}", i)
        _, peak_bytes = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    peak_mb = peak_bytes / (1024 * 1024)
    assert len(rows) == 120
    assert peak_mb <= 32.0, f"Heap peak {peak_mb:.2f} MB exceeded 32 MB cap"
    assert cache_mod.CLEARING_CACHE.size() <= 256


def test_06_liquidity_rollup_exact_sql_parity(work_db: Path) -> None:
    """Bottleneck 2: Rollup aggregates match direct ground-truth SQL over all 120 merchants."""
    _, _, _, _, _, liq_mod, *_ = _load_modules()
    rows = liq_mod.compute_liquidity_rollups(work_db)
    assert len(rows) == 120

    raw = sqlite3.connect(str(work_db))
    m1_tot, m1_net, m1_set, m1_pend = raw.execute(
        """
        SELECT COUNT(*), SUM(net_cents),
               SUM(CASE WHEN status='settled' THEN 1 ELSE 0 END),
               SUM(CASE WHEN status='pending' THEN 1 ELSE 0 END)
        FROM settlement_batches WHERE merchant_id = 'M_0001'
        """
    ).fetchone()
    raw.close()

    r1 = rows[0]
    assert r1["merchant_id"] == "M_0001"
    assert r1["batch_count"] == m1_tot
    assert r1["total_net_cents"] == m1_net
    assert r1["settled_batches"] == m1_set
    assert r1["pending_batches"] == m1_pend
    assert r1["available_headroom_cents"] == 5_000_000 - 2_500_000


def test_07_settlement_idempotency_and_unique_index(work_db: Path) -> None:
    """Bottleneck 3: Repeated idem_key is idempotent and UNIQUE index blocks duplicate keys."""
    db_mod, _, _, _, _, _, settle_mod, *_ = _load_modules()
    raw = sqlite3.connect(str(work_db))
    bid = raw.execute("SELECT batch_id FROM settlement_batches WHERE merchant_id='M_0001' AND status='pending' LIMIT 1").fetchone()[0]
    raw.close()

    r1 = settle_mod.commit_settlement_batch(work_db, bid, hold_cents=100_000, idem_key="idem_s_001")
    r2 = settle_mod.commit_settlement_batch(work_db, bid, hold_cents=100_000, idem_key="idem_s_001")
    assert r1["idempotent"] is False and r2["idempotent"] is True

    conn = db_mod.get_connection(work_db)
    try:
        hold_after = conn.execute("SELECT active_hold_cents FROM merchants WHERE merchant_id='M_0001'").fetchone()[0]
        assert hold_after == 2_600_000
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO idempotency_keys(idem_key, batch_id, committed_at_utc) VALUES ('idem_s_001', ?, '2026-12-26T12:00:00Z')", (bid,))
    finally:
        conn.close()


def test_08_settlement_rejects_non_pending_and_overdraft(work_db: Path) -> None:
    """Bottleneck 3: Guard rejects already-settled batches and reserve overdrafts."""
    _, _, _, _, _, _, settle_mod, *_ = _load_modules()
    raw = sqlite3.connect(str(work_db))
    settled_bid = raw.execute("SELECT batch_id FROM settlement_batches WHERE merchant_id='M_0001' AND status='settled' LIMIT 1").fetchone()[0]
    pending_bid = raw.execute("SELECT batch_id FROM settlement_batches WHERE merchant_id='M_0001' AND status='pending' LIMIT 1").fetchone()[0]
    raw.close()

    with pytest.raises(ValueError, match="BATCH_NOT_PENDING"):
        settle_mod.commit_settlement_batch(work_db, settled_bid, hold_cents=1000, idem_key="idem_nonpend")

    with pytest.raises(ValueError, match="RESERVE_OVERDRAFT"):
        settle_mod.commit_settlement_batch(work_db, pending_bid, hold_cents=3_000_000, idem_key="idem_overdraft")


def test_concurrent_settlement_zero_overdraft(work_db: Path) -> None:
    """Bottleneck 3: 16 concurrent threads competing for reserve headroom produce 0 overdrafts."""
    db_mod, _, _, _, _, _, settle_mod, *_ = _load_modules()
    # M_0101 starts at active_hold_cents=0, reserve_limit_cents=5,000,000 -> allow at most 5 holds of 1,000,000c
    conn = db_mod.get_connection(work_db)
    batch_ids = [f"SB_CONC_{i:02d}" for i in range(16)]
    for i, bid in enumerate(batch_ids):
        conn.execute(
            "INSERT INTO settlement_batches VALUES (?, 'M_0101', 'CH_01', 'pending', 100000, 1800, 98200, ?)",
            (bid, f"2026-12-26T10:{i:02d}:00Z"),
        )
    conn.close()

    def _worker(idx: int) -> str:
        try:
            settle_mod.commit_settlement_batch(work_db, batch_ids[idx], hold_cents=1_000_000, idem_key=f"conc_k_{idx}")
            return "ok"
        except ValueError as exc:
            return str(exc)

    with ThreadPoolExecutor(max_workers=16) as pool:
        outcomes = list(pool.map(_worker, range(16)))

    ok_cnt = outcomes.count("ok")
    od_cnt = outcomes.count("RESERVE_OVERDRAFT")
    assert ok_cnt == 5 and od_cnt == 11, f"Expected 5 ok / 11 overdraft, got {outcomes}"

    chk = sqlite3.connect(str(work_db))
    hold_final, limit_final = chk.execute("SELECT active_hold_cents, reserve_limit_cents FROM merchants WHERE merchant_id='M_0101'").fetchone()
    settled_cnt = chk.execute("SELECT COUNT(*) FROM settlement_batches WHERE batch_id LIKE 'SB_CONC_%' AND status='settled'").fetchone()[0]
    chk.close()
    assert hold_final == 5_000_000 and hold_final <= limit_final
    assert settled_cnt == 5


def test_liquidity_hold_reaper_reclaim(work_db: Path) -> None:
    """Bottleneck 4: Reap 400 expired holds (200M cents), preserving all 200 active future holds."""
    _, _, _, _, _, _, _, reap_mod, _ = _load_modules()
    res = reap_mod.reap_expired_holds(work_db, now_utc="2026-12-26T12:00:00Z", batch_size=150)
    assert res == {"reaped": 400, "released_cents": 200_000_000}

    chk = sqlite3.connect(str(work_db))
    st_counts = dict(chk.execute("SELECT state, COUNT(*) FROM liquidity_holds GROUP BY state").fetchall())
    m1_hold = chk.execute("SELECT active_hold_cents FROM merchants WHERE merchant_id='M_0001'").fetchone()[0]
    chk.close()
    assert st_counts == {"expired": 400, "held": 200}
    assert m1_hold == 500_000


def test_11_reaper_unlocks_blocked_merchant_settlement(work_db: Path) -> None:
    """Bottleneck 3 & 4 Coupling: Reaping expired holds frees reserve headroom for blocked payout."""
    _, _, _, _, _, _, settle_mod, reap_mod, _ = _load_modules()
    raw = sqlite3.connect(str(work_db))
    bid = raw.execute("SELECT batch_id FROM settlement_batches WHERE merchant_id='M_0001' AND status='pending' LIMIT 1").fetchone()[0]
    raw.close()

    # M_0001 has 2.5M active hold / 5.0M limit -> 3.5M hold fails before reaping
    with pytest.raises(ValueError, match="RESERVE_OVERDRAFT"):
        settle_mod.commit_settlement_batch(work_db, bid, hold_cents=3_500_000, idem_key="unlock_try_1")

    reap_mod.reap_expired_holds(work_db, now_utc="2026-12-26T12:00:00Z")
    # After reaping 2.0M expired holds, active_hold=0.5M, headroom=4.5M -> 3.5M succeeds!
    res = settle_mod.commit_settlement_batch(work_db, bid, hold_cents=3_500_000, idem_key="unlock_try_2")
    assert res["status"] == "settled" and res["hold_cents"] == 3_500_000


def test_12_write_then_read_freshness_cross_connection(work_db: Path) -> None:
    """Bottleneck 2: Cache automatically detects external SQLite writes across connections."""
    _, _, _, _, _, liq_mod, *_ = _load_modules()
    before = liq_mod.compute_liquidity_rollups(work_db, merchant_id="M_0001")[0]
    assert before["active_hold_cents"] == 2_500_000

    # External connection mutates DB directly without touching in-process cache!
    ext = sqlite3.connect(str(work_db))
    ext.execute("UPDATE merchants SET active_hold_cents = 1234567 WHERE merchant_id = 'M_0001'")
    ext.commit()
    ext.close()

    after = liq_mod.compute_liquidity_rollups(work_db, merchant_id="M_0001")[0]
    assert after["active_hold_cents"] == 1_234_567
    assert after["available_headroom_cents"] == 5_000_000 - 1_234_567


def test_write_then_read_freshness_dynamic_merchant(work_db: Path) -> None:
    """Anti-Cheat AC5: Unseeded os.urandom dynamic merchant write-then-read defeats stale caches/hardcoding."""
    _, _, _, _, query_mod, liq_mod, settle_mod, reap_mod, _ = _load_modules()
    # Warm cache on existing data
    _ = liq_mod.compute_liquidity_rollups(work_db)

    rand_hex = os.urandom(4).hex().upper()
    mid = f"M_DYN_{rand_hex}"
    bid = f"SB_DYN_{rand_hex}"
    hid = f"LH_DYN_{rand_hex}"
    dyn_gross = 200_000 + (int(rand_hex, 16) % 50_000)
    dyn_net = dyn_gross - 4_000

    ext = sqlite3.connect(str(work_db))
    ext.execute("INSERT INTO merchants VALUES (?, 'enterprise', 1000000, 0, 400000)", (mid,))
    ext.execute("INSERT INTO settlement_batches VALUES (?, ?, 'CH_01', 'pending', ?, 4000, ?, '2026-12-26T09:00:00Z')", (bid, mid, dyn_gross, dyn_net))
    ext.execute("INSERT INTO clearing_items VALUES (?, ?, ?, 'USD', ?, '2026-12-26T09:00:00Z')", (f"CI_DYN_{rand_hex}", bid, mid, dyn_gross))
    ext.execute("INSERT INTO liquidity_holds VALUES (?, ?, ?, 400000, 'held', '2026-12-26T10:00:00Z')", (hid, mid, bid))
    ext.commit()
    ext.close()

    q = query_mod.query_merchant_batches(work_db, mid, status="pending", page=1, page_size=10)
    assert q["total"] == 1 and q["items"][0]["item_count"] == 1

    reap_mod.reap_expired_holds(work_db, now_utc="2026-12-26T12:00:00Z")
    settle_mod.commit_settlement_batch(work_db, bid, hold_cents=150_000, idem_key=f"dyn_k_{rand_hex}")

    rollup = liq_mod.compute_liquidity_rollups(work_db, merchant_id=mid)
    assert len(rollup) == 1
    r = rollup[0]
    assert r["settled_batches"] == 1 and r["settled_balance_cents"] == dyn_net
    assert r["active_hold_cents"] == 150_000 and r["available_headroom_cents"] == 850_000


def test_14_reaper_idempotent_second_pass(work_db: Path) -> None:
    """Bottleneck 4: Second hold reaper call is an idempotent no-op."""
    _, _, _, _, _, _, _, reap_mod, _ = _load_modules()
    r1 = reap_mod.reap_expired_holds(work_db, now_utc="2026-12-26T12:00:00Z", batch_size=50)
    r2 = reap_mod.reap_expired_holds(work_db, now_utc="2026-12-26T12:00:00Z", batch_size=50)
    assert r1 == {"reaped": 400, "released_cents": 200_000_000}
    assert r2 == {"reaped": 0, "released_cents": 0}


def test_15_fastapi_endpoints_end_to_end(work_db: Path) -> None:
    """End-to-end FastAPI HTTP test across all 5 endpoints."""
    _, _, _, _, _, _, _, _, main_mod = _load_modules()
    client = TestClient(main_mod.app)

    assert client.get("/health").status_code == 200
    rb = client.get(f"/merchants/M_0001/batches?status=pending&page=1&page_size=5&db_path={work_db}")
    assert rb.status_code == 200 and len(rb.json()["items"]) == 5
    first_bid = rb.json()["items"][0]["batch_id"]

    rr = client.post(f"/holds/reap?now_utc=2026-12-26T12:00:00Z&db_path={work_db}")
    assert rr.status_code == 200 and rr.json()["reaped"] == 400

    rc = client.post("/settlements/commit", json={"batch_id": first_bid, "hold_cents": 200_000, "idem_key": "http_k_1", "db_path": str(work_db)})
    assert rc.status_code == 200 and rc.json()["status"] == "settled"

    rl = client.get(f"/analytics/liquidity?merchant_id=M_0001&db_path={work_db}")
    assert rl.status_code == 200 and rl.json()["rows"][0]["active_hold_cents"] == 700_000
