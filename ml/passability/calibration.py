"""Reliability of the balanced 'reported vs random' task under leave-one-event-out (static features).

This is NOT calibration against flooding. Positives are held-out record zones, the rest are
random stretches, weighted so both classes count equally. It shows whether a score of 0.8
means "reported" 80% of the time on that balanced task, nothing more.
"""
import json
import sys

import numpy as np
import pandas as pd
from sklearn.metrics import brier_score_loss, roc_auc_score

import loeo
import passability_model as pm

BINS = [0, 0.2, 0.4, 0.6, 0.8, 1.0001]


def main():
    f, series, point_of, ids, vtree, pos = loeo.prepare()
    zones = loeo.zones_for_records(f, ids, vtree, pos)
    events = sorted({z["event"] for z in zones})
    out = {}
    for mname in ("logreg", "gboost"):
        P, Y, W = [], [], []
        for ev in events:
            test = [z for z in zones if z["event"] == ev]
            train = [z for z in zones if z["event"] != ev]
            prow = np.concatenate([z["idx"] for z in train])
            pw = np.concatenate([np.full(len(z["idx"]), 1 / len(z["idx"])) for z in train])
            urows, _ = loeo.unlabelled(f, point_of, series, np.random.default_rng(1), loeo.N_UNL)
            X = pm.transform(pd.concat([f.iloc[prow], f.iloc[urows]]), pm.STATIC)
            y = np.r_[np.ones(len(prow)), np.zeros(len(urows))]
            ok = np.isfinite(X).all(axis=1)
            model = pm.fit(pm.make_models(0)[mname], X[ok], y[ok], pm.balanced_weights(pw[ok[:len(prow)]], int(ok[len(prow):].sum())))
            trow = np.concatenate([z["idx"] for z in test])
            tw = np.concatenate([np.full(len(z["idx"]), 1 / len(z["idx"])) for z in test])
            vrows, _ = loeo.unlabelled(f, point_of, series, np.random.default_rng(2), 3000)
            Xt = pm.transform(pd.concat([f.iloc[trow], f.iloc[vrows]]), pm.STATIC)
            yt = np.r_[np.ones(len(trow)), np.zeros(len(vrows))]
            wt = np.r_[tw / tw.sum() * len(vrows), np.ones(len(vrows))]
            P.append(model.predict_proba(Xt)[:, 1]); Y.append(yt); W.append(wt)
        P, Y, W = map(np.concatenate, (P, Y, W))
        W = W / W.mean()
        rel = []
        for lo, hi in zip(BINS[:-1], BINS[1:]):
            m = (P >= lo) & (P < hi)
            if W[m].sum() > 0:
                rel.append({"bin": f"{lo:.1f}-{min(hi, 1):.1f}", "mean_score": round(float(np.average(P[m], weights=W[m])), 3),
                            "observed_reported_share": round(float(np.average(Y[m], weights=W[m])), 3),
                            "weight_share": round(float(W[m].sum() / W.sum()), 3)})
        out[mname] = {"brier": round(float(brier_score_loss(Y, P, sample_weight=W)), 3),
                      "brier_if_always_0.5": 0.25, "auc": round(float(roc_auc_score(Y, P, sample_weight=W)), 3), "reliability": rel}
        print(mname, out[mname]["brier"], out[mname]["auc"], flush=True)
    json.dump(out, open(loeo.HERE / "results" / "calibration.json", "w"), indent=1)


if __name__ == "__main__":
    sys.exit(main())
