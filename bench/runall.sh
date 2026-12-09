#!/usr/bin/env bash
# All benchmark runs: base/change x p_shuffle {0, 0.5, 1}, plus doctor at 0.5, seeds 1-3.
set -euo pipefail
BENCH=$(cd "$(dirname "$0")" && pwd)
B=${WT_ROOT:?set WT_ROOT to the folder holding the worktrees}/superset-wt-bench-base
C=${WT_ROOT:?set WT_ROOT to the folder holding the worktrees}/superset-wt-bench-change
for seed in 1 2 3; do
  for p in 0.0 0.5 1.0; do
    "$BENCH/run.sh" $B run --variant base --scenario plain --seed $seed --p $p
    "$BENCH/run.sh" $C run --variant change --scenario plain --seed $seed --p $p
  done
  "$BENCH/run.sh" $B run --variant base --scenario doctor --seed $seed --p 0.5
  "$BENCH/run.sh" $C run --variant change --scenario doctor --seed $seed --p 0.5
done
