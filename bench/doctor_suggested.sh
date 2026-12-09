#!/usr/bin/env bash
# doctor-suggested scenario (inside WSL): derive cache timeouts from the doctor usage
# check on the training window, then evaluate them on the second half of the workload.
# Usage: doctor_suggested.sh   (env: WT_ROOT = dir holding the worktrees, default /mnt/c/Users/$USER)
set -euo pipefail
BENCH=$(cd "$(dirname "$0")" && pwd)
WT_ROOT=${WT_ROOT:-/mnt/c/Users/$USER}
B=$WT_ROOT/superset-wt-bench-base
C=$WT_ROOT/superset-wt-bench-change
D=$WT_ROOT/superset-wt-doctor-usage   # feat/doctor-usage, source of the usage check
P=0.5; Q1=3600; H=7200; END=14400
TMP=${TMPDIR:-/tmp}/doctor-suggested; mkdir -p "$TMP"
for seed in 1 2 3; do
  # round 1: plain base, first quarter, authored timeouts
  "$BENCH/run.sh" $B run --scenario plain --seed $seed --p $P --t0 0 --t1 $Q1 --record "$TMP/r1_s$seed.json"
  cur1=60,60,900,900
  s1=$("$BENCH/run.sh" $D suggest --seed $seed --timeouts $cur1 --record "$TMP/r1_s$seed.json" | tail -1)
  v1=$(python3 -c "import json,sys; print(','.join(str(c['suggested'] or c['current']) for c in json.loads(sys.argv[1])))" "$s1")
  # round 2: second quarter with round 1 values applied
  "$BENCH/run.sh" $B run --scenario doctor-suggested --timeouts $v1 --seed $seed --p $P --t0 $Q1 --t1 $H --record "$TMP/r2_s$seed.json"
  s2=$("$BENCH/run.sh" $D suggest --seed $seed --timeouts $v1 --record "$TMP/r2_s$seed.json" | tail -1)
  v2=$(python3 -c "import json,sys; print(','.join(str(c['suggested'] or c['current']) for c in json.loads(sys.argv[1])))" "$s2")
  echo "seed $seed round1 $s1" | tee -a "$TMP/suggestions.log"; echo "seed $seed round2 $s2" | tee -a "$TMP/suggestions.log"
  echo "seed $seed final $v2" | tee -a "$TMP/suggestions.log"
  # evaluation on the second half: plain, hand-picked 900 s, suggested (final values)
  for V in "base $B" "change $C"; do set -- $V
    "$BENCH/run.sh" $2 run --variant $1 --scenario plain --seed $seed --p $P --t0 $H --t1 $END
    "$BENCH/run.sh" $2 run --variant $1 --scenario doctor --seed $seed --p $P --t0 $H --t1 $END
    "$BENCH/run.sh" $2 run --variant $1 --scenario doctor-suggested --timeouts $v2 --seed $seed --p $P --t0 $H --t1 $END
  done
done
