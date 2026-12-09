#!/usr/bin/env bash
# One-time setup inside WSL: data file, metadata DB, admin user, dataset and charts.
set -euo pipefail
BENCH=$(cd "$(dirname "$0")" && pwd)
WT=${1:-${WT_ROOT:?set WT_ROOT to the folder holding the worktrees}/superset-wt-bench-base}
"$BENCH/run.sh" "$WT" gen-data
"$BENCH/run.sh" "$WT" superset db upgrade heads 2>&1 | tail -2
"$BENCH/run.sh" "$WT" superset fab create-admin --username admin --firstname bench \
  --lastname admin --email admin@example.invalid --password bench-admin 2>&1 | tail -1
"$BENCH/run.sh" "$WT" superset init 2>&1 | tail -1
"$BENCH/run.sh" "$WT" setup
