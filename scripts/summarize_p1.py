import glob, re, sys, pandas as pd
RES = sys.argv[1] if len(sys.argv) > 1 else "results"
rows = []
for f in sorted(glob.glob(f"{RES}/p1_*_x_*_floor0.15.csv")):
    s, per = re.search(r"p1_(.+)_x_(.+)_floor", f).groups()
    R = pd.read_csv(f).set_index("p")
    at = lambda p, c: R[c].get(p, float("nan"))
    err6 = 100 * (at(6, "pooled_forecast") - at(6, "passengers_pooled_net")) / at(6, "passengers_pooled_net")
    rows.append(dict(scenario=s, period=per, passengers_p4=at(4, "passengers_per_od"), passengers_p6=at(6, "passengers_per_od"), passengers_p10=at(10, "passengers_per_od"),
                     VOH_p4=at(4, "VOH_pct"), VOH_p6=at(6, "VOH_pct"), VOH_max=R.VOH_pct.max(), p_at_max=R.VOH_pct.idxmax(),
                     min_jaccard=R.jaccard.min(), pooled_forecast_err_p6=round(err6, 1)))
T = pd.DataFrame(rows)
order = {"launch": 0, "adopter": 1, "mature": 2}
T = T.sort_values(["scenario", "period"], key=lambda c: c.map(order) if c.name == "scenario" else c)
print("RQ1 grid, exact shares, saving floor 0.15 (VOH in % of passengers; forecast error = pooled model vs truth on its own network)\n")
print(T.to_string(index=False))
T.to_csv(f"{RES}/rq1_grid_summary.csv", index=False); print(f"\nsaved {RES}/rq1_grid_summary.csv")
