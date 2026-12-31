#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export CLEARCAP_APP_DIR="${CLEARCAP_APP_DIR:-/app}"

python3 "${SCRIPT_DIR}/apply_solution.py"
