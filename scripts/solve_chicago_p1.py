"""
Model P1: vertiport location for one period

For each budget p, it solves the MILP twice:
  - per OD: each OD pair has its own switching thresholds (mean mu_od, spread sigma_od). I treat this as the truth.
  - pooled: every OD pair gets the pooled average-customer share (same average level, no heterogeneity).
Then I check how many passengers the pooled network really carries under the per-OD shares.
The gap is the value of heterogeneity (RQ1).
"""
import os
import pickle
import pandas as pd
import gurobipy as gp
from gurobipy import GRB


def evaluate(opt, sites, col):
    """
    Passengers per day of a fixed network (Proposition 1, no solver needed).
    An option is usable only if both of its vertiports are open.
    Each OD pair takes its best usable option. OD pairs with none stay on the ground.
    """
    usable = opt.i.isin(sites) & opt.j.isin(sites)
    pax = opt.loc[usable, col] * opt.loc[usable, "D"]
    best_per_od = pax.groupby(opt.loc[usable, "od_row"]).max()
    return float(best_per_od.sum())


def solve(opt, V, col, p):
    """
    The MILP: choose at most p vertiports (y) and route each OD pair through
    at most one open pair of vertiports (x). Returns the open sites,
    the objective (passengers per day) and the solve time.
    """
    m = gp.Model()
    m.Params.OutputFlag = 0

    y = m.addVars(V, vtype=GRB.BINARY, name="y")      # y[i] = 1 if a vertiport is built at site i
    x = m.addVars(len(opt), ub=1.0, name="x")          # x[k] = fraction of the OD pair offered option k

    # objective: passengers = demand * share * x, summed over all options
    m.setObjective(gp.quicksum(opt[col].iat[k] * opt.D.iat[k] * x[k] for k in range(len(opt))), GRB.MAXIMIZE)

    for od_row, rows in opt.groupby("od_row").groups.items():
        # assignment: at most one option per OD pair
        m.addConstr(gp.quicksum(x[k] for k in rows) <= 1, name=f"assign_{od_row}")

        # departure link: you can only board at a built vertiport
        for i, rows_i in opt.loc[rows].groupby("i").groups.items():
            m.addConstr(gp.quicksum(x[k] for k in rows_i) <= y[i])

        # arrival link: you can only land at a built vertiport
        for j, rows_j in opt.loc[rows].groupby("j").groups.items():
            m.addConstr(gp.quicksum(x[k] for k in rows_j) <= y[j])

    # budget
    m.addConstr(y.sum() <= p, name="budget")

    m.optimize()

    open_sites = [i for i in V if y[i].X > 0.5]        # > 0.5 because solver values are floats
    return open_sites, m.ObjVal, m.Runtime


def run_p1(scenario="adopter", period="weekday", share="x", floor=0.15, pmax=10, instance="chicago"):
    """
    scenario: launch, adopter or mature (fare and value of time)
    period:   am, midday, pm, other, weekend, or weekday (the four weekday periods together)
    share:    "x" = exact share, "a" = the paper's DRO share
    floor:    minimum time saving for an option to be offered
    pmax:     largest budget to try
    instance: which instance pickle to load (chicago, chicago77, ...)
    """
    if instance == "chicago":
        results_folder = "results"
    else:
        results_folder = f"results_{instance}"

    # load the instance built by build_chicago_instance.py and add_shares_v2.py
    with open(f"data/processed/{instance}_instance.pkl", "rb") as f:
        inst = pickle.load(f)
    od = inst["od"]
    opt = inst["options"].copy()
    candidates = inst["candidates"]

    site_name = dict(zip(candidates.zone, candidates.name))
    V = candidates.zone.tolist()

    # keep the options of this period that save enough time
    if period == "weekday":
        periods = ["am", "midday", "pm", "other"]
    else:
        periods = [period]
    keep = opt.period.isin(periods) & (opt.saving >= floor)
    opt = opt[keep].reset_index(drop=True)             # renumber 0..n-1 so row label = position = key of x

    # demand of the OD pair, copied on each of its options
    opt["D"] = od.loc[opt.od_row, "trips_per_day"].values

    # names of the two share columns in the instance (per OD and pooled)
    col_per_od = f"{share}_per_od_{scenario}"
    col_pooled = f"{share}_pooled_{scenario}"

    # drop options that are useless in both models
    opt = opt[(opt[col_per_od] > 0) | (opt[col_pooled] > 0)].reset_index(drop=True)

    share_name = "exact" if share == "x" else "DRO"
    print(f"scenario {scenario}, share {share_name}, period {period}, saving floor {floor}: "
          f"{opt.od_row.nunique()} OD x period, {len(opt)} options")

    rows = []
    for p in range(1, pmax + 1):
        sites_per_od, pax_per_od, time_per_od = solve(opt, V, col_per_od, p)
        sites_pooled, pax_pooled, time_pooled = solve(opt, V, col_pooled, p)

        # the pooled network, scored with the per-OD (true) shares
        truth_pooled = evaluate(opt, sites_pooled, col_per_od)

        if pax_per_od > 0:
            voh = round(100 * (pax_per_od - truth_pooled) / pax_per_od, 1)
        else:
            voh = 0                                     # p = 1: no pair of sites, no passengers

        common = set(sites_per_od) & set(sites_pooled)
        either = set(sites_per_od) | set(sites_pooled)
        jaccard = len(common) / len(either)

        rows.append({
            "p": p,
            "pax_per_od": round(pax_per_od),
            "pax_pooled_net": round(truth_pooled),
            "VOH_pct": voh,
            "pooled_forecast": round(pax_pooled),
            "jaccard": round(jaccard, 2),
            "sec": round(time_per_od + time_pooled, 1),
            "sites_per_od": ", ".join(site_name[i] for i in sites_per_od),
            "sites_pooled": ", ".join(site_name[i] for i in sites_pooled),
        })

    R = pd.DataFrame(rows)

    print("\npax_per_od = passengers/day of the best network under OD-specific shares (truth)")
    print("pax_pooled_net = same truth, network chosen with pooled shares; VOH_pct = loss from planning with the average")
    print("pooled_forecast = what the pooled model predicted for its own network\n")
    print(R.drop(columns=["sites_per_od", "sites_pooled"]).to_string(index=False))

    print("\nSites chosen:")
    for r in R.itertuples():
        print(f" p={r.p:2d}  per OD: {r.sites_per_od}")
        print(f"       pooled: {r.sites_pooled}")

    os.makedirs(results_folder, exist_ok=True)
    out = f"{results_folder}/p1_{scenario}_{share}_{period}_floor{floor}.csv"
    R.to_csv(out, index=False)
    print("\nsaved", out)
    return R


if __name__ == "__main__":
    scenarios = [
        "launch",
        "adopter",
        # "mature",
    ]
    periods = ["am", "midday", "pm", "other", "weekend", "weekday"]
    shares  = ["x"]            # add "a" to also run the DRO share

    for sc in scenarios:
        for per in periods:
            for sh in shares:
                run_p1(scenario=sc, period=per, share=sh)
