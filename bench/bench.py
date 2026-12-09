"""Superset data-cache benchmark: baseline vs PR #47102 vs doctor-style tuning.

Subcommands (see README.md): gen-data, setup, keycheck, run, summarize.
gen-data / summarize need no Superset; the rest import Superset from PYTHONPATH.
"""

import argparse
import glob
import hashlib
import json
import os
import random
import sqlite3
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.environ.get("BENCH_WORK", os.path.expanduser("~/superset-bench-work"))

COUNTRIES = [
    "Argentina", "Australia", "Brazil", "Canada", "Chile", "China", "Egypt",
    "France", "Germany", "India", "Italy", "Japan", "Kenya", "Korea", "Mexico",
    "Norway", "Poland", "Spain", "Sweden", "Vietnam",
]  # all ASCII: the PR keeps mixed ASCII/non-ASCII lists in input order
PRODUCTS = [f"P{i:02d}" for i in range(40)]
CHANNELS = ["web", "store", "phone", "partner"]
MONTHS = [f"{y}-{m:02d}" for y in (2024, 2025) for m in range(1, 13)]
ROWS = 100_000

# Four dashboard charts. c1/c2 carry an explicit low cache_timeout (60 s),
# c3/c4 inherit the deployment default (DATA_CACHE_CONFIG, 900 s).
CHARTS = [
    {"name": "Revenue by country", "columns": ["country"], "metric": "sum_revenue", "timeout": 60},
    {"name": "Units by product", "columns": ["product"], "metric": "sum_units", "timeout": 60},
    {"name": "Revenue by month", "columns": ["month"], "metric": "sum_revenue", "timeout": None},
    {"name": "Total revenue", "columns": [], "metric": "sum_revenue", "timeout": None},
]
DEFAULT_TIMEOUT = 900
# Assumption for the doctor scenario: the table is reloaded at most once an
# hour, so data up to 3600 s old is as fresh as the source allows. The doctor
# raises the 60 s charts only to the deployment default (900 s), below that.
DATA_CHANGE_INTERVAL = 3600
DOCTOR_TIMEOUT = 900

WORKLOAD = {
    "window_s": 4 * 3600,  # simulated time span of dashboard traffic
    "sessions": 250,  # viewer sessions, arrivals uniform over the window
    "country_pool": 12,  # popular country selections (2-5 values), Zipf(1) popularity
    "p_no_country": 0.2,
    "channel_pool": 3,  # popular channel selections (2-3 values)
    "p_no_channel": 0.5,
    "mean_extra_loads": 1.5,  # reloads per session, geometric
    "max_loads": 6,
    "mean_gap_s": 180,  # time between reloads, exponential
    "p_change_filters": 0.3,  # chance a reload picks a new filter state
    "p_force": 0.03,  # chance a load is a forced refresh (all charts)
}


OVER = None  # per-chart timeouts (4 ints) for doctor-suggested; set from --timeouts


def timeout_for(chart, scenario):
    if scenario == "doctor-suggested":
        return OVER[CHARTS.index(chart)]
    if scenario == "doctor" and chart["timeout"] is not None:
        return max(chart["timeout"], DOCTOR_TIMEOUT)
    return chart["timeout"] if chart["timeout"] is not None else DEFAULT_TIMEOUT


# ---------------------------------------------------------------- data
def gen_data():
    os.makedirs(WORK, exist_ok=True)
    path = f"{WORK}/data.db"
    if os.path.exists(path):
        print("data exists", path)
        return
    rng = random.Random(0)
    con = sqlite3.connect(path)
    con.execute(
        "CREATE TABLE sales (month TEXT, country TEXT, product TEXT, "
        "channel TEXT, revenue REAL, units INTEGER)"
    )
    con.executemany(
        "INSERT INTO sales VALUES (?,?,?,?,?,?)",
        (
            (
                rng.choice(MONTHS), rng.choice(COUNTRIES), rng.choice(PRODUCTS),
                rng.choice(CHANNELS), round(rng.uniform(1, 500), 2), rng.randint(1, 20),
            )
            for _ in range(ROWS)
        ),
    )
    con.commit()
    con.close()
    print("wrote", path)


# ---------------------------------------------------------------- workload
def gen_workload(seed, p_shuffle):
    """Dashboard loads, sorted by time. Identical for every p_shuffle except the
    value order: shuffles come from a separate RNG stream that is always consumed."""
    w = WORKLOAD
    rng = random.Random(seed)
    order_rng = random.Random(seed * 1_000_003 + 7)
    country_sets = [rng.sample(COUNTRIES, rng.randint(2, 5)) for _ in range(w["country_pool"])]
    channel_sets = [rng.sample(CHANNELS, rng.randint(2, 3)) for _ in range(w["channel_pool"])]
    zipf = lambda n: [1 / (i + 1) for i in range(n)]  # noqa: E731

    def ordered(values):
        perm = order_rng.sample(values, len(values))
        return perm if order_rng.random() < p_shuffle else list(values)

    def draw_state():
        filters = []
        if rng.random() >= w["p_no_country"]:
            vals = rng.choices(country_sets, zipf(len(country_sets)))[0]
            filters.append(["country", ordered(vals)])
        if rng.random() >= w["p_no_channel"]:
            vals = rng.choices(channel_sets, zipf(len(channel_sets)))[0]
            filters.append(["channel", ordered(vals)])
        return filters

    loads = []
    q = w["mean_extra_loads"] / (1 + w["mean_extra_loads"])
    for _ in range(w["sessions"]):
        t = rng.uniform(0, w["window_s"])
        state = draw_state()
        extra = 0
        while extra < w["max_loads"] - 1 and rng.random() < q:
            extra += 1
        for i in range(1 + extra):
            if i:
                t += rng.expovariate(1 / w["mean_gap_s"])
                if rng.random() < w["p_change_filters"]:
                    state = draw_state()
            loads.append({"t": round(t, 3), "filters": state, "force": rng.random() < w["p_force"]})
    loads.sort(key=lambda x: x["t"])
    return loads


# ---------------------------------------------------------------- superset
def app_ctx():
    wt = os.environ["BENCH_WT"]
    import superset
    import superset_core

    for mod in (superset, superset_core):
        assert os.path.realpath(mod.__file__).startswith(os.path.realpath(wt)), mod.__file__
    from superset.app import create_app

    app = create_app()
    cfg = app.config
    assert cfg["SQLALCHEMY_DATABASE_URI"].startswith(f"sqlite:///{WORK}/"), cfg["SQLALCHEMY_DATABASE_URI"]
    for k in ("DATA_CACHE_CONFIG", "CACHE_CONFIG", "RESULTS_BACKEND", "CELERY_CONFIG"):
        assert "redis" not in repr(cfg.get(k)).lower(), k
    assert cfg["DATA_CACHE_CONFIG"]["CACHE_DIR"].startswith(WORK)
    return app


def setup():
    app = app_ctx()
    with app.app_context():
        from superset.connectors.sqla.models import SqlaTable, SqlMetric, TableColumn
        from superset.extensions import db
        from superset.models.core import Database
        from superset.models.slice import Slice

        if db.session.query(Database).filter_by(database_name="bench_data").first():
            print("already set up")
            return
        database = Database(database_name="bench_data", sqlalchemy_uri=f"sqlite:///{WORK}/data.db")
        db.session.add(database)
        types = {"revenue": "REAL", "units": "INTEGER"}
        tbl = SqlaTable(table_name="sales", database=database)
        tbl.columns = [
            TableColumn(column_name=c, type=types.get(c, "TEXT"), groupby=True, filterable=True)
            for c in ("month", "country", "product", "channel", "revenue", "units")
        ]
        tbl.metrics = [
            SqlMetric(metric_name="sum_revenue", expression="SUM(revenue)"),
            SqlMetric(metric_name="sum_units", expression="SUM(units)"),
        ]
        db.session.add(tbl)
        db.session.flush()
        for c in CHARTS:
            db.session.add(Slice(
                slice_name=c["name"], viz_type="table", datasource_type="table",
                datasource_id=tbl.id, params=json.dumps({"viz_type": "table"}),
                cache_timeout=c["timeout"],
            ))
        db.session.commit()
        print("setup done, table id", tbl.id)


class Harness:
    """Superset objects plus an engine-execution counter at Database.get_df."""

    def __init__(self, app, scenario):
        from superset.connectors.sqla.models import SqlaTable
        from superset.extensions import db, security_manager
        from superset.models.core import Database
        from superset.models.slice import Slice

        self.engine = {"n": 0, "s": 0.0, "on": True}
        orig = Database.get_df
        engine = self.engine

        def get_df(self_, sql, *a, **k):
            t0 = time.perf_counter()
            try:
                return orig(self_, sql, *a, **k)
            finally:
                if engine["on"]:
                    engine["n"] += 1
                    engine["s"] += time.perf_counter() - t0

        Database.get_df = get_df
        self.table = db.session.query(SqlaTable).filter_by(table_name="sales").one()
        self.slices = []
        for c in CHARTS:
            s = db.session.query(Slice).filter_by(slice_name=c["name"]).one()
            t = timeout_for(c, scenario)
            s.cache_timeout = None if c["timeout"] is None and t == DEFAULT_TIMEOUT else t
            self.slices.append(s)
        db.session.commit()
        self.user = security_manager.find_user(username="admin")
        assert self.user, "run setup (fab create-admin) first"

    def request(self, i, filters, force):
        from superset.common.query_context_factory import QueryContextFactory

        c = CHARTS[i]
        qc = QueryContextFactory().create(
            datasource={"id": self.table.id, "type": "table"},
            queries=[{
                "columns": c["columns"],
                "metrics": [c["metric"]],
                "filters": [{"col": col, "op": "IN", "val": vals} for col, vals in filters],
                "orderby": [[c["columns"][0], True]] if c["columns"] else [],
                "row_limit": 10000,
            }],
            form_data={"slice_id": self.slices[i].id, "viz_type": "table"},
            force=force,
        )
        return qc

    def payload(self, i, filters, force):
        q = self.request(i, filters, force).get_payload()["queries"][0]
        if q.get("error") or str(q.get("status")).lower().endswith("failed"):
            raise RuntimeError(q.get("error"))
        return q

    def key(self, i, filters):
        qc = self.request(i, filters, False)
        return qc.query_cache_key(qc.queries[0])


def data_hash(q):
    return hashlib.sha256(json.dumps(q["data"], sort_keys=True, default=str).encode()).hexdigest()


def in_superset(fn):
    import cachelib.file

    clock = [0.0]
    cachelib.file.time = lambda: clock[0]  # virtual clock for cache expiry
    app = app_ctx()
    with app.test_request_context():
        from superset.utils.core import override_user
        from superset.extensions import security_manager

        with override_user(security_manager.find_user(username="admin")):
            return fn(app, clock)


def keycheck(h):
    a = h.key(0, [["country", ["Spain", "France", "Japan"]]])
    b = h.key(0, [["country", ["France", "Japan", "Spain"]]])
    return a == b


def suggest(args):
    """Doctor usage check on a recorded request log: log rows in the shape
    events.parse_event reads, then usage's own aggregation and timeout rule
    (the value that becomes the `usage_expired_misses` action). Run with
    BENCH_WT = the doctor-usage worktree."""
    from datetime import datetime, timedelta
    from types import SimpleNamespace

    rows = json.load(open(args.record))

    def body(app, clock):
        from superset.doctor import events, usage

        t0 = datetime(2026, 1, 1)
        evs = []
        for n, r in enumerate(rows, 1):
            c = CHARTS[r["chart"]]
            query = {
                "columns": c["columns"], "metrics": [c["metric"]],
                "filters": [{"col": col, "op": "IN", "val": v} for col, v in r["filters"]],
                "orderby": [[c["columns"][0], True]] if c["columns"] else [], "row_limit": 10000,
            }
            rec = {"queries": [query], "force": str(r["force"]).lower(), "result_format": "json",
                   "query_ms": [r["ms"]] if not r["cached"] else [],
                   "cache_age_s": [r["age"]] if r["cached"] and r["age"] is not None else []}
            row = SimpleNamespace(id=n, dttm=t0 + timedelta(seconds=r["t"]), slice_id=r["chart"] + 1,
                                  dashboard_id=1, user_id=1, json=json.dumps(rec))
            evs.append(usage._event(row))
        charts, _ = usage._aggregate(evs[::-1])  # newest first, as _read_events returns
        out = []
        for i in range(len(CHARTS)):
            ch = charts.get(i + 1)
            gaps = usage._expired_gaps(ch, OVER[i]) if ch else []
            out.append({"chart": i, "current": OVER[i], "expired_misses": len(gaps),
                        "suggested": usage._suggested_timeout(ch, OVER[i]) if ch else None})
        return out

    print(json.dumps(in_superset(body)))


def percentile(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]


def run(args):
    loads = [x for x in gen_workload(args.seed, args.p) if args.t0 <= x["t"] < args.t1]
    label = args.scenario + (f"@t{args.t0:g}-{args.t1:g}" if (args.t0, args.t1) != (0, WORKLOAD["window_s"]) else "")
    wl_hash = hashlib.sha256(json.dumps(loads).encode()).hexdigest()[:12]

    def body(app, clock):
        h = Harness(app, args.scenario)
        order_insensitive = keycheck(h)
        con = sqlite3.connect(f"{WORK}/data.db")  # warm the page cache
        con.execute("SELECT SUM(revenue) FROM sales").fetchall()
        con.close()
        expected = [timeout_for(c, args.scenario) for c in CHARTS]
        produced = {}  # cache_key -> virtual time of the engine run that stored it
        rec = []
        failures, inconsistent, missing_origin = 0, 0, 0
        for load in loads:
            clock[0] = load["t"]
            for i in range(len(CHARTS)):
                n0, s0, t0 = h.engine["n"], h.engine["s"], time.perf_counter()
                try:
                    q = h.payload(i, load["filters"], load["force"])
                except Exception as ex:  # noqa: BLE001
                    failures += 1
                    print("FAIL", i, load, ex, file=sys.stderr)
                    continue
                lat = time.perf_counter() - t0
                ran = h.engine["n"] - n0
                cached = bool(q["is_cached"])
                inconsistent += (cached and ran > 0) or (not cached and ran == 0)
                age = None
                if cached:
                    if q["cache_key"] in produced:
                        age = clock[0] - produced[q["cache_key"]]
                    else:
                        missing_origin += 1
                else:
                    produced[q["cache_key"]] = clock[0]
                rec.append({
                    "t": load["t"], "ms": (h.engine["s"] - s0) * 1000 if ran else None,
                    "chart": i, "filters": load["filters"], "force": load["force"],
                    "cached": cached, "lat": lat, "age": age, "hash": data_hash(q),
                    "ttl": q.get("cache_timeout"),
                })
        engine_n, engine_s = h.engine["n"], h.engine["s"]
        if args.record:  # training window: save the request log for `suggest`, no guards
            keys = ("t", "chart", "filters", "force", "cached", "ms", "age")
            json.dump([{k: r[k] for k in keys} for r in rec], open(args.record, "w"))
            print("recorded", len(rec), "requests to", args.record)
            return None

        # correctness: each cached response vs an uncached run of the exact request
        h.engine["on"] = False
        ref, mismatches, checked = {}, 0, 0
        for r in rec:
            if not r["cached"]:
                continue
            k = json.dumps([r["chart"], r["filters"]])
            if k not in ref:
                ref[k] = data_hash(h.payload(r["chart"], r["filters"], True))
            checked += 1
            mismatches += ref[k] != r["hash"]

        ages = [r["age"] for r in rec if r["age"] is not None]
        stale_ttl = sum(r["age"] > expected[r["chart"]] for r in rec if r["age"] is not None)
        stale_src = sum(a > DATA_CHANGE_INTERVAL for a in ages)
        ttl_wrong = sum(r["ttl"] != expected[r["chart"]] for r in rec)
        lat = [r["lat"] * 1000 for r in rec]
        hits = sum(r["cached"] for r in rec)
        forced = sum(r["force"] for r in rec)
        return {
            "variant": args.variant, "scenario": label, "seed": args.seed, "p_shuffle": args.p,
            "workload": WORKLOAD, "workload_sha": wl_hash, "loads": len(loads),
            "order_insensitive_key": order_insensitive,
            "requests": len(rec) + failures, "forced": forced, "hits": hits,
            "hit_rate": hits / len(rec), "hit_rate_unforced": hits / (len(rec) - forced),
            "engine_executions": engine_n, "engine_s": round(engine_s, 3),
            "lat_p50_ms": round(percentile(lat, 50), 2), "lat_p90_ms": round(percentile(lat, 90), 2), "lat_p95_ms": round(percentile(lat, 95), 2),
            "lat_hit_p50_ms": round(percentile([r["lat"] * 1000 for r in rec if r["cached"]] or [0], 50), 2),
            "lat_miss_p50_ms": round(percentile([r["lat"] * 1000 for r in rec if not r["cached"]] or [0], 50), 2),
            "guard_failures": failures, "guard_hit_flag_inconsistent": inconsistent,
            "guard_correctness_checked": checked, "guard_correctness_mismatches": mismatches,
            "guard_stale_over_ttl": stale_ttl, "guard_stale_over_source_interval": stale_src,
            "guard_ttl_not_as_configured": ttl_wrong, "guard_hit_without_origin": missing_origin,
            "max_age_s": round(max(ages), 1) if ages else 0,
            "expected_ttl": expected,
        }

    res = in_superset(body)
    if res is None:
        return
    os.makedirs(f"{HERE}/results", exist_ok=True)
    out = f"{HERE}/results/{args.variant}_{label}_p{args.p}_s{args.seed}.json"
    with open(out, "w") as f:
        json.dump(res, f, indent=1)
    print(json.dumps({k: v for k, v in res.items() if k != "workload"}))


# ---------------------------------------------------------------- summary
def summarize():
    rows = {}
    for path in sorted(glob.glob(f"{HERE}/results/*.json")):
        r = json.load(open(path))
        rows.setdefault((r["scenario"], r["variant"], r["p_shuffle"]), []).append(r)

    def ms(rs, k, fmt="{:.0f}"):
        xs = [r[k] for r in rs]
        sd = statistics.stdev(xs) if len(xs) > 1 else 0
        return f"{fmt.format(statistics.mean(xs))} ± {fmt.format(sd)}"

    print("| scenario | code | p_shuffle | seeds | requests | hit rate % | engine executions | engine time s | p50 ms | p90 ms | p95 ms | guards |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for (sc, var, p), rs in sorted(rows.items(), key=lambda x: (x[0][2], x[0][0] != "plain", x[0][1])):
        g = sum(r[k] for r in rs for k in r if k.startswith("guard_") and k != "guard_correctness_checked")
        checked = sum(r["guard_correctness_checked"] for r in rs)
        for r in rs:
            r["hit_pct"] = 100 * r["hit_rate"]
        print(f"| {sc} | {var} | {p} | {len(rs)} | {ms(rs, 'requests')} | {ms(rs, 'hit_pct', '{:.1f}')} | "
              f"{ms(rs, 'engine_executions')} | {ms(rs, 'engine_s', '{:.1f}')} | {ms(rs, 'lat_p50_ms', '{:.1f}')} | "
              f"{ms(rs, 'lat_p90_ms', '{:.0f}')} | {ms(rs, 'lat_p95_ms', '{:.0f}')} | {'pass' if g == 0 else f'FAIL ({g})'} ({checked} hits checked) |")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["gen-data", "setup", "keycheck", "run", "summarize", "suggest"])
    ap.add_argument("--variant", default="base")
    ap.add_argument("--scenario", default="plain", choices=["plain", "doctor", "doctor-suggested"])
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--p", type=float, default=0.5, help="share of filter states in a shuffled value order")
    ap.add_argument("--timeouts", help="doctor-suggested: 4 comma-separated per-chart timeouts in seconds")
    ap.add_argument("--t0", type=float, default=0, help="replay loads from this simulated second")
    ap.add_argument("--t1", type=float, default=WORKLOAD["window_s"], help="... up to this one")
    ap.add_argument("--record", help="run: write the request log here and stop; suggest: read it")
    args = ap.parse_args()
    global OVER
    if args.timeouts:
        OVER = [int(x) for x in args.timeouts.split(",")]
        assert len(OVER) == len(CHARTS)
    if args.cmd == "gen-data":
        gen_data()
    elif args.cmd == "setup":
        setup()
    elif args.cmd == "keycheck":
        print("order-insensitive cache key:", in_superset(lambda app, _c: keycheck(Harness(app, "plain"))))
    elif args.cmd == "suggest":
        suggest(args)
    elif args.cmd == "run":
        run(args)
    else:
        summarize()


if __name__ == "__main__":
    main()
