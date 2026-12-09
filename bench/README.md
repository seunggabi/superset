# Superset data-cache benchmark

Measures how many warehouse (engine) executions the Superset chart-data cache
saves on a dashboard-like workload, for three code/config variants, and checks
that the saving does not cost correctness or freshness.

## Variants

| name | code | config |
|---|---|---|
| `base` | apache/superset master `d0b52a8a4` (worktree `superset-wt-bench-base`) | charts as authored |
| `change` | the same master commit plus the `superset/` diff of PR #47102 (sorted IN-list cache keys), applied uncommitted in worktree `superset-wt-bench-change` | charts as authored |
| `base` + `doctor` | master | the two charts with a 60 s `cache_timeout` raised to 900 s |

`change` is master + the PR's production diff, not the PR branch itself: the
branch (`superset-wt-cache-key`) is based on `560d61c7c`, 82 commits behind
master, so running it as-is would mix in unrelated changes. The diff applied
cleanly. Both worktrees were created for this benchmark only.

## Setup (synthetic, single node)

- Data: one SQLite table `sales`, 100,000 rows (month, country, product,
  channel, revenue, units), generated with `random.Random(0)`, no indexes, so
  every query is a full scan (tens of ms).
- Metadata DB: SQLite, built with `superset db upgrade heads` + `init`.
- Data cache: `FileSystemCache`, `CACHE_DEFAULT_TIMEOUT` 900 s,
  `CACHE_THRESHOLD` 0 (no pruning). Other caches are `NullCache`.
  `ENABLE_TEMPLATE_PROCESSING` off (the PR also applies with it on when the
  dataset has no Jinja; not measured here).
- Dashboard: 4 charts on `sales` (revenue by country, units by product,
  revenue by month, total revenue). Two of them have an explicit
  `cache_timeout` of 60 s; two inherit 900 s.
- Requests go through `QueryContextFactory().create(...).get_payload()` as the
  admin user (`override_user`), i.e. the same cache path as `/api/v1/chart/data`
  without HTTP, auth and JSON serialisation.
- Engine executions and engine time are counted at `Database.get_df`
  (SQL execution + fetch + DataFrame build).
- Time: cache expiry runs on a virtual clock (`cachelib.file.time` is
  patched), so 4 simulated hours replay in about a minute. Latency is real
  wall-clock time per request.

## Workload (`WORKLOAD` in `bench.py`)

250 viewer sessions arrive uniformly over 4 simulated hours. Each session has
1 + geometric(mean 1.5, max 6) dashboard loads, exponential gaps (mean 180 s).
A load requests all 4 charts. Native filters: `country IN` (80% of states; one
of 12 popular sets of 2-5 countries, Zipf popularity) and `channel IN` (50%;
one of 3 sets). A reload changes the filter state with p=0.3. 3% of loads are
forced refreshes (all 4 charts).

`p_shuffle` is the share of filter states whose values arrive in a random
order instead of the set's usual order (users click values in different orders,
shared URLs). It is a chosen knob, not a measured fact; the PR's saving depends
on it entirely. `p_shuffle=0` is the control where `base` and `change` must
match. The workload is a pure function of `(seed, p_shuffle)`; the value order
comes from its own RNG stream, so the sessions, times and value sets are the
same for every `p_shuffle`. Each result file records a workload hash.

## Guards (each must be 0 for a run to pass)

- **failures**: a request raised or returned an error.
- **correctness**: every cached response is compared (row data, in order) to an
  uncached (`force=True`) run of the exact same request in its original value
  order, done after the replay with counters off.
- **freshness, TTL**: age of served data (virtual time since the engine run
  that stored that cache key) never exceeds the chart's configured timeout.
- **freshness, source**: age never exceeds the assumed data-change interval
  (3600 s: the table is assumed to be reloaded at most hourly). This is the
  guard that keeps the doctor scenario honest: it raises timeouts only to
  900 s, below that interval.
- **TTL as configured**: the `cache_timeout` Superset reports for every
  response equals the expected chart/default timeout.
- **hit flag**: `is_cached` agrees with the engine counter (hit means zero
  executions, miss means at least one).

Hit rate counts forced refreshes in the denominator (they are never hits).

## Reproduce

Inside WSL Ubuntu-22.04 with the Superset venv at `~/superset-venv`:

```bash
cd bench
./setup.sh                                  # data, metadata DB, admin, dataset, charts
B=$WT_ROOT/superset-wt-bench-base
C=$WT_ROOT/superset-wt-bench-change
./run.sh $B keycheck; ./run.sh $C keycheck  # False / True
./runall.sh                                 # all runs, one fresh process + cache dir each
./run.sh $B summarize                       # markdown table
```

`run.sh` sets `PYTHONPATH=<worktree>:<worktree>/superset-core/src`,
`SUPERSET_CONFIG_PATH` to `superset_config.py` here, and puts the metadata DB,
data file and cache dirs under `$BENCH_WORK` (default `~/superset-bench-work`,
on the WSL ext4 disk, not `/mnt/c`). `bench.py` asserts that `superset` is
imported from the given worktree and that no Redis URL is configured.

## Doctor-suggested timeouts (scenario `doctor-suggested`)

Instead of the hand-picked 900 s, the timeouts come from the doctor usage
check (`superset/doctor/usage.py` on branch `feat/doctor-usage`). `doctor_suggested.sh`
does, per seed (p_shuffle 0.5):

1. Round 1: replay the plain base workload for the first quarter (0-3600 s)
   with `--record`, which writes every request's chart, time, filters,
   cache outcome, engine time and cache age to a JSON file instead of results.
2. `bench.py suggest` (run with the doctor-usage worktree as `BENCH_WT`) turns
   that log into rows shaped as `events.parse_event` reads them (`queries`,
   `query_ms`, `cache_age_s`, `force`), then calls usage's own `_event`,
   `_aggregate` and `_suggested_timeout`. That last function computes the value
   that becomes the `usage_expired_misses` action. It does not go through
   `analyze_usage`, because that reads the real clock and the `logs` table.
3. Round 2: apply the suggestions, replay the second quarter (3600-7200 s) and
   suggest again. The tool caps each step at 4x the current timeout, so a second
   round lets a capped chart settle.
4. Evaluate on the second half (7200-14400 s), cold cache, for `plain`,
   `doctor` (900 s) and `doctor-suggested`, base and change code.

```bash
WT_ROOT=/mnt/c/Users/$USER ./doctor_suggested.sh   # inside WSL; ~25 runs
python3 agg.py | grep '@t7200'                      # evaluation rows
```

New `run` options: `--t0/--t1` (replay only loads in that simulated window),
`--timeouts a,b,c,d` (per-chart timeouts for `doctor-suggested`), `--record`.
Windowed results carry the window in the scenario name, for example
`plain@t7200-14400`. Training logs come from base code only; the same values
are then applied to base and change.

## Limits

- Synthetic data and workload; the absolute numbers say nothing about a real
  deployment. The relative effect of the PR is proportional to how often the
  same value set arrives in another order, which is unknown in practice.
- Single process, serial replay: no concurrent identical misses (thundering
  herd), no async queries, no HTTP layer.
- SQLite full scans stand in for a warehouse; real warehouse queries are
  slower, so engine time saved per avoided execution would be larger, but the
  count of executions is the portable number.
- Filesystem cache on one node; Redis and multi-node behaviour not measured.
- No time-range filter (relative ranges such as "Last day" change keys over
  time) and no Jinja datasets.
- The WSL VM was shared with other jobs during the runs (high load), so
  latency figures are noisy; engine executions and hit rates are
  deterministic for a given seed.

## Status (2026-12-09, stopped early on usage limit)

Done: worktrees `superset-wt-bench-base` (master `d0b52a8a4`) and
`superset-wt-bench-change` (master + PR #47102 `superset/` diff, uncommitted);
`setup.sh` completed (metadata DB, admin, dataset, 4 charts, 100k-row data);
`keycheck` verified: base cache key is order-sensitive (False), change is
order-insensitive (True).

Not done: no `run` has executed yet, so `bench.py run`, the guards and
`summarize` are untested; `results.md` does not exist; no numbers. Next:
`./run.sh <base-wt> run --seed 1 --p 0.5` once to debug, then `./runall.sh`
(sequentially; WSL was overloaded). Note: inside `wsl ... bash -lc "..."`
shell variables like `$B` were lost, so pass literal worktree paths.
