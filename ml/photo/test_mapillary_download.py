"""Focused tests for mapillary_download and the Label Studio export. Run with a timeout:
    timeout 60 python -m unittest test_mapillary_download
"""

import csv
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import mapillary_download as d
import mapillary_prelabel as p

ROWS = [{"id": str(i), "creator": "c", "creator_id": "1", "captured_at": "2022-07-01T00:00:00Z",
         "license": "CC-BY-SA-4.0 (unverified)", "sequence_id": "s", "lat": "27.7", "lon": "85.3",
         "cell": "1_2", "split": "train"} for i in range(3)]


class DownloadTest(unittest.TestCase):
    def test_resumable_and_attribution_and_no_token_in_output(self):
        token = "MLY|SECRET-TOKEN"
        calls = []

        def get_url(image_id, tok):
            calls.append(image_id)
            self.assertEqual(tok, token)
            return "https://cdn/x/" + image_id

        def get_file(url):
            if url.endswith("/2"):
                raise OSError("boom")
            return b"jpegbytes"

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "images"
            buf = io.StringIO()
            with redirect_stdout(buf):
                saved, skipped, failed = d.download_all(ROWS, token, out, get_url, get_file, pause=0, tries=2)
            self.assertEqual((saved, skipped, failed), (2, 0, ["2"]))
            calls.clear()
            saved, skipped, failed = d.download_all(ROWS[:2], token, out, get_url, get_file, pause=0, tries=2)
            self.assertEqual((saved, skipped), (0, 2))  # nothing fetched twice
            self.assertEqual(calls, [])
            self.assertEqual(d.write_attribution(ROWS, out), 2)
            with (out / "attribution.csv").open(newline="") as f:
                got = list(csv.DictReader(f))
            self.assertEqual({r["image_id"] for r in got}, {"0", "1"})
            self.assertIn("unverified", got[0]["license"])
            self.assertNotIn(token, buf.getvalue() + (out / "attribution.csv").read_text())


class LabelStudioTest(unittest.TestCase):
    def test_box_percent_and_two_labels_only(self):
        r = p.to_result([100, 50, 300, 150], 1000, 500, 3, 0.8)
        v = r["value"]
        self.assertEqual((v["x"], v["y"], v["width"], v["height"]), (10.0, 10.0, 20.0, 20.0))
        self.assertEqual(v["rectanglelabels"], ["pothole"])
        for cls in (0, 1, 2):
            self.assertEqual(p.to_result([0, 0, 10, 10], 100, 100, cls, 0.5)["value"]["rectanglelabels"], ["crack"])
        self.assertEqual(p.CONFIG.count("<Label "), 2)


if __name__ == "__main__":
    unittest.main()
