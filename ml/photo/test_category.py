"""Focused tests for the category classifier. No download, no real photo: a tiny random DINOv2 stands in.
Run: timeout 300 python -m unittest test_category"""

import csv
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

import category_common as cc
import category_dino as cd


def tiny_backbone():
    import torch
    from transformers import Dinov2Config, Dinov2Model

    torch.manual_seed(0)
    cfg = Dinov2Config(hidden_size=32, num_hidden_layers=1, num_attention_heads=2, intermediate_size=64,
                       image_size=224, patch_size=14)
    return Dinov2Model(cfg).eval()


def make_dataset(root, n_blocks=40, per_block=3, source="phone"):
    """Synthetic photos: garbage = bright red-ish, waterlogging = blue-ish, others grey. Not real data."""
    rng = np.random.default_rng(0)
    rows = []
    for b in range(n_blocks):
        for k in range(per_block):
            kind = (b + k) % 3
            base = [(200, 60, 60), (60, 60, 200), (120, 120, 120)][kind]
            arr = np.clip(np.array(base) + rng.integers(-20, 20, (32, 32, 3)), 0, 255).astype("uint8")
            name = f"b{b}_{k}.jpg"
            Image.fromarray(arr).resize((64, 48)).save(Path(root) / name)
            rows.append((name, ["garbage", "waterlogging", ""][kind], source, f"blk{b}"))
    with open(Path(root) / "labels.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["file", "labels", "source", "block"])
        w.writerows(rows)
    return Path(root) / "labels.csv"


class Scoring(unittest.TestCase):
    def test_parse_labels(self):
        self.assertEqual(cc.parse_labels("garbage|waterlogging"), {"garbage", "waterlogging"})
        self.assertEqual(cc.parse_labels(""), set())
        self.assertEqual(cc.parse_labels("other"), set())
        with self.assertRaises(ValueError):
            cc.parse_labels("potholes")

    def test_per_class_by_hand(self):
        truth = [{"garbage"}, {"garbage"}, set(), {"waterlogging"}]
        pred = [{"garbage"}, set(), {"garbage"}, {"waterlogging"}]
        s = cc.per_class(truth, pred, ["garbage", "waterlogging"])
        self.assertEqual((s["garbage"]["tp"], s["garbage"]["fp"], s["garbage"]["fn"]), (1, 1, 1))
        self.assertAlmostEqual(s["garbage"]["f1"], 0.5)
        self.assertAlmostEqual(s["waterlogging"]["f1"], 1.0)
        self.assertAlmostEqual(cc.macro_f1(truth, pred, ["garbage", "waterlogging"]), 0.75)

    def test_assessable_needs_enough_positives(self):
        truth = [{"garbage"}] * 6 + [{"waterlogging"}] * 2
        self.assertEqual(cc.assessable(truth, ["garbage", "waterlogging"]), ["garbage"])

    def test_threshold_picked_on_given_data_only(self):
        truth = [{"garbage"}, {"garbage"}, set(), set()]
        probs = [{"garbage": 0.9}, {"garbage": 0.7}, {"garbage": 0.4}, {"garbage": 0.1}]
        t = cc.choose_threshold(truth, probs, ["garbage"])
        self.assertTrue(0.4 < t <= 0.7)


class Splits(unittest.TestCase):
    def rows(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            make_dataset(d, **kw)
            rows, problems = cc.read_rows(Path(d) / "labels.csv", None, d)
        self.assertEqual(problems, [])
        return cc.assign_splits(rows)

    def test_split_is_by_block_and_stable(self):
        rows = self.rows()
        by = {}
        for r in rows:
            by.setdefault(r["block"], set()).add(r["split"])
        self.assertTrue(all(len(s) == 1 for s in by.values()))
        self.assertEqual({r["split"] for r in rows}, {"train", "val", "test"})
        self.assertEqual(cc.check_no_leak(rows), ["one source only: the source-only baseline is the guard against learning the source"])

    def test_shared_block_is_a_leak(self):
        rows = self.rows()
        rows[0]["split"], rows[-1]["split"] = "train", "test"
        rows[-1]["block"] = rows[0]["block"]
        with self.assertRaisesRegex(ValueError, "LEAK"):
            cc.check_no_leak(rows)

    def test_shared_source_in_train_and_test_is_a_leak_when_several_sources(self):
        rows = self.rows()
        rows[0]["source"] = "taco"
        with self.assertRaisesRegex(ValueError, "sources in both"):
            cc.check_no_leak(rows)

    def test_photo_without_block_is_reported_not_guessed(self):
        with tempfile.TemporaryDirectory() as d:
            lab = Path(d) / "l.csv"
            lab.write_text("file,labels,source\na.jpg,garbage,phone\n", encoding="utf-8")
            rows, problems = cc.read_rows(lab, None, d)
        self.assertEqual((rows, problems), ([], ["a.jpg"]))


class Pipeline(unittest.TestCase):
    def test_verdict_rejects_a_model_the_baseline_matches(self):
        model = {"macro_f1": 0.7, "macro_f1_ci95_by_block": (0.55, 0.85)}
        self.assertFalse(cd.verdict(model, {"macro_f1": 0.6})["valid"])
        self.assertTrue(cd.verdict(model, {"macro_f1": 0.4})["valid"])
        self.assertFalse(cd.verdict({"macro_f1": None, "macro_f1_ci95_by_block": None}, {"macro_f1": 0.0})["valid"])

    def test_train_then_export_matches_onnx(self):
        import onnxruntime as ort

        class A:
            pass

        with tempfile.TemporaryDirectory() as d:
            lab = make_dataset(d)
            a = A()
            a.labels, a.manifest, a.images, a.name = str(lab), None, d, "t"
            a.backbone, a.out_dir = "tiny", str(Path(d) / "out")
            bb = tiny_backbone()
            res = cd.cmd_train(a, backbone=bb)
            self.assertEqual(res["trained_classes"], ["garbage", "waterlogging"])  # others: < 10 positives
            self.assertIn("road_damage", res["not_trained_assessed_false"])
            self.assertIn("source_only_baseline", res)
            meta, gap = cd.export_onnx(Path(d) / "out" / "category_t_head.npz", res, Path(d) / "out" / "models",
                                       backbone=bb, require_valid=False)
            self.assertEqual(meta["assessed"], [False, True, False, True, False])
            self.assertLess(gap, 1e-3)
            sess = ort.InferenceSession(str(Path(d) / "out" / "models" / "photo_category.onnx"),
                                        providers=["CPUExecutionProvider"])
            out = sess.run(None, {"photo": np.random.rand(3, 3, 224, 224).astype("float32")})[0]
            self.assertEqual(out.shape, (3, 5))
            self.assertTrue((out[:, [0, 2, 4]] == 0).all())  # not trained: always 0
            self.assertTrue(((out >= 0) & (out <= 1)).all())
            sidecar = json.loads((Path(d) / "out" / "models" / "photo_category.json").read_text())
            self.assertEqual(sidecar["classes"], cc.CATEGORIES)

    def test_export_refuses_when_source_only_baseline_matches(self):
        with self.assertRaises(SystemExit):
            cd.export_onnx("unused.npz", {"check": {"valid": False, "reason": "baseline matches"}}, "x")

    def test_empty_split_stops_training(self):
        class A:
            pass

        with tempfile.TemporaryDirectory() as d:
            lab = make_dataset(d, n_blocks=2)
            a = A()
            a.labels, a.manifest, a.images, a.name, a.backbone, a.out_dir = str(lab), None, d, "t", "tiny", d
            with self.assertRaises(SystemExit):
                cd.cmd_train(a, backbone=tiny_backbone())


class ZeroShot(unittest.TestCase):
    def test_evaluate_counts_other_as_nothing_detected(self):
        import category_zeroshot as zs

        rows = [{"labels": {"garbage"}}] * 6 + [{"labels": set()}] * 2
        probs = [{**{c: 0.0 for c in cc.ALL_LABELS}, "garbage": 1.0}] * 5 + [{**{c: 0.0 for c in cc.ALL_LABELS}, "other": 1.0}] * 3
        r = zs.evaluate(rows, probs)
        self.assertEqual(r["per_class"]["garbage"]["tp"], 5)
        self.assertEqual(r["per_class"]["garbage"]["fn"], 1)
        self.assertEqual(r["assessable_classes"], ["garbage"])
        self.assertAlmostEqual(r["top1_hit_rate"], 7 / 8)


if __name__ == "__main__":
    unittest.main()
