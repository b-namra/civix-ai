"""Focused tests. Each runs under a hard time limit; none touches the network or D:."""
import threading
import unittest
from datetime import date

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

import matching
import osm_stretches
import passability_model as pm
import predict
import rain_features as rf
import sar_flood
import terrain


def limited(seconds):
    def deco(fn):
        def run(self):
            box = {}

            def target():
                try:
                    fn(self)
                except BaseException as e:  # noqa: BLE001 - re-raised below
                    box["e"] = e

            t = threading.Thread(target=target, daemon=True)
            t.start()
            t.join(seconds)
            if t.is_alive():
                self.fail(f"took more than {seconds} s")
            if "e" in box:
                raise box["e"]
        return run
    return deco


class StretchTest(unittest.TestCase):
    @limited(5)
    def test_long_way_is_cut_at_a_node_near_max_length(self):
        # nodes about 100 m apart along a parallel of latitude
        nodes = {i: (27.7, 85.30 + i * 0.001) for i in range(10)}
        rows = list(osm_stretches.split(1, {"highway": "residential"}, list(range(10)), nodes))
        self.assertTrue(all(r["length_m"] < 330 for r in rows))
        self.assertEqual([r["stretch_id"] for r in rows][:2], ["1-0", "1-1"])
        self.assertAlmostEqual(sum(r["length_m"] for r in rows), 9 * 98.5, delta=15)

    @limited(5)
    def test_way_with_one_known_node_gives_nothing(self):
        self.assertEqual(list(osm_stretches.split(1, {"highway": "service"}, [1, 2], {1: (27.7, 85.3)})), [])


class TerrainTest(unittest.TestCase):
    @limited(5)
    def test_slope_of_a_45_degree_plane(self):
        dem = np.tile(np.arange(20, dtype="float32") * 30.0, (20, 1))  # rises 30 m per 30 m cell in x
        s = terrain.slope_degrees(dem, 30.0, 30.0)
        self.assertAlmostEqual(float(s[10, 10]), 45.0, places=3)

    @limited(5)
    def test_tpi_negative_in_a_hollow(self):
        dem = np.full((21, 21), 100.0, "float32")
        dem[10, 10] = 90.0
        self.assertLess(float(terrain.tpi(dem, 3)[10, 10]), 0)


class RainTest(unittest.TestCase):
    @limited(5)
    def test_missing_day_makes_the_sum_missing_not_smaller(self):
        series = {date(2024, 9, d): 10.0 for d in range(22, 29) if d != 25}
        f = rf.features(series, date(2024, 9, 28))
        self.assertTrue(np.isnan(f["rain_sum7"]))
        self.assertTrue(np.isnan(f["rain_max7"]))
        self.assertEqual(f["rain_d0"], 10.0)

    @limited(5)
    def test_sums(self):
        series = {date(2024, 9, 28) - pd.Timedelta(days=n).to_pytimedelta(): float(n) for n in range(7)}
        f = rf.features(series, date(2024, 9, 28))
        self.assertEqual(f["rain_sum3"], 0 + 1 + 2)
        self.assertEqual(f["rain_sum7"], sum(range(7)))


class MatchTest(unittest.TestCase):
    @limited(10)
    def test_only_coordinated_records_are_matched(self):
        x, y = matching.TO_UTM.transform(85.32, 27.69)
        tree = cKDTree(np.array([[x, y], [x + 30, y], [x + 900, y]]))
        ids = np.array(["a-0", "b-0", "far-0"])
        recs = [
            {"id": "KV-1", "date": "2024-09-28", "location_precision": "area", "longitude": "85.32", "latitude": "27.69"},
            {"id": "KV-2", "date": "2024-09-28", "location_precision": "point", "longitude": "85.32", "latitude": "27.69"},
            {"id": "KV-3", "date": "2024-09-28", "location_precision": "unlocated", "longitude": "", "latitude": ""},
        ]
        rows = matching.match(recs, ids, tree)
        by = {}
        for rid, _, sid, st, _, _ in rows:
            by.setdefault(rid, []).append((sid, st))
        self.assertEqual(sorted(s for s, _ in by["KV-1"]), ["a-0", "b-0"])  # not the stretch 900 m away
        self.assertEqual(by["KV-1"][0][1], "area_only")
        self.assertEqual(by["KV-2"][0][1], "probable")
        self.assertEqual(by["KV-3"], [("", "unmatched")])


class ModelTest(unittest.TestCase):
    @limited(5)
    def test_balanced_weights_give_equal_totals(self):
        w = pm.balanced_weights([1, 0.5, 0.25], 100)
        self.assertAlmostEqual(w[:3].sum(), w[3:].sum(), places=6)

    @limited(5)
    def test_wilson(self):
        lo, hi = pm.wilson(3, 10)
        self.assertTrue(0.1 < lo < 0.3 < hi < 0.65)
        self.assertTrue(all(np.isnan(v) for v in pm.wilson(0, 0)))

    @limited(60)
    def test_both_models_learn_a_clear_signal(self):
        rng = np.random.default_rng(0)
        X = rng.normal(size=(600, 3))
        y = (X[:, 0] > 0.5).astype(float)
        w = np.ones(600)
        for name, model in pm.make_models().items():
            p = pm.fit(model, X, y, w).predict_proba(X)[:, 1]
            self.assertGreater(p[y == 1].mean(), p[y == 0].mean() + 0.3, name)


class OutputTest(unittest.TestCase):
    @limited(5)
    def test_no_basis_means_not_assessed(self):
        f = pd.DataFrame({"in_valley_box": [True, False, True, True], "is_tunnel": [0, 0, 1, 0],
                          "complete": [True, True, True, False]})
        ok, why = predict.assess_flags(f)
        self.assertEqual(list(ok), [True, False, False, False])
        self.assertEqual(list(why), ["", "outside_valley_box", "tunnel", "missing_terrain_feature"])

    @limited(5)
    def test_percentile_rank_is_in_unit_interval(self):
        r = predict.percentile_rank(np.array([5.0, 1.0, 3.0]))
        self.assertEqual(list(r.round(3)), [1.0, 0.333, 0.667])


class SarTest(unittest.TestCase):
    @limited(5)
    def test_flood_needs_a_drop_into_dark_water_on_low_flat_ground(self):
        before = np.array([-8.0, -8.0, -8.0, -25.0, np.nan])
        after = np.array([-20.0, -9.0, -20.0, -26.0, -20.0])
        hand = np.array([2.0, 2.0, 40.0, 2.0, 2.0])
        slope = np.array([1.0, 1.0, 1.0, 1.0, 1.0])
        flagged, valid = sar_flood.flood_mask(before, after, hand, slope)
        self.assertEqual(list(flagged), [True, False, False, False, False])  # 3: permanent water, 4: no data
        self.assertEqual(list(valid), [True, True, True, True, False])


if __name__ == "__main__":
    unittest.main()
