"""Focused tests for package_handover.py on a fake data folder. Run: timeout 120 python -m unittest test_package_handover"""

import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import package_handover as ph


def touch(root, name, data=b"x"):
    p = Path(root) / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


class Package(unittest.TestCase):
    def fake(self, root):
        touch(root, "mapillary/images/1.jpg", b"jpg")
        touch(root, "mapillary/images/attribution.csv", b"id,creator\n1,a\n")
        touch(root, "mapillary/metadata.csv")
        touch(root, "mapillary/labelstudio/tasks_claude.json", b"[]")
        touch(root, "runs/yolo/rdd_base/weights/best.pt")
        touch(root, "runs/yolo/rdd_base/weights/last.pt")
        touch(root, "runs/yolo/rdd_base/weights/epoch3.pt")  # per-epoch: must NOT ship
        touch(root, "runs/yolo/rdd_base/results.csv")
        touch(root, "runs/yolo/rdd_base/args.yaml")
        touch(root, "runs/yolo/rdd_base/labels.jpg")  # plots: not shipped
        touch(root, "venv/Scripts/python.exe")
        touch(root, "cache/huggingface/model.bin")
        touch(root, "labelstudio-data/label_studio.sqlite3")
        touch(root, "phone/originals/IMG_1.jpg")  # GPS originals
        touch(root, "rdd_yolo/India_train.txt", b"D:\\x\\raw\\India\\a_00001.jpg\n")
        touch(root, "rdd_yolo/India_val.txt", b"D:\\x\\raw\\India\\a_00050.jpg\n")
        touch(root, "raw/rdd2022/India.zip")

    def names(self, root):
        return {i[0] for i in ph.collect(Path(root))}

    def test_what_is_in_and_out(self):
        with tempfile.TemporaryDirectory() as d:
            self.fake(d)
            n = self.names(d)
        for want in ("mapillary/images/1.jpg", "mapillary/images/attribution.csv", "mapillary/metadata.csv",
                     "mapillary/labelstudio/tasks_claude.json", "runs/yolo/rdd_base/weights/best.pt",
                     "runs/yolo/rdd_base/weights/last.pt", "runs/yolo/rdd_base/results.csv",
                     "runs/yolo/rdd_base/args.yaml", "rdd_split_lists.csv"):
            self.assertIn(want, n)
        for bad in ("runs/yolo/rdd_base/weights/epoch3.pt", "runs/yolo/rdd_base/labels.jpg"):
            self.assertNotIn(bad, n)
        for prefix in ("venv/", "cache/", "labelstudio-data/", "phone/originals/", "raw/", "rdd_yolo/India"):
            self.assertFalse([x for x in n if x.startswith(prefix)], prefix)

    def test_phone_manifest_only_if_present(self):
        with tempfile.TemporaryDirectory() as d:
            self.fake(d)
            self.assertNotIn("phone/phone_manifest.csv", self.names(d))
            touch(d, "phone/phone_manifest.csv", b"file,lat\n")
            self.assertIn("phone/phone_manifest.csv", self.names(d))

    def test_split_list_has_names_not_paths(self):
        with tempfile.TemporaryDirectory() as d:
            self.fake(d)
            text = ph.rdd_split_csv(Path(d)).decode()
        self.assertIn("India,train,a_00001.jpg", text)
        self.assertIn("India,val,a_00050.jpg", text)
        self.assertNotIn("D:", text)

    def test_secret_in_a_text_file_is_found_and_not_printed(self):
        with tempfile.TemporaryDirectory() as d:
            self.fake(d)
            touch(d, "mapillary/labelstudio/log.json", b'{"h": "Authorization: Token abcdef"}')
            touch(d, "mapillary/labelstudio/pat.txt", b"eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkw.abcdefghijklmnop")
            stop, _ = ph.scan_secrets(ph.collect(Path(d)))
        self.assertEqual({a for a, _ in stop}, {"mapillary/labelstudio/log.json", "mapillary/labelstudio/pat.txt"})
        self.assertTrue(all("abcdef" not in kind for _, kind in stop))

    def test_clean_data_passes_scan(self):
        with tempfile.TemporaryDirectory() as d:
            self.fake(d)
            self.assertEqual(ph.scan_secrets(ph.collect(Path(d)))[0], [])

    def test_zip_manifest_checksums_match(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as o:
            self.fake(d)
            zp, digest = ph.build(Path(d), Path(o), ph.collect(Path(d)))
            self.assertEqual(ph.sha256_of(zp), digest)
            with zipfile.ZipFile(zp) as z:
                m = json.loads(z.read("MANIFEST.json"))
                self.assertEqual(m["total_files"], len(m["files"]))
                for f in m["files"]:
                    self.assertEqual(ph.sha256_of(data=z.read(f["path"])), f["sha256"])
                self.assertEqual(z.testzip(), None)
            self.assertTrue((Path(o) / (zp.name + ".sha256")).exists())


if __name__ == "__main__":
    unittest.main()
