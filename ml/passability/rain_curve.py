"""Reporting-rate curve: how often a day has at least one flood or road-problem report, by rain.

This is NOT a flood probability. A "report day" is a calendar day (Nepal time) with at least one
record in records.csv that is in the valley and marked use_for_training. My search for records
was patchy, so days without a record may have had unreported or unfound problems. Two curves,
biased in opposite directions, are shown side by side:

 A. IMERG daily rain, every rainy-season day (1 Jun to 31 Oct, 2021 to 2026). Denominator includes
    many days nobody searched, so the rate is a floor. Exposure is the larger of the two UTC days that
    overlap the Nepal day (UTC day D covers 05:45 Nepal on D to 05:45 on D+1), as a proxy for a 24 h
    total. IMERG daily has no 3 h window, and a storm split across a UTC midnight is under-counted.
 B. Babarmahal rain gauge (DHM via BIPAD), 3 h and 24 h accumulations as the station reports them,
    daily maximum over the Nepal day. Only the 7 days before each record date were downloaded, so
    non-report days are always the days just before a report: the rate is a ceiling.

Units: millimetres of rain accumulated over the stated window. Intervals: 95% Wilson for bins; the
logistic curve is a cluster bootstrap (by year-month for A, by 8-day block for B), 95% interval.
"""
import csv
import json
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

import passability_model as pm
import rain_features as rf

HERE = Path(__file__).parent
RECORDS = HERE.parents[0] / "records"
BINS_24 = [0, 10, 25, 50, 100, 1e9]
BINS_3 = [0, 5, 15, 30, 1e9]
GRID = np.array([5, 10, 20, 35, 50, 75, 100, 150])


def report_days():
    days = set()
    with open(RECORDS / "records.csv", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            if r["use_for_training"] == "yes" and r["in_valley"] == "yes":
                days.add(date.fromisoformat(r["date"]))
    return days


def imerg_table(reports):
    s = rf.load_series()[(27.7, 85.3)]
    rows = []
    d = date(2021, 6, 1)
    while d <= date(2026, 10, 31):
        if 6 <= d.month <= 10:
            a, b = s.get(d), s.get(d - timedelta(1))
            if a is not None and b is not None:
                rows.append({"day": d, "mm_24h": max(a, b), "report": int(d in reports), "cluster": f"{d.year}-{d.month}"})
        d += timedelta(1)
    return pd.DataFrame(rows)


def gauge_table(reports):
    g = pd.read_csv(RECORDS / "rainfall" / "babarmahal_readings.csv")
    g["day"] = pd.to_datetime(g.day).dt.date
    agg = g.groupby("day").agg(n=("mm_24h", "size"), mm_3h=("mm_3h", "max"), mm_24h=("mm_24h", "max")).reset_index()
    thin = int((agg.n < 12).sum())
    agg = agg[(agg.n >= 12) & agg.mm_3h.notna() & agg.mm_24h.notna()].copy()
    agg["report"] = agg.day.map(lambda d: int(d in reports))
    ordinal = agg.day.map(lambda d: d.toordinal())
    agg["cluster"] = (ordinal // 8).astype(int).astype(str)
    return agg.reset_index(drop=True), thin


def bin_table(df, col, edges):
    out = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (df[col] >= lo) & (df[col] < hi)
        n, k = int(m.sum()), int(df.report[m].sum())
        ci = pm.wilson(k, n) if n else (float("nan"), float("nan"))
        out.append({"window_mm": f"{lo:g}-{hi:g}" if hi < 1e8 else f">={lo:g}", "days": n, "report_days": k,
                    "rate": round(k / n, 3) if n else None, "ci95": [round(ci[0], 3), round(ci[1], 3)]})
    return out


def curve(df, col, seed=0, n_boot=400):
    x = np.log1p(df[col].to_numpy())[:, None]
    y = df.report.to_numpy()
    grid = np.log1p(GRID)[:, None]
    def fit(idx):
        if y[idx].min() == y[idx].max():
            return None
        return LogisticRegression(C=10.0, max_iter=500).fit(x[idx], y[idx]).predict_proba(grid)[:, 1]
    base = fit(np.arange(len(y)))
    clusters = df.cluster.to_numpy()
    keys = sorted(set(clusters))
    by = defaultdict(list)
    for i, c in enumerate(clusters):
        by[c].append(i)
    rng = np.random.default_rng(seed)
    boots = []
    for _ in range(n_boot):
        pick = rng.choice(len(keys), len(keys))
        idx = np.concatenate([by[keys[k]] for k in pick])
        p = fit(idx)
        if p is not None:
            boots.append(p)
    boots = np.array(boots)
    lo, hi = np.percentile(boots, [2.5, 97.5], axis=0)
    return [{"mm": int(g), "rate": round(float(b), 3), "ci95": [round(float(a), 3), round(float(c), 3)]}
            for g, b, a, c in zip(GRID, base, lo, hi)], len(boots)


def main():
    reports = report_days()
    imerg = imerg_table(reports)
    gauge, thin = gauge_table(reports)
    res = {"report_days_total": len(reports),
           "A_imerg_24h_utc": {"days": len(imerg), "report_days": int(imerg.report.sum()), "bins": bin_table(imerg, "mm_24h", BINS_24)},
           "B_gauge_24h": {"days": len(gauge), "report_days": int(gauge.report.sum()), "excluded_thin_days": thin, "bins": bin_table(gauge, "mm_24h", BINS_24)},
           "B_gauge_3h": {"bins": bin_table(gauge, "mm_3h", BINS_3)}}
    for key, df, col in (("A_imerg_24h_utc", imerg, "mm_24h"), ("B_gauge_24h", gauge, "mm_24h"), ("B_gauge_3h", gauge, "mm_3h")):
        c, nb = curve(df, col)
        res[key]["logistic_curve"] = c
        res[key]["bootstrap_samples_used"] = nb
    (HERE / "results").mkdir(exist_ok=True)
    json.dump(res, open(HERE / "results" / "rain_curve.json", "w"), indent=1)
    for k in ("A_imerg_24h_utc", "B_gauge_24h", "B_gauge_3h"):
        print(k, res[k].get("days"), res[k].get("report_days"))
        for b in res[k]["bins"]:
            print("  ", b)
        print("   curve:", [(c["mm"], c["rate"], c["ci95"]) for c in res[k]["logistic_curve"]])


if __name__ == "__main__":
    sys.exit(main())
