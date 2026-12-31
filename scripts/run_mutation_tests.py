"""Cross-platform 24-Mutant AST Mutation Testing Runner for ClearCap-Engine (#17912)."""
from __future__ import annotations

import ast
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

REPO_ROOT = Path(__file__).resolve().parent.parent
ENV_DIR = REPO_ROOT / "environment"
SOL_SCRIPT = REPO_ROOT / "solution" / "apply_solution.py"
TEST_FILE = REPO_ROOT / "tests" / "test_outputs.py"
REPORTS_DIR = REPO_ROOT / "reports"


def _mutate_once(src: str, old: str, new: str) -> str:
    if old not in src:
        raise ValueError(f"Mutation target not found: {old!r}")
    out = src.replace(old, new, 1)
    ast.parse(out)
    return out


MUTATION_SPECS: list[dict] = [
    # db.py (3)
    {"id": "M_DB_01", "file": "db.py", "category": "wal_journal_mode", "description": "Disable WAL mode (WAL -> DELETE)", "old": 'conn.execute("PRAGMA journal_mode=WAL;")', "new": 'conn.execute("PRAGMA journal_mode=DELETE;")'},
    {"id": "M_DB_02", "file": "db.py", "category": "busy_timeout", "description": "Zero out busy_timeout (5000 -> 0)", "old": 'conn.execute("PRAGMA busy_timeout=5000;")', "new": 'conn.execute("PRAGMA busy_timeout=0;")'},
    {"id": "M_DB_03", "file": "db.py", "category": "foreign_keys", "description": "Disable foreign_keys (ON -> OFF)", "old": 'conn.execute("PRAGMA foreign_keys=ON;")', "new": 'conn.execute("PRAGMA foreign_keys=OFF;")'},
    # schema.py (3)
    {"id": "M_SCH_01", "file": "schema.py", "category": "batches_composite_index", "description": "Drop composite index on settlement_batches", "old": '"CREATE INDEX IF NOT EXISTS idx_batches_merchant_status_slot ON settlement_batches(merchant_id, status, slot_utc, batch_id);"', "new": '"SELECT 1;"'},
    {"id": "M_SCH_02", "file": "schema.py", "category": "items_batch_index", "description": "Drop index on clearing_items(batch_id, item_id)", "old": '"CREATE INDEX IF NOT EXISTS idx_items_batch_item ON clearing_items(batch_id, item_id);"', "new": '"SELECT 1;"'},
    {"id": "M_SCH_03", "file": "schema.py", "category": "holds_composite_index", "description": "Drop composite index on liquidity_holds(state, expires_at_utc)", "old": '"CREATE INDEX IF NOT EXISTS idx_holds_state_exp ON liquidity_holds(state, expires_at_utc);"', "new": '"SELECT 1;"'},
    # cache/clearing_cache.py (3)
    {"id": "M_CAC_01", "file": "cache/clearing_cache.py", "category": "lru_capacity_eviction", "description": "Disable max_entries LRU eviction loop", "old": "while len(self._store) > self.max_entries:", "new": "while False:"},
    {"id": "M_CAC_02", "file": "cache/clearing_cache.py", "category": "cache_invalidation", "description": "Make invalidate_all a no-op", "old": "self._store.clear()", "new": "pass"},
    {"id": "M_CAC_03", "file": "cache/clearing_cache.py", "category": "cache_ttl_expiry", "description": "Ignore TTL expiration check on get()", "old": "if time.monotonic() > exp:", "new": "if False:"},
    # services/batch_query.py (3)
    {"id": "M_QRY_01", "file": "services/batch_query.py", "category": "batch_sort_order", "description": "Reverse batch ORDER BY to DESC", "old": "ORDER BY sb.slot_utc ASC, sb.batch_id ASC", "new": "ORDER BY sb.slot_utc DESC, sb.batch_id DESC"},
    {"id": "M_QRY_02", "file": "services/batch_query.py", "category": "pagination_offset", "description": "Ignore page offset (always offset=0)", "old": "offset = (page - 1) * page_size", "new": "offset = 0"},
    {"id": "M_QRY_03", "file": "services/batch_query.py", "category": "query_index_ensure", "description": "Skip ensure_performance_indexes in query_merchant_batches", "old": "ensure_performance_indexes(conn)", "new": "pass"},
    # services/liquidity_analytics.py (4)
    {"id": "M_LIQ_01", "file": "services/liquidity_analytics.py", "category": "settled_batches_predicate", "description": "Corrupt settled_batches SQL predicate", "old": "WHEN sb.status = 'settled' THEN 1", "new": "WHEN sb.status = 'none' THEN 1"},
    {"id": "M_LIQ_02", "file": "services/liquidity_analytics.py", "category": "pending_batches_predicate", "description": "Corrupt pending_batches SQL predicate", "old": "WHEN sb.status = 'pending' THEN 1", "new": "WHEN sb.status = 'none' THEN 1"},
    {"id": "M_LIQ_03", "file": "services/liquidity_analytics.py", "category": "headroom_formula", "description": "Corrupt available_headroom_cents formula", "old": 'int(r["reserve_limit_cents"]) - int(r["active_hold_cents"])', "new": 'int(r["reserve_limit_cents"]) + int(r["active_hold_cents"])'},
    {"id": "M_LIQ_04", "file": "services/liquidity_analytics.py", "category": "cross_conn_freshness_sig", "description": "Disable cross-connection SQL freshness signature", "old": "sig = _freshness_signature(conn)", "new": "sig = (0, 0, 0, 0, 0, 0)"},
    # services/settlement_service.py (5)
    {"id": "M_SET_01", "file": "services/settlement_service.py", "category": "settlement_idempotency", "description": "Skip idempotency_keys deduplication check", "old": "if existing is not None:", "new": "if False:"},
    {"id": "M_SET_02", "file": "services/settlement_service.py", "category": "pending_status_guard", "description": "Allow committing already-settled batches", "old": 'if batch["status"] != "pending":', "new": "if False:"},
    {"id": "M_SET_03", "file": "services/settlement_service.py", "category": "reserve_limit_enforcement", "description": "Relax reserve_limit_cents guard allowing overdraft", "old": "AND (active_hold_cents + ?) <= reserve_limit_cents", "new": "AND (active_hold_cents + ?) <= (reserve_limit_cents + 99999999)"},
    {"id": "M_SET_04", "file": "services/settlement_service.py", "category": "settled_balance_credit", "description": "Skip crediting merchant settled_balance_cents", "old": "settled_balance_cents = settled_balance_cents + ?", "new": "settled_balance_cents = settled_balance_cents + 0 * ?"},
    {"id": "M_SET_05", "file": "services/settlement_service.py", "category": "batch_status_transition", "description": "Keep settlement_batches status pending after commit", "old": "SET status = 'settled' WHERE batch_id = ?", "new": "SET status = 'pending' WHERE batch_id = ?"},
    # workers/hold_reaper.py (3)
    {"id": "M_REAP_01", "file": "workers/hold_reaper.py", "category": "active_hold_protection", "description": "Reap active future holds alongside expired holds", "old": 'if _parse_utc(r["expires_at_utc"]) <= now_dt', "new": "if True"},
    {"id": "M_REAP_02", "file": "workers/hold_reaper.py", "category": "expired_hold_reclaim", "description": "Disable expired hold selection predicate", "old": 'if _parse_utc(r["expires_at_utc"]) <= now_dt', "new": "if False"},
    {"id": "M_REAP_03", "file": "workers/hold_reaper.py", "category": "active_hold_release", "description": "Skip decrementing merchant active_hold_cents on hold expiry", "old": "SET active_hold_cents = MAX(0, active_hold_cents - ?)", "new": "SET active_hold_cents = active_hold_cents + 0 * ?"},
]


def run_all_mutations() -> dict:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    started_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    t_global = time.perf_counter()

    with tempfile.TemporaryDirectory(prefix="clearcap_mut_") as tmp_root:
        base_ws = Path(tmp_root) / "clean_ref"
        shutil.copytree(ENV_DIR, base_ws)
        env_sol = os.environ.copy()
        env_sol["CLEARCAP_APP_DIR"] = str(base_ws)
        subprocess.run([sys.executable, str(SOL_SCRIPT)], env=env_sol, check=True, capture_output=True, text=True)

        env_clean = os.environ.copy()
        env_clean["CLEARCAP_APP_DIR"] = str(base_ws)
        clean_proc = subprocess.run([sys.executable, "-m", "pytest", "-q", str(TEST_FILE)], env=env_clean, capture_output=True, text=True)
        if clean_proc.returncode != 0:
            raise RuntimeError(f"Clean ref failed:\n{clean_proc.stdout}\n{clean_proc.stderr}")

        results = []
        killed = 0
        survived = 0
        for spec in MUTATION_SPECS:
            mut_ws = Path(tmp_root) / f"ws_{spec['id']}"
            shutil.copytree(base_ws, mut_ws)
            py_path = mut_ws / "app" / spec["file"]
            py_path.write_text(_mutate_once(py_path.read_text(encoding="utf-8"), spec["old"], spec["new"]), encoding="utf-8", newline="\n")
            for pc in (mut_ws / "app").rglob("__pycache__"):
                shutil.rmtree(pc, ignore_errors=True)

            t0 = time.perf_counter()
            env_m = os.environ.copy()
            env_m["CLEARCAP_APP_DIR"] = str(mut_ws)
            proc = subprocess.run([sys.executable, "-m", "pytest", "-x", "-q", str(TEST_FILE)], env=env_m, capture_output=True, text=True, timeout=90)
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            is_killed = proc.returncode != 0
            killed += int(is_killed)
            survived += int(not is_killed)
            ft = None
            for line in (proc.stdout + "\n" + proc.stderr).splitlines():
                if line.startswith("FAILED "):
                    raw = line.split("FAILED ", 1)[1].split(" - ", 1)[0].strip().replace("\\", "/")
                    ft = "tests/test_outputs.py::" + raw.split("tests/test_outputs.py::", 1)[1] if "tests/test_outputs.py::" in raw else raw
                    break
            rec = {"id": spec["id"], "file": f"app/{spec['file']}", "category": spec["category"], "description": spec["description"], "status": "killed" if is_killed else "survived", "exit_code": proc.returncode, "killed_by_test": ft, "elapsed_ms": elapsed_ms}
            results.append(rec)
            print(f"[{rec['status'].upper():8s}] {rec['id']:9s} ({rec['file']:32s}) -> {ft or 'SURVIVED'} ({elapsed_ms}ms)")
            shutil.rmtree(mut_ws, ignore_errors=True)

    total = len(results)
    kill_rate = round(killed / max(total, 1), 4)
    report = {
        "task_id": "clearcap-engine-17912",
        "executed_at_utc": started_at,
        "engine": "ast_verified_python_mutation_runner (cross-platform; setup.cfg mutmut profile included for Linux Harbor)",
        "total_mutants": total,
        "killed": killed,
        "survived": survived,
        "kill_rate": kill_rate,
        "threshold_required": 0.85,
        "passed": kill_rate >= 0.85,
        "total_elapsed_sec": round(time.perf_counter() - t_global, 2),
        "mutants": results,
    }
    (REPORTS_DIR / "mutation_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    md = [
        "# ClearCap-Engine (#17912) — Mutation Testing Report",
        "",
        f"- **Executed (UTC)**: `{started_at}`",
        f"- **Total AST-Validated Mutants**: `{total}` | **Killed**: `{killed}` | **Survived**: `{survived}` | **Kill Rate**: **`{kill_rate * 100:.2f}%`** (Target >= `85.0%` -> **{'PASSED' if report['passed'] else 'FAILED'}**)",
        f"- **Total Wall Time**: `{report['total_elapsed_sec']}s`",
        "",
        "| Mutant ID | Module | Category | Mutation Description | Status | Killed By | Time |",
        "|---|---|---|---|---|---|---:|",
    ]
    for m in results:
        md.append(f"| `{m['id']}` | `{m['file']}` | `{m['category']}` | {m['description']} | **{m['status'].upper()}** | `{m['killed_by_test'] or '-'}` | {m['elapsed_ms']}ms |")
    md_text = "\n".join(md) + "\n"
    (REPORTS_DIR / "mutation_report.md").write_text(md_text, encoding="utf-8", newline="\n")
    (REPO_ROOT / "MUTATION_REPORT.md").write_text(md_text, encoding="utf-8", newline="\n")
    print(f"\nMutation summary: {killed}/{total} killed ({kill_rate * 100:.2f}%). Saved to reports/mutation_report.json & MUTATION_REPORT.md")
    return report


if __name__ == "__main__":
    rep = run_all_mutations()
    raise SystemExit(0 if rep["passed"] else 1)
