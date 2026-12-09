#!/usr/bin/env bash
# Usage (inside WSL): bench/run.sh <worktree> <bench.py args...>
# Runs bench.py with Superset imported from <worktree>, all state under $BENCH_WORK.
set -euo pipefail
WT=$1; shift
BENCH=$(cd "$(dirname "$0")" && pwd)
export BENCH_WT=$WT
export BENCH_WORK=${BENCH_WORK:-$HOME/superset-bench-work}
export SUPERSET_HOME=$BENCH_WORK/home
export SUPERSET_CONFIG_PATH=$BENCH/superset_config.py
export BENCH_CACHE_DIR=$BENCH_WORK/cache/$(date +%s%N)
export PYTHONPATH=$WT:$WT/superset-core/src
mkdir -p "$SUPERSET_HOME" "$BENCH_CACHE_DIR"
PY=${PY:-$HOME/superset-venv/bin/python}
if [ "${1:-}" = superset ]; then shift; exec "$PY" -c "from superset.cli.main import superset; superset()" "$@"; fi
exec "$PY" "$BENCH/bench.py" "$@"
