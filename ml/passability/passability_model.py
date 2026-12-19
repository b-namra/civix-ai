"""Baseline passability model: positive-unlabelled logistic regression and gradient boosting.

Labels are *reports*, not measured floods. Every row of records.csv is a problem somebody
reported; a road nobody reported is NOT a dry road. So this is a positive-unlabelled problem:
positives are stretches near a matched record (see matching.py), "unlabelled" rows are random
(stretch, rainy-season date) pairs. The model learns where problems get reported given terrain
and rain. Its score is a relative index, not a probability of flooding.
"""
import csv
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

import rain_features as rf

D = Path("D:/civix-passability")
RECORDS = Path(__file__).parents[1] / "records"
VALLEY = (27.55, 27.83, 85.18, 85.57)  # south, north, west, east: the box validate.py uses
LOG_COLS = ["hand_m_min", "hand_m_mean", "upstream_km2_max", "dist_dem_stream_m_min", "dist_osm_waterway_m",
            "depression_m_max", "rain_d0", "rain_d1", "rain_sum3", "rain_sum7", "rain_max7"]
STATIC = ["dem_mean", "slope_deg_mean", "slope_deg_max", "hand_m_min", "hand_m_mean", "upstream_km2_max",
          "depression_m_max", "tpi_300m_mean", "dist_dem_stream_m_min", "dist_osm_waterway_m",
          "highway_rank", "is_bridge"]
RAIN = ["rain_d0", "rain_d1", "rain_sum3", "rain_sum7", "rain_max7"]


def load_stretches():
    f = pd.read_csv(D / "features" / "stretch_features.csv")
    s, n, w, e = VALLEY
    f["in_valley_box"] = f.lat.between(s, n) & f.lon.between(w, e)
    f["complete"] = f[STATIC].notna().all(axis=1)
    return f


def add_rain(frame, series, day, points=None):
    """Rain features of `day` for every row (rows carry their nearest IMERG point index)."""
    cache = {}
    cols = {c: np.full(len(frame), np.nan) for c in RAIN}
    for i, p in enumerate(points):
        if p not in cache:
            cache[p] = rf.features(series[p], day)
        for c in RAIN:
            cols[c][i] = cache[p][c]
    for c in RAIN:
        frame[c] = cols[c]
    return frame


def transform(df, cols):
    x = df[cols].astype("float64").copy()
    for c in cols:
        if c in LOG_COLS:
            x[c] = np.log1p(x[c].clip(lower=0))
    return x.to_numpy()


def make_models(seed=0):
    return {
        "logreg": make_pipeline(StandardScaler(), LogisticRegression(C=0.1, max_iter=1000)),
        "gboost": HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=150,
                                                 min_samples_leaf=40, l2_regularization=1.0, random_state=seed),
    }


def fit(model, X, y, w):
    if isinstance(model, HistGradientBoostingClassifier):
        return model.fit(X, y, sample_weight=w)
    return model.fit(X, y, logisticregression__sample_weight=w)


def balanced_weights(pos_w, n_unl):
    """Positives and unlabelled get equal total weight, so scores sit near 0.5 on average."""
    pos_w = np.asarray(pos_w, float)
    w = np.concatenate([pos_w / pos_w.sum() * n_unl, np.ones(n_unl)])
    return w / w.mean()


def wilson(k, n, z=1.96):
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))
