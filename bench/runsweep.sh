#!/usr/bin/env bash
# Sensitivity sweep: p_shuffle 0.1 and 0.3 (0 and 0.5 come from runall.sh), plain scenario, seeds 1-3.
set -euo pipefail
BENCH=$(cd "$(dirname "$0")" && pwd)
B=${WT_ROOT:?set WT_ROOT to the folder holding the worktrees}/superset-wt-bench-base
C=${WT_ROOT:?set WT_ROOT to the folder holding the worktrees}/superset-wt-bench-change
for seed in 1 2 3; do
  for p in 0.1 0.3; do
    "$BENCH/run.sh" $B run --variant base --scenario plain --seed $seed --p $p
    "$BENCH/run.sh" $C run --variant change --scenario plain --seed $seed --p $p
  done
done
