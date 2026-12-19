"""Same leave-one-event-out and strict (place-held-out, valley-floor reference) evaluation as
loeo.py and loeo_spatial.py, with precomputed feature matrices so it runs in minutes.

Rules are unchanged: zones of 400 m (area) or 60 m (point) around records with a coordinate,
use_for_training=yes, in_valley=yes; unlabelled = 20,000 random rainy-season (stretch, day)
pairs with the same seeds; hit = zone mean score in the top q of random zones of the same
radius. `python loeo_fast.py` reproduces the numbers in results/loeo_metrics.json and
results/loeo_spatial_metrics.json; `--bipad` adds a clearly separate sensitivity run in which
the five BIPAD bridge rows (use_for_training=no) are counted as positives.
"""
import csv
import json
import sys
import time
from datetime import date

import numpy as np
import pandas as pd

import loeo
import matching
import passability_model as pm
import rain_features as rf

T0 = time.time()
LOGR = [i for i, c in enumerate(pm.STATIC + pm.RAIN) if c in pm.LOG_COLS]


def log(msg):
    print(f"[{(time.time() - T0) / 60:5.1f} min] {msg}", flush=True)


class Data:
    def __init__(self, include_bipad=False):
        self.f, self.series, self.point_of, self.ids, self.vtree, self.pos = loeo.prepare()
        self.Xs = pm.transform(self.f, pm.STATIC)
        self.pts = list(self.series)
        self.pt = self.f.pt.to_numpy()
        self._rain = {}
        self.zones = loeo.zones_for_records(self.f, self.ids, self.vtree, self.pos)
        if include_bipad:
            self.zones += self._bipad_zones()
        self.xy = {}
        recs = {r["id"]: r for r in csv.DictReader(open(loeo.HERE.parents[0] / "records" / "records.csv", encoding="utf-8"))}
        for z in self.zones:
            r = recs[z["id"]]
            self.xy[z["id"]] = matching.TO_UTM.transform(float(r["longitude"]), float(r["latitude"]))

    def _bipad_zones(self):
        out = []
        for r in csv.DictReader(open(loeo.HERE.parents[0] / "records" / "records.csv", encoding="utf-8")):
            if r["source_name"] != "BIPAD Portal":
                continue
            x, y = matching.TO_UTM.transform(float(r["longitude"]), float(r["latitude"]))
            idx = sorted({self.pos[s] for s in self.ids[self.vtree.query_ball_point([x, y], matching.AREA_M)] if s in self.pos})
            if idx:
                out.append({"id": r["id"], "date": date.fromisoformat(r["date"]), "event": "X-" + r["date"], "prec": "area", "idx": np.array(idx)})
        return out

    def rain_matrix(self, day):
        """(n_points, 5) log1p rain features for one day, cached."""
        if day not in self._rain:
            m = np.array([[rf.features(self.series[p], day)[c] for c in pm.RAIN] for p in self.pts])
            self._rain[day] = np.log1p(np.clip(m, 0, None))
        return self._rain[day]

    def X(self, rows, days, with_rain):
        X = self.Xs[rows]
        if not with_rain:
            return X
        R = np.vstack([self.rain_matrix(d)[self.pt[r]] for r, d in zip(rows, days)])
        return np.c_[X, R]

    def X_all(self, day, with_rain):
        return np.c_[self.Xs, self.rain_matrix(day)[self.pt]] if with_rain else self.Xs


def ref_sets(d, rng):
    rz = loeo.random_zones(d.f, d.ids, d.vtree, d.pos, rng)
    floor = ((d.f.dem_mean <= 1450) & (d.f.slope_deg_max <= 8)).to_numpy()
    rzf = {"point": [], "area": []}
    for c in rng.choice(np.flatnonzero(floor), loeo.N_RANDOM_ZONES, replace=False):
        x, y = matching.TO_UTM.transform(d.f.lon[c], d.f.lat[c])
        for prec, rad in loeo.RADIUS.items():
            idx = sorted({d.pos[s] for s in d.ids[d.vtree.query_ball_point([x, y], rad)] if s in d.pos})
            rzf[prec].append(np.array(idx))
    return rz, rzf


def pct(s, zone_idx, ref):
    zs = float(np.mean(s[zone_idx]))
    r = np.array([np.mean(s[i]) for i in ref if len(i)])
    return float((r < zs).mean() + 0.5 * (r == zs).mean())


def summarise(p):
    out = {"records_scored": len(p), "mean_zone_percentile": round(float(np.mean(p)), 3)}
    for q in loeo.QS:
        k = int(sum(v >= 1 - q for v in p))
        out[f"hit@top{int(q * 100)}%"] = {"hits": k, "of": len(p), "rate": round(k / len(p), 3),
                                         "wilson95": [round(v, 3) for v in pm.wilson(k, len(p))], "chance": q}
    return out


def fit_fold(d, train, test_days, mname, with_rain):
    prow = np.concatenate([z["idx"] for z in train])
    pday = [z["date"] for z in train for _ in z["idx"]]
    pw = np.concatenate([np.full(len(z["idx"]), 1 / len(z["idx"])) for z in train])
    urows, udays = loeo.unlabelled(d.f, d.point_of, d.series, np.random.default_rng(loeo.SEED + 1), loeo.N_UNL, exclude=test_days)
    X = np.vstack([d.X(prow, pday, with_rain), d.X(urows, udays, with_rain)])
    y = np.r_[np.ones(len(prow)), np.zeros(len(urows))]
    ok = np.isfinite(X).all(axis=1)
    w = pm.balanced_weights(pw[ok[:len(prow)]], int(ok[len(prow):].sum()))
    return pm.fit(pm.make_models(loeo.SEED)[mname], X[ok], y[ok], w)


def event_loeo(d, rz):
    events = sorted({z["event"] for z in d.zones})
    out = {}
    for fs, with_rain in (("static", False), ("static+rain", True)):
        for mname in ("logreg", "gboost", "hand_rule"):
            if mname == "hand_rule" and with_rain:
                continue
            p = []
            for ev in events:
                test = [z for z in d.zones if z["event"] == ev]
                train = [z for z in d.zones if z["event"] != ev]
                model = None if mname == "hand_rule" else fit_fold(d, train, [z["date"] for z in test], mname, with_rain)
                for z in test:
                    s = -d.f.hand_m_min.to_numpy() if model is None else model.predict_proba(d.X_all(z["date"], with_rain))[:, 1]
                    if not np.isfinite(s).all():
                        continue
                    p.append(pct(s, z["idx"], rz[z["prec"]]))
            out[f"{fs}/{mname}"] = summarise(p)
            log(f"event-held-out {fs}/{mname}: top10 hits {out[f'{fs}/{mname}']['hit@top10%']['hits']}/{len(p)}")
    return out


def spatial(d, rz, rzf, exclude_m=1000.0):
    out = {}
    for mname in ("logreg", "gboost", "hand_rule"):
        pa, pf = [], []
        for i, z in enumerate(d.zones):
            if mname == "hand_rule":
                s = -d.f.hand_m_min.to_numpy()
            else:
                train = [t for t in d.zones if np.hypot(d.xy[t["id"]][0] - d.xy[z["id"]][0], d.xy[t["id"]][1] - d.xy[z["id"]][1]) > exclude_m]
                prow = np.concatenate([t["idx"] for t in train])
                pw = np.concatenate([np.full(len(t["idx"]), 1 / len(t["idx"])) for t in train])
                urows, _ = loeo.unlabelled(d.f, d.point_of, d.series, np.random.default_rng(loeo.SEED + 1), loeo.N_UNL)
                X = np.vstack([d.Xs[prow], d.Xs[urows]])
                y = np.r_[np.ones(len(prow)), np.zeros(len(urows))]
                ok = np.isfinite(X).all(axis=1)
                w = pm.balanced_weights(pw[ok[:len(prow)]], int(ok[len(prow):].sum()))
                s = pm.fit(pm.make_models(loeo.SEED)[mname], X[ok], y[ok], w).predict_proba(d.Xs)[:, 1]
            pa.append(pct(s, z["idx"], rz[z["prec"]]))
            pf.append(pct(s, z["idx"], rzf[z["prec"]]))
            if (i + 1) % 10 == 0:
                log(f"spatial {mname}: {i + 1}/{len(d.zones)} records")
        out[mname] = {"vs_random_zones_anywhere": summarise(pa), "vs_random_zones_on_valley_floor": summarise(pf)}
    return out


def main(argv):
    include_bipad = "--bipad" in argv
    d = Data(include_bipad)
    log(f"{len(d.zones)} zones, {len({z['event'] for z in d.zones})} events, {len(d.f)} stretches")
    rng = np.random.default_rng(loeo.SEED)
    rz, rzf = ref_sets(d, rng)
    res = {"zones": len(d.zones), "events": len({z["event"] for z in d.zones}),
           "event_held_out": event_loeo(d, rz), "place_held_out": spatial(d, rz, rzf)}
    name = "loeo_fast_bipad_sensitivity.json" if include_bipad else "loeo_fast_metrics.json"
    json.dump(res, open(loeo.HERE / "results" / name, "w"), indent=1)
    log("done " + name)


if __name__ == "__main__":
    main(sys.argv[1:])
