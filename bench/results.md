# Benchmark results: sorted IN-list cache keys (PR #47102) and cache-timeout tuning

Everything here comes from the JSON files in `results/` (one per run, plus `summary_tables.md`,
`micro_a_*.json`, `micro_b_*.json`, `micro_a_summary.txt`). Generated with `agg.py`. Method and
limits of the harness are in `README.md`. Run date 2026-12-09.

## 1. Setup

- Code: `base` = apache/superset master `d0b52a8a4`. `change` = the same master plus the `superset/`
  diff of PR #47102 (applied uncommitted). `doctor` scenario = either code with the two charts that
  have a 60 s `cache_timeout` raised to 900 s.
- Data: one SQLite table, 100,000 synthetic rows, no indexes (every query is a full scan, ~35 ms).
  Metadata DB SQLite, data cache `FileSystemCache`, 900 s default timeout, no pruning. No Redis.
- Dashboard: 4 charts (revenue by country, units by product, revenue by month, total revenue).
  Two have a 60 s timeout, two use 900 s.
- Requests: 250 viewer sessions over 4 simulated hours, 1-6 dashboard loads each, all 4 charts per
  load, about 2,450 chart requests per run (2,336-2,536 across seeds). Native filters: `country IN`
  (80% of states, one of 12 popular sets of 2-5 values) and `channel IN` (50%, one of 3 sets). 3% of
  loads are forced refreshes. Requests go through `QueryContextFactory().create().get_payload()`,
  i.e. the chart-data cache path without HTTP.
- How filter order varies: `p_shuffle` is the share of filter states whose values are sent in a
  random order instead of the set's usual order. It is a chosen knob, not a measured rate. The
  sessions, times and value sets are identical across `p_shuffle` values (checked by a workload hash
  in every result file); only the value order differs.
- Runs: seeds 1, 2, 3 for every cell. One fresh process and empty cache directory per run. Cache
  expiry uses a virtual clock; latency is real wall-clock time. Tables show mean (min-max over the 3
  seeds). "Engine" = `Database.get_df` calls, i.e. queries sent to the (SQLite) warehouse.
- Environment: WSL Ubuntu-22.04, 7 GB shared with other jobs; available memory stayed above 5 GB
  during the runs, so the 800 MB stop rule was never triggered.

## 2. Main results (plain scenario, seeds 1-3)

| p_shuffle | code | hit rate % | warehouse queries | engine time s | p50 ms | p95 ms |
|---|---|---|---|---|---|---|
| 0.0 (control) | base | 41.4 (39.8-43.2) | 1434 (1406-1456) | 36.4 (34.0-38.6) | 37.8 | 62.2 |
| 0.0 (control) | change | 41.9 (41.2-43.2) | 1422 (1370-1456) | 34.3 (32.5-35.4) | 37.3 | 55.1 |
| 0.5 | base | 32.6 (31.3-34.1) | 1649 (1604-1672) | 39.8 (37.5-41.3) | 38.8 | 56.7 |
| 0.5 | change | 41.9 (41.2-43.2) | 1422 (1370-1456) | 33.9 (31.8-35.1) | 37.0 | 54.7 |
| 1.0 | base | 30.3 (28.7-32.9) | 1706 (1650-1766) | 41.9 (38.7-44.4) | 39.5 | 58.6 |
| 1.0 | change | 41.9 (41.2-43.2) | 1422 (1370-1456) | 35.0 (34.5-35.5) | 37.0 | 58.4 |

Reading it:

- Change gives the same hit rate and query count at every `p_shuffle` (41.9%, 1,422), because the
  workload has the same value sets whatever order they arrive in. Base degrades as more states
  arrive reordered. So the saving is entirely determined by `p_shuffle`.
- At `p_shuffle` 0.5: warehouse queries fall from 1649 to 1422 (-13.8%, per-seed -12.9% to -14.6%);
  hit rate rises from 32.6% to 41.9% (+9.3 points).
- Engine time falls roughly with the query count (39.8 s to 33.9 s at 0.5). SQLite scans are cheap;
  a real warehouse query would cost more per avoided execution.
- Latency: p50 and p95 differences are within the run-to-run spread (p95 ranges of 54-66 ms overlap
  between base and change). Do not read any latency effect into these runs; the per-request cost is
  dominated by the ~37 ms query on a miss and ~5 ms on a hit, and the machine was shared.
- The control is not exactly identical. At `p_shuffle` 0 the hit rate matches for seeds 1 and 3
  (identical query counts 1440 and 1456), but seed 2 differs (base 1406 vs change 1370 queries).
  Cause, checked from the workload generator: in seed 2 two of the three random channel sets
  contain the same values in a different order, so they are the same set to the new key and two
  different sets to the old one. That is genuine key merging, not a harness bug, but it means the
  "must match" sanity check holds only for seeds without such a pair.

## 3. Sensitivity sweep over p_shuffle (this is a sweep, not a measured real-world rate)

I cannot measure how often real viewers send the same values in a different order. The table
shows what the same workload gives for several assumed values. Change is flat by construction.

| p_shuffle | hit rate % base | hit rate % change | queries base | queries change | queries saved |
|---|---|---|---|---|---|
| 0.0 | 41.4 (39.8-43.2) | 41.9 (41.2-43.2) | 1434 (1406-1456) | 1422 (1370-1456) | 0.9% (0-2.6%) |
| 0.1 | 39.3 (38.0-40.8) | 41.9 (41.2-43.2) | 1485 (1448-1504) | 1422 (1370-1456) | 4.2% (3.2-5.4%) |
| 0.3 | 35.4 (33.8-37.0) | 41.9 (41.2-43.2) | 1580 (1546-1598) | 1422 (1370-1456) | 10.0% (8.8-11.4%) |
| 0.5 | 32.6 (31.3-34.1) | 41.9 (41.2-43.2) | 1649 (1604-1672) | 1422 (1370-1456) | 13.8% (12.9-14.6%) |

(Mean and min-max over seeds 1-3; "saved" is computed per seed and then averaged. Per-seed rows are
in `results/summary_tables.md`.) The ceiling at `p_shuffle` 1.0 was 15.4%-17.6%. If real traffic
rarely reorders values, the saving is near zero.

## 4. Usability guards (every run, all 36 runs)

| guard | result | evidence |
|---|---|---|
| Identical results | PASS | Every cached response was compared (row data, in order) with an uncached `force=True` run of the same request. 0 mismatches. Hits compared across all runs: tens of thousands (see the guards column in `summary_tables.md`, e.g. 3,082 on change and 2,400 on base at p 0.5, summed over 3 seeds). |
| Data age within timeout | PASS | Age of served data never exceeded the chart's configured timeout (0 violations), nor the assumed 3600 s source-change interval. Largest age seen 900 s (default timeout 900 s; the 60 s charts never served data older than 60 s). Reported `cache_timeout` matched the configured value on every response. |
| No extra viewer steps | PASS (by construction, weak evidence) | Both codes receive the identical request stream (same request counts in every paired run), 0 request failures or errors, and `is_cached` agrees with the engine counter on every request. The change touches only cache-key computation, so no viewer action is added. This is not a user-experience test. |

Doctor scenario (hand-picked, see section 5) passed the same guards in all 6 runs.

## 5. Doctor scenario: timeout raised 60 s to 900 s (hand-picked, not derived)

The 900 s value is hand-picked, not derived from the doctor usage findings. Wiring the usage check
(`feat/doctor-usage`) into this harness would need request-log rows written by
`ChartDataRestApi.data` with the PR #47121 fields, and the harness bypasses HTTP and does not write
them, so I kept the manual value.

At `p_shuffle` 0.5, seeds 1-3:

| code | hit rate % | warehouse queries | engine time s | p50 ms | p95 ms |
|---|---|---|---|---|---|
| base + doctor | 51.2 (49.0-53.3) | 1195 (1184-1208) | 27.4 (27.2-27.6) | 15.6 (6.3-33.8) | 51.7 |
| change + doctor | 64.9 (64.2-66.1) | 859 (836-880) | 19.5 (18.3-20.7) | 5.0 (4.8-5.2) | 47.8 |

Against plain base (1649 queries) the timeout change alone saves 27.5% and with the key change
47.9%. The two effects add up because they remove different misses (expiry vs reordered keys).
The cost is staleness: those two charts can now show data up to 900 s old instead of 60 s. The
freshness guard passes only because the harness assumes the table changes at most hourly; if the
data changes more often, this is a real trade-off, not a free saving. The doctor p50 spread
(6.3-33.8 ms) is because the hit rate is near 50%, so the median flips between a hit and a miss
latency; use the query counts, not p50, for this scenario.

## 6. Microbenchmark (a): cost of the extra log fields (PR #47121, commit 89124720a)

Method: compared `89124720a` with its parent `c0f94e3a4` (the commit's base; master was not used so
that only that commit differs). Real HTTP-layer POSTs to `/api/v1/chart/data` through the Flask test
client with the default `DBEventLogger` writing to the metadata DB (SQLite). 5 rounds, old and new
interleaved, a fresh process each; per round 1,500 cache-hit requests and 150 forced requests (after
a warm-up). Added log keys confirmed in the new commit: `cache_age_s`, `db_engine`, `query_ms`,
`row_count`. Raw data: `results/micro_a_*_r*.json`.

| path | old mean ms | new mean ms | delta mean | old p95 | new p95 | delta p95 |
|---|---|---|---|---|---|---|
| cache hit (n=7,500 each) | 27.75 | 27.28 | -0.47 | 32.8 | 32.3 | -0.5 |
| forced miss (n=750 each) | 69.16 | 68.66 | -0.50 | 77.1 | 76.7 | -0.4 |

Per-round mean deltas (new minus old) ranged from -1.6 to +0.1 ms on hits and -4.2 to +2.5 ms on
misses. The overhead is not detectable at this resolution; the noise (about 1 ms on hits, a few ms
on misses, with WSL shared) is larger than any plausible cost of building four small fields. This
shows the cost is small, not that it is zero.

## 7. Microbenchmark (b): usage scan over 200,000 log rows

Method: 200,000 synthetic `ChartDataRestApi.data` rows (50% hits, 60 charts, 60 dashboards, spread
over about 4.6 days, JSON with the #47121 fields) inserted into a scratch copy of the metadata DB
(SQLite), generated in a separate process. Then `analyze_usage(days=7, limit=N)` from
`feat/doctor-usage` (HEAD 9505495a0) in a fresh process, 3 repetitions each. Memory: process peak
RSS (`ru_maxrss`) before and after the scan, plus a `tracemalloc` peak of a second scan.
Raw data: `results/micro_b_*.json`.

| limit (events parsed) | wall time | RSS before scan | RSS peak | Python allocations peak |
|---|---|---|---|---|
| 50,000 (the check's default) | 0.92 s (0.91-0.92) | 376 MB | 393 MB (+16 MB) | 14 MB |
| 200,000 (all rows) | 3.40 s (3.39-3.44) | 376 MB | 441 MB (+64 MB) | 57 MB |

Time scales linearly with events parsed (about 17 microseconds per row). Both runs produced 36
findings. The 376 MB baseline is the Superset app itself, not the scan.

## 8. What these numbers do not show

- Real-world value: the data and traffic are synthetic. The size of the key-sorting saving depends
  entirely on `p_shuffle`, which is unknown and unmeasured here; the sweep gives 0-17%, not a
  prediction.
- Absolute query and latency numbers do not transfer: a SQLite full scan of 100k rows stands in for
  a warehouse; the count of avoided queries is the portable figure.
- Single process, serial replay, no HTTP in the main benchmark: no concurrent identical misses, async
  queries, Redis or multi-node behavior, no time-range filters or Jinja datasets, no impersonation or
  row-level security. Filesystem cache on one node.
- The 3-seed ranges are small samples; the workload is a fixed pool of value sets, which makes
  reordering collisions more likely than with a large open set of values.
- The correctness guard compares against an uncached run at the end of the replay on static data; it
  does not exercise data changing underneath the cache. Freshness was checked against configured
  and assumed limits only.
- Latency differences between base and change are within noise. Microbenchmark (a) used SQLite for
  both data and log writes on a shared WSL VM; a production event logger with a different sink could
  cost differently. Microbenchmark (b) uses synthetic rows with uniform fields, an SQLite logs table,
  and no index on `action`; MySQL/Postgres timings would differ.
- Two temporary detached worktrees were added for (a): `superset-wt-bench-ev-old` (c0f94e3a4) and
  `superset-wt-bench-ev-new` (89124720a). Scratch dirs in WSL: `~/superset-bench-micro`,
  `~/superset-bench-micro-b`. No Superset code, Redis, trading-bot ports, or `~/superset-shots` were
  touched.

## 9. Changes to the bench scripts

`bench.py`: added p95 latency (README only had p90). New files: `runsweep.sh`, `agg.py`,
`micro_events.py`, `micro_a.sh`, `micro_scan.py`, `micro_b.sh`. No other fixes were needed; the
first `run` worked.

## 10. Doctor-suggested timeouts

Instead of the hand-picked 900 s, the timeouts come from the doctor usage check (`feat/doctor-usage`,
head `f711adc7e`: at least 5 expired misses, 75th percentile of the expired gaps, at most 4x the current
timeout per step, never above `max_suggested_timeout` 3600 s). Method and commands are in `README.md` ("Doctor-suggested timeouts"). Per seed, at
`p_shuffle` 0.5: round 1 replays plain base for the first quarter (0-3600 s) and runs the check; round 2
applies those values, replays the second quarter (3600-7200 s) and runs it again; the final values are
then evaluated on the second half (7200-14400 s) for base and change code. Plain and the hand-picked
900 s are run on the same second half. Every evaluation run starts with a cold cache, so hit rates are
lower than in section 2. The value used is the one `_suggested_timeout` returns, which is the value of
the `usage_expired_misses` action; the full `analyze_usage` path was not used because it reads the real
clock and the `logs` table. Training logs come from base code and the same values are applied to both codes.

Rerun at `f711adc7e`. What changed in the check since the previous run (`02b2fc3c5`): the effective timeout
now includes the database level, only misses logged after the chart's last change count (its change time
converted to the log clock), and the cap is 3600 s instead of 86,400 s. Result: every suggested timeout,
hit rate and query count is identical to the previous run. This is expected, not a sign the rerun was
stale. The bench charts have no database-level timeout, the bench does not pass a change time to the check
(so the "only after the last change" filter is not exercised), and the highest suggestion (2739 s) is below
the new 3600 s cap. The script needed no edit: `_suggested_timeout` takes the change time as an optional
third argument, and the bench leaves it unset. Previous run (`02b2fc3c5`) numbers are kept below where they
differ; only engine time moved, by at most 0.3 s (timing noise).

Suggested timeouts in seconds (charts: revenue by country and units by product, authored 60 s, always
the same value for both; revenue by month and total revenue, default 900 s, also the same for both):

| seed | round 1 (60 s charts / 900 s charts) | round 2 (60 s charts / other) | final |
|---|---|---|---|
| 1 | 240 (cap applied) / 1531 | 689 / none | 689 / 1531 |
| 2 | 240 (cap applied) / 1957 | 960 (cap applied) / 2678 | 960 / 2678 |
| 3 | 240 (cap applied) / 1599 | 576 / 2739 | 576 / 2739 |

The cap applied in round 1 for every seed, so a second round was needed. In seed 2 the cap applied
again in round 2 (960 = 4 x 240), so that value is not yet settled. The check also raised the two
900 s charts to 1.5-2.7 times their timeout; the hand-picked scenario left them alone.

Second half, `p_shuffle` 0.5, seeds 1-3, mean (min-max). About 1,170 requests per run (1,024-1,264).

| code | timeouts | hit rate % | warehouse queries | engine time s | max data age s |
|---|---|---|---|---|---|
| base | plain | 31.4 (27.5-34.0) | 799 (742-852) | 19.1 (16.8-21.0) | 885 |
| base | hand-picked 900 s | 48.9 (44.5-52.0) | 593 (568-628) | 14.2 (12.5-16.6) | 885 |
| base | doctor-suggested | 52.0 (46.9-55.9) | 557 (544-570) | 13.4 (12.2-14.5) | 2731 |
| change | plain | 39.9 (35.5-42.8) | 699 (660-742) | 17.1 (16.0-18.1) | 895 |
| change | hand-picked 900 s | 61.7 (57.4-64.5) | 444 (432-464) | 10.5 (10.1-11.0) | 895 |
| change | doctor-suggested | 66.1 (61.9-70.1) | 393 (378-410) | 9.6 (8.4-10.6) | 2734 |

Max data age is the largest over the three seeds (per-seed values 1508, 2656 and 2731 on base).
Previous run (`02b2fc3c5`): same hit rates, queries and max ages; engine time 19.4 / 14.1 / 13.3 s (base) and
17.0 / 10.4 / 9.4 s (change); max age 888 and 900 s for plain and hand-picked.

Reading it:

- Against plain base, doctor-suggested saves 30.3% of warehouse queries (799 to 557); the hand-picked
  900 s saves 25.8% (799 to 593). With the key change the figures are 43.8% against plain base (799 to
  393) and 36.7% against plain change (699 to 393).
- The tool's values beat the hand-picked one by 36 queries on base (6%) and 51 on change (11%), but they
  do it by serving older data: up to about 2,700 s against 900 s. Part of that difference is the two
  default-900 s charts, which the hand-picked scenario did not touch.
- Guards: all 18 evaluation runs passed. 0 failures, 0 mismatches (10,568 cached responses (all 18 runs) compared
  against uncached runs), age never above the chart's timeout, reported `cache_timeout` equal to the
  configured value, `is_cached` consistent with the engine counter. Age also stayed below the assumed
  3600 s data-change interval, but only because the highest suggestion (2739 s) stayed under the tool's
  3600 s cap, which now equals that assumed interval. The cap bounds the timeout, not the data age
  guarantee in general; the tool itself knows nothing about how often the data changes.
- Limits: 3 seeds; one synthetic workload with a fixed pool of value sets; training windows of 1 hour
  each, so the p75 values are estimated from 4-82 expired misses per chart (round 2 charts with only 4
  to 6 are at the threshold). A cold-start second half understates hit rates for every row alike.
