#!/usr/bin/env bash
# Microbenchmark (a): interleave old/new commit, ROUNDS rounds, fresh process each, own copy of the bench state.
set -euo pipefail
BENCH=$(cd "$(dirname "$0")" && pwd)
export BENCH_WORK=$HOME/superset-bench-micro
rm -rf "$BENCH_WORK"; mkdir -p "$BENCH_WORK"
cp -r $HOME/superset-bench-work/home $HOME/superset-bench-work/meta.db $BENCH_WORK/ 
export SUPERSET_HOME=$BENCH_WORK/home SUPERSET_CONFIG_PATH=$BENCH/superset_config.py
for r in $(seq 1 ${ROUNDS:-5}); do
 for v in old new; do
  WT=${WT_ROOT:?set WT_ROOT to the folder holding the worktrees}/superset-wt-bench-ev-$v
  BENCH_WT=$WT BENCH_CACHE_DIR=$BENCH_WORK/cache_$v$r PYTHONPATH=$WT:$WT/superset-core/src \
    $HOME/superset-venv/bin/python $BENCH/micro_events.py $v ${NHIT:-1500} ${NFORCE:-150} 2>/dev/null | tail -1 > $BENCH/results/micro_a_${v}_r$r.json
 done
done
