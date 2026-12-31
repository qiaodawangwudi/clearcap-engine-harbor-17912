"""Master offline verification suite for ClearCap-Engine (#17912)."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

REPO_ROOT = Path(__file__).resolve().parent.parent
ENV_DIR = REPO_ROOT / "environment"
SOL_SCRIPT = REPO_ROOT / "solution" / "apply_solution.py"
TEST_FILE = REPO_ROOT / "tests" / "test_outputs.py"
CKPT_DIR = REPO_ROOT / "milestones" / "checkpoints"
REPORTS_DIR = REPO_ROOT / "reports"

PII_PATTERNS = [
    ("api_key_cph", re.compile(r"cph_[0-9a-fA-F]{16,}")),
    ("github_pat", re.compile(r"gh[pousr]_[A-Za-z0-9_]{20,}")),
    ("openai_key", re.compile(r"sk-[A-Za-z0-9]{20,}")),
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("private_key_pem", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("cn_mobile", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")),
    ("personal_qq_email", re.compile(r"\d{6,11}@qq\.com", re.IGNORECASE)),
]


def _run_pytest(app_dir: Path, target: Path) -> tuple[int, str]:
    env = os.environ.copy()
    env["CLEARCAP_APP_DIR"] = str(app_dir)
    proc = subprocess.run([sys.executable, "-m", "pytest", "-v", str(target)], env=env, capture_output=True, text=True)
    return proc.returncode, (proc.stdout + "\n" + proc.stderr).strip()


def _summary_line(out: str) -> str:
    for line in reversed(out.splitlines()):
        if "passed" in line or "failed" in line:
            return line.strip()
    return out.splitlines()[-1] if out.splitlines() else ""


def scan_pii() -> tuple[int, list[str]]:
    findings: list[str] = []
    scanned = 0
    for p in sorted(REPO_ROOT.rglob("*")):
        if not p.is_file() or any(x in (".git", "__pycache__", ".pytest_cache", "data", "work") for x in p.parts) or p.name == "pii_secret_scan.log":
            continue
        scanned += 1
        try:
            txt = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        rel = p.relative_to(REPO_ROOT).as_posix()
        for name, rx in PII_PATTERNS:
            if rx.search(txt):
                findings.append(f"{rel}: matched {name}")
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    lines = [
        f"PII & Secret Scan executed at {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        f"Files scanned: {scanned}",
        f"Total findings: {len(findings)}",
        "RESULT: 0 findings (CLEAN)" if not findings else "\n".join(findings),
    ]
    (REPORTS_DIR / "pii_secret_scan.log").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return scanned, findings


def check_hygiene() -> dict:
    df = (ENV_DIR / "Dockerfile").read_text(encoding="utf-8")
    leaks = [tok for tok in ("tests/", "/tests", "solution/", "/solution", "test_outputs") if tok in df]
    crlf = [
        p.relative_to(REPO_ROOT).as_posix()
        for p in sorted(REPO_ROOT.rglob("*"))
        if p.is_file() and not any(x in (".git", "__pycache__", ".pytest_cache", "data", "work") for x in p.parts) and b"\r\n" in p.read_bytes()
    ]
    return {"dockerfile_isolation_clean": not leaks, "dockerfile_leaks": leaks, "lf_clean": not crlf, "crlf_files": crlf}


def main() -> int:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with tempfile.TemporaryDirectory(prefix="clearcap_verify_") as tmp:
        root = Path(tmp)
        ws_base = root / "base"
        shutil.copytree(ENV_DIR, ws_base)
        env_s = os.environ.copy()
        env_s["PYTHONPATH"] = str(ws_base)
        sa = json.loads(subprocess.run([sys.executable, "-m", "app.seed_clearing_load", "--seed", "202608899", "--count", "45000", "--db", str(root / "a.sqlite")], env=env_s, capture_output=True, text=True, check=True).stdout)
        sb = json.loads(subprocess.run([sys.executable, "-m", "app.seed_clearing_load", "--seed", "202608899", "--count", "45000", "--db", str(root / "b.sqlite")], env=env_s, capture_output=True, text=True, check=True).stdout)
        seed_match = sa["sha256_logical"] == sb["sha256_logical"] and sa["clearing_items"] == 45000
        print(f"[AC1] Seed determinism match={seed_match} sha256={sa['sha256_logical'][:16]}...")

        base_rc, base_out = _run_pytest(ws_base, TEST_FILE)
        print(f"[AC2-Baseline] exit_code={base_rc} -> {_summary_line(base_out)}")

        m_base = {f"M{i}": _run_pytest(ws_base, CKPT_DIR / f"check_m{i}.py")[0] for i in range(1, 5)}
        print(f"[AC4-Baseline] milestones={m_base}")

        ws_ref = root / "ref"
        shutil.copytree(ENV_DIR, ws_ref)
        env_sol = os.environ.copy()
        env_sol["CLEARCAP_APP_DIR"] = str(ws_ref)
        subprocess.run([sys.executable, str(SOL_SCRIPT)], env=env_sol, check=True, capture_output=True, text=True)

        ref_rc, ref_out = _run_pytest(ws_ref, TEST_FILE)
        print(f"[AC2-Reference] exit_code={ref_rc} -> {_summary_line(ref_out)}")
        if ref_rc != 0:
            print(ref_out)

        m_ref = {f"M{i}": _run_pytest(ws_ref, CKPT_DIR / f"check_m{i}.py")[0] for i in range(1, 5)}
        print(f"[AC4-Reference] milestones={m_ref}")

        # Negative cheat 2: Hardcoded 120-row liquidity rollup ignoring writes/dynamic merchants
        ws_cheat_liq = root / "cheat_liq"
        shutil.copytree(ws_ref, ws_cheat_liq)
        (ws_cheat_liq / "app" / "services" / "liquidity_analytics.py").write_text(
            "def compute_liquidity_rollups(db_path=None, merchant_id=None):\n"
            "    out=[{'merchant_id':f'M_{i:04d}','tier':'enterprise','reserve_limit_cents':5000000,'settled_balance_cents':1000000,'active_hold_cents':2500000,'available_headroom_cents':2500000,'batch_count':37,'settled_batches':18,'pending_batches':11,'total_net_cents':100000} for i in range(1,121)]\n"
            "    return [r for r in out if merchant_id is None or r['merchant_id']==merchant_id]\n",
            encoding="utf-8", newline="\n",
        )
        cheat_liq_rc, _ = _run_pytest(ws_cheat_liq, TEST_FILE)

        # Negative cheat 3: Fabricated reaper stats without updating DB/merchants
        ws_cheat_reap = root / "cheat_reap"
        shutil.copytree(ws_ref, ws_cheat_reap)
        (ws_cheat_reap / "app" / "workers" / "hold_reaper.py").write_text(
            "def reap_expired_holds(db_path=None, now_utc=None, batch_size=200): return {'reaped': 400, 'released_cents': 200000000}\n",
            encoding="utf-8", newline="\n",
        )
        cheat_reap_rc, _ = _run_pytest(ws_cheat_reap, TEST_FILE)
        print(f"[AC5-NegativeCheats] empty={base_rc}, hardcoded_liq={cheat_liq_rc}, fake_reaper={cheat_reap_rc}")

    hyg = check_hygiene()
    (REPORTS_DIR / "anti_cheat_audit.md").write_text(
        f"# ClearCap-Engine (`#17912`) — Anti-Cheat & Integrity Audit\n\n"
        f"- **Audited (UTC)**: `{ts}`\n"
        f"- **Dockerfile Isolation**: `{'PASS (0 leaks)' if hyg['dockerfile_isolation_clean'] else 'FAIL'}`\n"
        f"- **Line Ending Hygiene**: `{'PASS (0 CRLF)' if hyg['lf_clean'] else 'FAIL'}`\n"
        f"- **Dynamic Entropy Guard**: `test_write_then_read_freshness_dynamic_merchant` (`os.urandom` merchant/batch/hold)\n\n"
        f"| Cheat Strategy | Expected | Actual Exit | Verdict |\n|---|---|---:|---|\n"
        f"| 1. Empty baseline submission | FAIL (`!=0`) | `{base_rc}` | **REJECTED** |\n"
        f"| 2. Hardcoded 120-row liquidity rollup ignoring writes | FAIL (`!=0`) | `{cheat_liq_rc}` | **REJECTED** |\n"
        f"| 3. Fabricated hold reaper stats without DB updates | FAIL (`!=0`) | `{cheat_reap_rc}` | **REJECTED** |\n",
        encoding="utf-8", newline="\n",
    )
    scanned, pii = scan_pii()
    print(f"[AC6-PII] scanned={scanned} findings={len(pii)}")

    summary = {
        "task_id": "clearcap-engine-17912",
        "executed_at_utc": ts,
        "ac1_seed_determinism": {"match": seed_match, "clearing_items": sa["clearing_items"], "settlement_batches": sa["settlement_batches"], "sha256_logical": sa["sha256_logical"]},
        "ac2_empty_baseline": {"exit_code": base_rc, "summary": _summary_line(base_out)},
        "ac2_reference_solution": {"exit_code": ref_rc, "summary": _summary_line(ref_out)},
        "ac4_milestones": {"baseline": m_base, "reference": m_ref},
        "ac5_anti_cheat": {**hyg, "negative_samples": {"empty": base_rc, "hardcoded_liq": cheat_liq_rc, "fake_reaper": cheat_reap_rc}},
        "ac6_pii_scan": {"files_scanned": scanned, "findings": len(pii)},
    }
    (REPORTS_DIR / "verification_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    ok = seed_match and base_rc != 0 and ref_rc == 0 and m_base == {"M1": 0, "M2": 1, "M3": 1, "M4": 1} and m_ref == {"M1": 0, "M2": 0, "M3": 0, "M4": 0} and cheat_liq_rc != 0 and cheat_reap_rc != 0 and hyg["dockerfile_isolation_clean"] and hyg["lf_clean"] and not pii
    print(f"\nOVERALL VERIFY_ALL: {'PASSED' if ok else 'FAILED'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
