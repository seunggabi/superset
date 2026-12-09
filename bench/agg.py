"""Aggregate results/*.json into markdown tables: mean and (min-max) over seeds."""
import glob, json, os, statistics as st
H = os.path.dirname(os.path.abspath(__file__))
rows = {}
for f in sorted(glob.glob(f"{H}/results/*_s*.json")):
    r = json.load(open(f))
    rows.setdefault((r["scenario"], r["p_shuffle"], r["variant"]), []).append(r)

def m(rs, k, fmt="{:.0f}", scale=1):
    xs = [r[k] * scale for r in rs]
    return f"{fmt.format(st.mean(xs))} ({fmt.format(min(xs))}-{fmt.format(max(xs))})"

def guards(rs):
    g = {k: sum(r[k] for r in rs) for k in rs[0] if k.startswith("guard_") and k != "guard_correctness_checked"}
    bad = {k: v for k, v in g.items() if v}
    return ("PASS" if not bad else f"FAIL {bad}") + f", {sum(r['guard_correctness_checked'] for r in rs)} hits compared"

print("| scenario | p_shuffle | code | seeds | requests | hit rate % | engine executions | engine time s | p50 ms | p95 ms | max age s | guards |")
print("|---|---|---|---|---|---|---|---|---|---|---|---|")
for (sc, p, v), rs in sorted(rows.items(), key=lambda x: (x[0][0] != "plain", x[0][1], x[0][2])):
    print(f"| {sc} | {p} | {v} | {len(rs)} | {m(rs,'requests')} | {m(rs,'hit_rate','{:.1f}',100)} | {m(rs,'engine_executions')} | "
          f"{m(rs,'engine_s','{:.1f}')} | {m(rs,'lat_p50_ms','{:.1f}')} | {m(rs,'lat_p95_ms','{:.1f}')} | {m(rs,'max_age_s')} | {guards(rs)} |")
print()
print("Per-seed paired difference (change minus base), plain scenario:")
print("| p_shuffle | seed | hit rate base % | hit rate change % | queries base | queries change | queries saved % |")
print("|---|---|---|---|---|---|---|")
for p in sorted({k[1] for k in rows if k[0] == "plain"}):
    b = {r["seed"]: r for r in rows.get(("plain", p, "base"), [])}
    c = {r["seed"]: r for r in rows.get(("plain", p, "change"), [])}
    for s in sorted(set(b) & set(c)):
        print(f"| {p} | {s} | {100*b[s]['hit_rate']:.1f} | {100*c[s]['hit_rate']:.1f} | {b[s]['engine_executions']} | "
              f"{c[s]['engine_executions']} | {100*(1-c[s]['engine_executions']/b[s]['engine_executions']):.1f} |")
