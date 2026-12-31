# ClearCap-Engine (#17912) — Harbor Benchmark Environment

Offline Ultra-Long-Horizon Harbor task environment for **Payment Clearing · Performance & Capacity Engineering (Expert)**.

## Quick Offline Verification
```bash
# 1. Cross-platform full verification (45k seed determinism, empty baseline fail, reference 15/15 pass, M1-M4, anti-cheat, PII scan)
python scripts/verify_all.py

# 2. Cross-platform 24-mutant AST mutation test suite (target >= 85% kill rate)
python scripts/run_mutation_tests.py

# 3. Docker offline build & verification
docker build --no-cache -t clearcap-engine:v1 environment/
docker run --rm --network=none -v "$PWD/tests:/tests:ro" clearcap-engine:v1 /tests/test.sh
docker run --rm --network=none -v "$PWD/tests:/tests:ro" -v "$PWD/solution:/solution:ro" clearcap-engine:v1 bash -c "/solution/solve.sh && /tests/test.sh"
```
