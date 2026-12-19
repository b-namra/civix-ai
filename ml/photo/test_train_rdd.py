"""Focused tests for train_rdd guard and epoch cap. Run: timeout 60 python -m unittest test_train_rdd"""

import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import torch
import train_rdd as t


class FakeModel:
    def __init__(self):
        self.callbacks = {}

    def add_callback(self, name, fn):
        self.callbacks[name] = fn


class GuardTest(unittest.TestCase):
    def trainer(self):
        return types.SimpleNamespace(epoch=3, epochs=19, args=types.SimpleNamespace(time=None))

    def test_low_ram_sets_clean_stop(self):
        model, tr = FakeModel(), self.trainer()
        t.add_ram_guard(model)
        with mock.patch.object(t, "free_gb", return_value=0.5):
            model.callbacks["on_fit_epoch_end"](tr)
        self.assertLess(tr.args.time, 1e-6)  # makes Ultralytics end the loop after saving

    def test_enough_ram_does_not_stop(self):
        model, tr = FakeModel(), self.trainer()
        t.add_ram_guard(model)
        with mock.patch.object(t, "free_gb", return_value=4.0):
            for _ in range(100):
                model.callbacks["on_train_batch_end"](tr)
            model.callbacks["on_fit_epoch_end"](tr)
        self.assertIsNone(tr.args.time)


class CapTest(unittest.TestCase):
    def test_cap_removes_time_limit_and_keeps_backup(self):
        with tempfile.TemporaryDirectory() as d:
            last = Path(d) / "last.pt"
            torch.save({"epoch": 9, "train_args": {"time": 2.5, "epochs": 13}}, last)
            t.cap_epochs(last, 19)
            ckpt = torch.load(last, weights_only=False)
            self.assertIsNone(ckpt["train_args"]["time"])
            self.assertEqual(ckpt["train_args"]["epochs"], 19)
            self.assertTrue((Path(d) / "last_before_epoch_cap.pt").exists())


class RestoreTest(unittest.TestCase):
    def test_stripped_last_is_replaced_by_newest_full_epoch_file(self):
        with tempfile.TemporaryDirectory() as d:
            w = Path(d)
            torch.save({"epoch": -1, "optimizer": None}, w / "last.pt")
            torch.save({"epoch": 9, "optimizer": {"x": 1}}, w / "epoch9.pt")
            torch.save({"epoch": 11, "optimizer": {"x": 1}}, w / "epoch11.pt")  # 11 > 9 numerically
            t.restore_full_checkpoint(w)
            self.assertEqual(torch.load(w / "last.pt", weights_only=False)["epoch"], 11)
            self.assertTrue((w / "last_stripped.pt").exists())


if __name__ == "__main__":
    unittest.main()
