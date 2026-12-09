"""Microbenchmark (b): doctor usage scan over 200,000 synthetic ChartDataRestApi.data log rows.
Usage: BENCH_WT=<doctor-usage worktree> BENCH_WORK=<scratch dir> python micro_scan.py gen | scan [limit]
Two processes so that generating rows does not count towards the scan's peak memory."""
import json, os, random, resource, sqlite3, sys, time, tracemalloc
from datetime import datetime, timedelta
mode = sys.argv[1]
limit = int(sys.argv[2]) if len(sys.argv) > 2 else 50000
import superset
assert os.path.realpath(superset.__file__).startswith(os.path.realpath(os.environ["BENCH_WT"]))
from superset.app import create_app
app = create_app()
N = 200_000
with app.app_context():
    from superset.extensions import db
    from superset.models.core import Log
    if mode == 'gen':
      db.session.query(Log).delete(); db.session.commit()
    rng = random.Random(0)
    now = datetime.utcnow()
    def rows():
        for i in range(N):
            t = now - timedelta(seconds=(N - i) * 2)  # 200k rows over ~4.6 days
            hit = rng.random() < 0.5
            q = {"columns": ["c"], "metrics": ["m"], "filters": [{"col": "country", "op": "IN", "val": [f"v{rng.randint(0, 30)}"]}]}
            js = {"slice_id": rng.randint(1, 60), "result_type": "full", "result_format": "json", "force": False,
                  "queries": [q], "is_cached": [hit], "db_engine": "sqlite",
                  "cache_age_s": [rng.randint(0, 800) if hit else None], "row_count": [rng.randint(1, 500)],
                  "query_ms": [None if hit else rng.uniform(20, 3000)]}
            yield (i + 1, "ChartDataRestApi.data", 1, rng.randint(1, 60), rng.randint(1, 10), json.dumps(js), t)
    if mode == 'gen':
        db.session.execute(Log.__table__.insert(), [dict(id=a, action=b, user_id=c, slice_id=d, dashboard_id=e, json=f, dttm=g) for a, b, c, d, e, f, g in rows()])
        db.session.commit()
        assert db.session.query(Log).count() == N
        print('generated', N); sys.exit(0)
    assert db.session.query(Log).count() == N
    from superset.doctor.usage import analyze_usage
    rss0 = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    t = time.perf_counter(); res, summary = analyze_usage(7, limit); wall = time.perf_counter() - t
    peak_rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    tracemalloc.start(); analyze_usage(7, limit); _, peak_py = tracemalloc.get_traced_memory()
    out = {"limit": limit, "rows_in_logs": N, "wall_s": round(wall, 2), "rss_before_scan_mb": round(rss0, 1), "process_peak_rss_mb": round(peak_rss_mb, 1),
           "tracemalloc_peak_mb_second_run": round(peak_py / 2**20, 1), "findings": len(res),
           "summary_keys": sorted(summary)[:12]}
print(json.dumps(out))
