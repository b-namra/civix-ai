"""Focused tests for mapillary_fetch (no network, no token). Run with a timeout:
    timeout 60 python -m unittest ml/photo/test_mapillary_fetch.py
"""

import os
import subprocess
import sys
import unittest
from pathlib import Path

import mapillary_fetch as m


class TileTest(unittest.TestCase):
    def test_cells_are_small_and_cover_the_valley(self):
        cells = m.tile()
        for w, s, e, n in cells:
            self.assertLess(e - w, 0.009)
            self.assertLess(n - s, 0.009)
            self.assertLess((e - w) * (n - s), 0.01)
        self.assertAlmostEqual(min(c[0] for c in cells), 85.20)
        self.assertAlmostEqual(max(c[2] for c in cells), 85.55)
        self.assertAlmostEqual(min(c[1] for c in cells), 27.60)
        self.assertAlmostEqual(max(c[3] for c in cells), 27.82)
        self.assertEqual(len({(round(c[0], 6), round(c[1], 6)) for c in cells}), len(cells))


class SplitTest(unittest.TestCase):
    def photo(self, i):
        return {"id": str(i)}

    def test_full_cell_is_split_until_nothing_is_lost(self):
        def fetch(box):  # a fake API: 3 photos per unit of width, limit enforced
            n = int((box[2] - box[0]) / 0.001) * 3
            return [self.photo(f"{box}{i}") for i in range(min(n, m.LIMIT))]

        report = {"splits": 0, "still_full": []}
        old = m.LIMIT
        m.LIMIT = 10
        try:
            found = m.collect(fetch, (0.0, 0.0, 0.009, 0.009), report)
        finally:
            m.LIMIT = old
        self.assertGreater(report["splits"], 0)
        self.assertEqual(report["still_full"], [])
        self.assertGreater(len(found), 0)

    def test_api_give_up_error_also_splits(self):
        calls = []

        def fetch(box):
            calls.append(box)
            if box[2] - box[0] > 0.005:
                raise m.TooDense("code 100")
            return []

        m.collect(fetch, (0.0, 0.0, 0.009, 0.009), {"splits": 0, "still_full": []})
        self.assertEqual(len(calls), 5)


class TokenTest(unittest.TestCase):
    def test_missing_token_stops_with_instructions_and_does_not_leak(self):
        env = {k: v for k, v in os.environ.items() if k != "MAPILLARY_TOKEN"}
        result = subprocess.run([sys.executable, str(Path(m.__file__))], env=env, capture_output=True,
                                text=True, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("MAPILLARY_TOKEN is not set", result.stderr + result.stdout)

    def test_row_has_requested_columns(self):
        row = m.to_row({"id": "1", "captured_at": 1641206630491, "geometry": {"coordinates": [85.3, 27.7]},
                        "sequence": "s", "creator": {"username": "u", "id": "9"}, "is_pano": False})
        for column in ("id", "lat", "lon", "captured_at", "sequence_id", "creator", "license"):
            self.assertIn(column, row)
        self.assertEqual(row["captured_at"], "2022-01-03T10:43:50Z")


if __name__ == "__main__":
    unittest.main()
