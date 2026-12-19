"""Stricter check: leave out every record within EXCLUDE_M of the test record (any date), not just its event.

The same central localities (Maitighar, Putalisadak) recur in many events, so leaving one
event out still leaves the place in training. Here the place goes too. Two reference sets:
random zones anywhere in the valley box, and random zones on the valley floor only
(dem <= 1450 m, slope <= 8 degrees), which is the fair comparison for city records.
"""
import csv
import json
import sys

import numpy as np
import pandas as pd

import loeo
import matching
import passability_model as pm

EXCLUDE_M = 1000.0


def run():
    rng = np.random.default_rng(loeo.SEED)
    f, series, point_of, ids, vtree, pos = loeo.prepare()
    zones = loeo.zones_for_records(f, ids, vtree, pos)
    recs = {r["id"]: r for r in csv.DictReader(open(loeo.HERE.parents[0] / "records" / "records.csv", encoding="utf-8"))}
    xy = {z["id"]: matching.TO_UTM.transform(float(recs[z["id"]]["longitude"]), float(recs[z["id"]]["latitude"])) for z in zones}
    floor = ((f.dem_mean <= 1450) & (f.slope_deg_max <= 8)).to_numpy()
    print("valley-floor stretches:", int(floor.sum()), "of", len(f))
    rz = loeo.random_zones(f, ids, vtree, pos, rng)
    rz_floor = {"point": [], "area": []}
    cand = np.flatnonzero(floor)
    for c in rng.choice(cand, loeo.N_RANDOM_ZONES, replace=False):
        x, y = matching.TO_UTM.transform(f.lon[c], f.lat[c])
        for prec, rad in loeo.RADIUS.items():
            idx = sorted({pos[s] for s in ids[vtree.query_ball_point([x, y], rad)] if s in pos})
            rz_floor[prec].append(np.array(idx))
    out, per = {}, []
    for mname in ("logreg", "gboost", "hand_rule"):
        pa, pf = [], []
        for z in zones:
            if mname == "hand_rule":
                s = -f.hand_m_min.to_numpy()
            else:
                train = [t for t in zones if np.hypot(xy[t["id"]][0] - xy[z["id"]][0], xy[t["id"]][1] - xy[z["id"]][1]) > EXCLUDE_M]
                if not train:
                    continue
                prow = np.concatenate([t["idx"] for t in train])
                pw = np.concatenate([np.full(len(t["idx"]), 1 / len(t["idx"])) for t in train])
                urows, _ = loeo.unlabelled(f, point_of, series, np.random.default_rng(loeo.SEED + 1), loeo.N_UNL)
                df = pd.concat([f.iloc[prow], f.iloc[urows]])
                X = pm.transform(df, pm.STATIC)
                y = np.r_[np.ones(len(prow)), np.zeros(len(urows))]
                ok = np.isfinite(X).all(axis=1)
                w = pm.balanced_weights(pw[ok[:len(prow)]], int(ok[len(prow):].sum()))
                model = pm.fit(pm.make_models(loeo.SEED)[mname], X[ok], y[ok], w)
                s = model.predict_proba(pm.transform(f, pm.STATIC))[:, 1]
            zs = float(np.mean(s[z["idx"]]))
            for ref, store in ((rz, pa), (rz_floor, pf)):
                r = np.array([np.mean(s[i]) for i in ref[z["prec"]] if len(i)])
                store.append(float((r < zs).mean() + 0.5 * (r == zs).mean()))
            per.append({"model": mname, "record": z["id"], "event": z["event"], "pct_any": round(pa[-1], 3), "pct_floor": round(pf[-1], 3)})
        res = {}
        for name, p in (("vs_random_zones_anywhere", pa), ("vs_random_zones_on_valley_floor", pf)):
            n = len(p)
            res[name] = {"records_scored": n, "mean_zone_percentile": round(float(np.mean(p)), 3)}
            for q in loeo.QS:
                k = int(sum(v >= 1 - q for v in p))
                res[name][f"hit@top{int(q * 100)}%"] = {"hits": k, "of": n, "rate": round(k / n, 3),
                                                       "wilson95": [round(v, 3) for v in pm.wilson(k, n)], "chance": q}
        out[mname] = res
        print(mname, {k: (v["mean_zone_percentile"], v["hit@top10%"]["hits"], v["hit@top20%"]["hits"]) for k, v in res.items()}, flush=True)
    return out, per


if __name__ == "__main__":
    res, per = run()
    json.dump(res, open(loeo.HERE / "results" / "loeo_spatial_metrics.json", "w"), indent=1)
    pd.DataFrame(per).to_csv(loeo.HERE / "results" / "loeo_spatial_per_record.csv", index=False)
