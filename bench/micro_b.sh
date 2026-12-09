#!/usr/bin/env bash
# Microbenchmark (b): usage scan over 200k synthetic log rows (own scratch metadata DB).
set -euo pipefail
BENCH=$(cd "$(dirname "$0")" && pwd)
export BENCH_WORK=$HOME/superset-bench-micro-b
rm -rf "$BENCH_WORK"; mkdir -p "$BENCH_WORK"
cp -r $HOME/superset-bench-work/home $HOME/superset-bench-work/meta.db $BENCH_WORK/
export SUPERSET_HOME=$BENCH_WORK/home SUPERSET_CONFIG_PATH=$BENCH/superset_config.py
WT=${WT_ROOT:?set WT_ROOT to the folder holding the worktrees}/superset-wt-doctor-usage
export BENCH_WT=$WT BENCH_CACHE_DIR=$BENCH_WORK/cache PYTHONPATH=$WT:$WT/superset-core/src
PY=$HOME/superset-venv/bin/python
$PY $BENCH/micro_scan.py gen 2>/dev/null | tail -1
for r in 1 2 3; do
  $PY $BENCH/micro_scan.py scan 50000 2>/dev/null | tail -1 > $BENCH/results/micro_b_limit50000_r$r.json
  $PY $BENCH/micro_scan.py scan 200000 2>/dev/null | tail -1 > $BENCH/results/micro_b_limit200000_r$r.json
done
