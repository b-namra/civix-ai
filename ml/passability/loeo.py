"""Leave-one-event-out evaluation of the baseline. Prints and saves results/loeo_metrics.json.

Unit of evaluation: a matched record's zone (the stretches within 400 m of an `area` record,
60 m of a `point` record). Its score is the zone's mean model score. That is compared with
the mean score of RANDOM zones of the same radius on the same date, so a hit means "this
zone ranks in the top q of zones" and chance is q by construction.
"""
import csv
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from pyproj import Transformer
from scipy.spatial import cKDTree
from sklearn.metrics import brier_score_loss

import matching
import passability_model as pm
import rain_features as rf

HERE = Path(__file__).parent
QS = (0.1, 0.2, 0.3)
N_UNL, N_RANDOM_ZONES, SEED = 20000, 1500, 0
RADIUS = {"point": matching.POINT_M, "area": matching.AREA_M}


def prepare():
    f = pm.load_stretches()
    f = f[f.in_valley_box & f.complete].reset_index(drop=True)
    series = rf.load_series()
    pts = list(series)
    tree = cKDTree(np.array(pts))
    f["pt"] = tree.query(f[["lat", "lon"]].to_numpy())[1]
    point_of = [pts[i] for i in f.pt]
    ids, vtree = matching.load_vertices()
    pos = {sid: i for i, sid in enumerate(f.stretch_id)}
    return f, series, point_of, ids, vtree, pos


def zones_for_records(f, ids, vtree, pos):
    recs = {r["id"]: r for r in csv.DictReader(open(HERE.parents[0] / "records" / "records.csv", encoding="utf-8"))}
    split = {r["record_id"]: r for r in csv.DictReader(open(HERE.parents[0] / "records" / "split.csv"))}
    out = []
    for rid, r in recs.items():
        if r["use_for_training"] != "yes" or r["in_valley"] != "yes" or r["location_precision"] not in ("point", "area"):
            continue
        x, y = matching.TO_UTM.transform(float(r["longitude"]), float(r["latitude"]))
        rad = RADIUS[r["location_precision"]]
        idx = sorted({pos[s] for s in ids[vtree.query_ball_point([x, y], rad)] if s in pos})
        if idx:
            out.append({"id": rid, "date": date.fromisoformat(r["date"]), "event": split[rid]["event_id"],
                        "prec": r["location_precision"], "idx": np.array(idx)})
    return out


def random_zones(f, ids, vtree, pos, rng):
    zones = {"point": [], "area": []}
    centers = rng.choice(len(f), N_RANDOM_ZONES, replace=False)
    for c in centers:
        x, y = matching.TO_UTM.transform(f.lon[c], f.lat[c])
        for prec, rad in RADIUS.items():
            idx = sorted({pos[s] for s in ids[vtree.query_ball_point([x, y], rad)] if s in pos})
            zones[prec].append(np.array(idx))
    return zones


def frame_for(f, point_of, series, rows, day_per_row, with_rain):
    df = f.iloc[rows].copy().reset_index(drop=True)
    if with_rain:
        cols = {c: np.full(len(df), np.nan) for c in pm.RAIN}
        cache = {}
        for i, (p, d) in enumerate(zip([point_of[r] for r in rows], day_per_row)):
            k = (p, d)
            if k not in cache:
                cache[k] = rf.features(series[p], d)
            for c in pm.RAIN:
                cols[c][i] = cache[k][c]
        for c in pm.RAIN:
            df[c] = cols[c]
    return df


def unlabelled(f, point_of, series, rng, n, exclude=()):
    days = [d for d in sorted(set(series[next(iter(series))])) if 6 <= d.month <= 10]
    rows = rng.integers(0, len(f), n)
    chosen = [days[i] for i in rng.integers(0, len(days), n)]
    keep = [i for i, d in enumerate(chosen) if not any(abs((d - e).days) <= 7 for e in exclude)]
    return rows[keep], [chosen[i] for i in keep]


def score_all(model, f, point_of, series, day, cols, with_rain):
    df = frame_for(f, point_of, series, np.arange(len(f)), [day] * len(f), with_rain)
    return model.predict_proba(pm.transform(df, cols))[:, 1]


def run():
    rng = np.random.default_rng(SEED)
    f, series, point_of, ids, vtree, pos = prepare()
    zones = zones_for_records(f, ids, vtree, pos)
    rz = random_zones(f, ids, vtree, pos, rng)
    events = sorted({z["event"] for z in zones})
    specs = {"static": (pm.STATIC, False), "static+rain": (pm.STATIC + pm.RAIN, True)}
    results = {}
    calib = {}
    per_record = []
    for fs, (cols, with_rain) in specs.items():
        for mname in ("logreg", "gboost", "hand_rule"):
            if mname == "hand_rule" and fs != "static":
                continue
            hits = {q: 0 for q in QS}
            n = 0
            pcts = []
            preds, labs, wts = [], [], []
            for ev in events:
                test = [z for z in zones if z["event"] == ev]
                train = [z for z in zones if z["event"] != ev]
                if mname != "hand_rule":
                    prow = np.concatenate([z["idx"] for z in train])
                    pday = [z["date"] for z in train for _ in z["idx"]]
                    pw = np.concatenate([np.full(len(z["idx"]), 1 / len(z["idx"])) for z in train])
                    urows, udays = unlabelled(f, point_of, series, np.random.default_rng(SEED + 1), N_UNL,
                                              exclude=[z["date"] for z in test])
                    dfp = frame_for(f, point_of, series, prow, pday, with_rain)
                    dfu = frame_for(f, point_of, series, urows, udays, with_rain)
                    df = pd.concat([dfp, dfu])
                    X = pm.transform(df, cols)
                    y = np.r_[np.ones(len(dfp)), np.zeros(len(dfu))]
                    ok = np.isfinite(X).all(axis=1)
                    w = pm.balanced_weights(pw[ok[:len(dfp)]], int(ok[len(dfp):].sum()))
                    model = pm.fit(pm.make_models(SEED)[mname], X[ok], y[ok], w)
                for z in test:
                    if mname == "hand_rule":
                        s = -f.hand_m_min.to_numpy()
                    else:
                        s = score_all(model, f, point_of, series, z["date"], cols, with_rain)
                        if not np.isfinite(s).all():
                            continue
                    zs = float(np.mean(s[z["idx"]]))
                    ref = np.array([np.mean(s[i]) for i in rz[z["prec"]] if len(i)])
                    pct = float((ref < zs).mean() + 0.5 * (ref == zs).mean())
                    pcts.append(pct)
                    n += 1
                    for q in QS:
                        hits[q] += pct >= 1 - q
                    per_record.append({"features": fs, "model": mname, "record": z["id"], "event": ev,
                                       "zone_percentile": round(pct, 3)})
                    if mname != "hand_rule":
                        preds += [zs]
            results[f"{fs}/{mname}"] = {
                "records_scored": n, "events": len(events),
                "mean_zone_percentile": round(float(np.mean(pcts)), 3),
                **{f"hit@top{int(q * 100)}%": {"hits": int(hits[q]), "of": n, "rate": round(hits[q] / n, 3),
                                              "wilson95": [round(v, 3) for v in pm.wilson(hits[q], n)],
                                              "chance": q} for q in QS}}
    # calibration of the balanced pseudo-label task, last fit per feature set (see report)
    return results, per_record


if __name__ == "__main__":
    res, per = run()
    (HERE / "results").mkdir(exist_ok=True)
    json.dump(res, open(HERE / "results" / "loeo_metrics.json", "w"), indent=1)
    pd.DataFrame(per).to_csv(HERE / "results" / "loeo_per_record.csv", index=False)
    for k, v in res.items():
        print(k, "scored", v["records_scored"], "mean pct", v["mean_zone_percentile"],
              {q: (v[q]["hits"], v[q]["rate"]) for q in v if q.startswith("hit")})
