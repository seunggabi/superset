"""Microbenchmark (a): per-request cost of the extra chart-data log fields (PR #47121).
Real HTTP-layer requests (Flask test client) to /api/v1/chart/data with the default DBEventLogger.
Usage: BENCH_WT=<worktree> BENCH_WORK=<copy dir> python micro_events.py <label> <n_hit> <n_force>"""
import json, os, statistics as st, sys, time
label, n_hit, n_force = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
import superset
assert os.path.realpath(superset.__file__).startswith(os.path.realpath(os.environ["BENCH_WT"]))
from superset.app import create_app
app = create_app()
assert "redis" not in repr(app.config["DATA_CACHE_CONFIG"]).lower()
with app.app_context():
    from superset.extensions import db
    from superset.models.slice import Slice
    from superset.connectors.sqla.models import SqlaTable
    tid = db.session.query(SqlaTable).filter_by(table_name="sales").one().id
    sid = db.session.query(Slice).filter_by(slice_name="Revenue by country").one().id
    from superset.models.core import Log
    nlog0 = db.session.query(Log).count()
cl = app.test_client()
tok = cl.post("/api/v1/security/login", json={"username": "admin", "password": "bench-admin", "provider": "db", "refresh": True}).json["access_token"]
H = {"Authorization": f"Bearer {tok}"}
def body(force):
    return {"datasource": {"id": tid, "type": "table"}, "force": force,
            "form_data": {"slice_id": sid, "viz_type": "table"},
            "queries": [{"columns": ["country"], "metrics": ["sum_revenue"], "orderby": [["country", True]],
                         "filters": [{"col": "channel", "op": "IN", "val": ["web", "store"]}], "row_limit": 10000}],
            "result_format": "json", "result_type": "full"}
def timed(force, n):
    out = []
    for _ in range(n):
        t = time.perf_counter(); r = cl.post("/api/v1/chart/data", json=body(force), headers=H); out.append((time.perf_counter() - t) * 1000)
        assert r.status_code == 200, r.status_code
    return out
first = cl.post("/api/v1/chart/data", json=body(True), headers=H); assert first.status_code == 200
timed(False, 20)  # warm up
hit = timed(False, n_hit)
chk = cl.post("/api/v1/chart/data", json=body(False), headers=H).json["result"][0]["is_cached"]
force = timed(True, n_force)
with app.app_context():
    from superset.models.core import Log
    row = db.session.query(Log).filter(Log.action == "ChartDataRestApi.data").order_by(Log.id.desc()).first()
    fields = sorted(json.loads(row.json).keys())
p95 = lambda xs: sorted(xs)[int(0.95 * (len(xs) - 1))]
print(json.dumps({"label": label, "hit_ms": hit, "force_ms": force, "is_cached_on_hit": chk,
                  "log_json_keys": fields,
                  "hit_mean": st.mean(hit), "hit_p95": p95(hit), "force_mean": st.mean(force), "force_p95": p95(force)}))
