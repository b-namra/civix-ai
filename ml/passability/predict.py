"""Fit the static baseline on all events and write the road-stretch table and contract.json.

Columns: road_stretch_id, risk, confidence, assessed. See contract.json for what they mean.
`risk` is a RELATIVE index (logistic-regression percentile among assessed stretches, 0 = least, 1 = most prone
to a reported road problem), not the probability that the road floods. It ignores today's
rain: it ranks places, not hours. Where there is no basis, assessed is false and risk and
confidence are blank.
"""
import csv
import gzip
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import loeo
import passability_model as pm

HERE = Path(__file__).parent
OUT = Path("D:/civix-passability/output")


def assess_flags(all_f):
    """(assessed, reason) per stretch. A missing feature, a tunnel or a place outside the valley box is no basis."""
    reason = np.full(len(all_f), "", dtype=object)
    reason[~all_f.in_valley_box.to_numpy()] = "outside_valley_box"
    reason[(reason == "") & all_f.is_tunnel.eq(1).to_numpy()] = "tunnel"
    reason[(reason == "") & ~all_f.complete.to_numpy()] = "missing_terrain_feature"
    return reason == "", reason


def percentile_rank(x):
    return pd.Series(x).rank(method="average").to_numpy() / len(x)


def fit_and_score(f, point_of, series, zones, seed=0):
    rng = np.random.default_rng(seed + 1)
    prow = np.concatenate([z["idx"] for z in zones])
    pw = np.concatenate([np.full(len(z["idx"]), 1 / len(z["idx"])) for z in zones])
    urows, udays = loeo.unlabelled(f, point_of, series, rng, loeo.N_UNL)
    dfp = loeo.frame_for(f, point_of, series, prow, [None] * len(prow), False)
    dfu = loeo.frame_for(f, point_of, series, urows, udays, False)
    X = pm.transform(pd.concat([dfp, dfu]), pm.STATIC)
    y = np.r_[np.ones(len(dfp)), np.zeros(len(dfu))]
    ok = np.isfinite(X).all(axis=1)
    w = pm.balanced_weights(pw[ok[:len(dfp)]], int(ok[len(dfp):].sum()))
    Xall = pm.transform(f, pm.STATIC)
    scores = {}
    for name, model in pm.make_models(seed).items():
        pm.fit(model, X[ok], y[ok], w)
        scores[name] = model.predict_proba(Xall)[:, 1]
    return scores, len({z["event"] for z in zones})


def main():
    f, series, point_of, ids, vtree, pos = loeo.prepare()
    zones = loeo.zones_for_records(f, ids, vtree, pos)
    scores, n_events = fit_and_score(f, point_of, series, zones)
    p_lr, p_gb = percentile_rank(scores["logreg"]), percentile_rank(scores["gboost"])
    risk = p_lr  # gradient boosting did not generalise to held-out places (REPORT.md), so it only feeds `confidence`
    agreement = 1 - np.abs(p_lr - p_gb)
    support = min(1.0, n_events / 20)
    conf = agreement * support
    sc = pd.DataFrame({"road_stretch_id": f.stretch_id, "risk": risk, "confidence": conf})

    allf = pm.load_stretches()
    assessed, reason = assess_flags(allf)
    table = pd.DataFrame({"road_stretch_id": allf.stretch_id, "assessed": assessed}).merge(sc, how="left", on="road_stretch_id")
    table.loc[~table.assessed | table.risk.isna(), ["risk", "confidence"]] = np.nan
    table["assessed"] = table.assessed & table.risk.notna()
    table["risk"] = table.risk.round(3)
    table["confidence"] = table.confidence.round(3)
    table = table[["road_stretch_id", "risk", "confidence", "assessed"]]

    OUT.mkdir(parents=True, exist_ok=True)
    table.to_csv(OUT / "road_stretch_risk.csv", index=False)
    (HERE / "output").mkdir(exist_ok=True)
    with gzip.open(HERE / "output" / "road_stretch_risk.csv.gz", "wt", encoding="utf-8", newline="") as g:
        table.to_csv(g, index=False)
    contract(table, reason, n_events, len(zones))
    print(table.assessed.value_counts().to_dict(), "assessed;", pd.Series(reason).value_counts().to_dict())


def contract(table, reason, n_events, n_records):
    reasons = pd.Series(reason).replace("", "none").value_counts().to_dict()
    c = {
        "name": "road_stretch_risk", "version": "0.1.0", "created": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "file": "road_stretch_risk.csv.gz", "rows": int(len(table)),
        "key": "road_stretch_id",
        "columns": {
            "road_stretch_id": {"type": "string", "format": "<osm way id>-<k>",
                                "description": "A run of one OpenStreetMap highway way of at most about 250 m, cut at a node by ml/passability/osm_stretches.py. A stand-in until the routing branch publishes its own ids; the way id inside it is stable, the suffix is not."},
            "risk": {"type": "number|null", "range": [0, 1],
                     "description": "Relative index, NOT a probability. Percentile among assessed stretches of a logistic regression score: 1 means more prone to a REPORTED road problem than every other stretch. It ranks places, ignores current rain, and says nothing about a stretch being safe. Null when assessed is false."},
            "confidence": {"type": "number|null", "range": [0, 1],
                           "description": "Agreement of the logistic regression and gradient boosting percentiles (1 - |difference|) times min(1, events/20). With %d events behind it the cap is %.2f. Not a probability and not a calibrated interval. Null when assessed is false." % (n_events, min(1, n_events / 20))},
            "assessed": {"type": "boolean",
                         "description": "False where there is no basis for a number: stretch outside the valley box, a tunnel, or a missing terrain value. Never read risk from a row with assessed false."},
        },
        "assessed_false_reasons": reasons,
        "meaning_of_labels": "Positives are stretches within 400 m of an area record (60 m of a point record) that has a coordinate. Every record is a problem somebody reported. A stretch with no report is unknown, not dry.",
        "training": {"records_used": int(n_records), "events": int(n_events),
                     "models": ["logistic regression", "histogram gradient boosting"],
                     "features": pm.STATIC,
                     "evaluation": "leave-one-event-out, see results/loeo_metrics.json and REPORT.md"},
        "known_limits": [
            "Only %d records have a coordinate, and they cluster in central Kathmandu, so the index mostly describes low, flat, wide-catchment urban ground." % n_records,
            "No negative examples exist; false alarm rate cannot be measured.",
            "Landslide-prone hill roads (Kanti Lokpath) are not in the training positives because the OSM extract lacks their places.",
            "The Sentinel-1 flood labels attempt for 28 Sep 2024 produced nothing usable and is not included.",
        ],
        "credits": ["Copernicus DEM GLO-30 (c) DLR, Airbus, ESA, EU", "OpenStreetMap contributors, ODbL 1.0",
                    "NASA GPM IMERG via NASA POWER", "DHM Nepal via BIPAD (rain gauge, not used in the table)"],
    }
    (HERE / "output").mkdir(exist_ok=True)
    (HERE / "output" / "contract.json").write_text(json.dumps(c, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
