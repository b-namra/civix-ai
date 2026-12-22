"""The prediction output must satisfy contract.json (needs the exported model)."""

import json
import unittest

import jsonschema
from common import HERE
from predict import default_model_dir, predict, to_contract
from PIL import Image

CONTRACT = json.loads((HERE / "contract.json").read_text(encoding="utf-8"))


class ContractTest(unittest.TestCase):
    META = {"model_version": "t", "classes": ["road_damage", "garbage", "illegal_dumping", "waterlogging", "obstruction"],
            "assessed": [True, True, False, True, False], "threshold": 0.5}
    ALL = {**META, "assessed": [True] * 5}

    def test_mapping_matches_contract(self):
        out = to_contract([0.1, 0.5, 0.9, 0.9, 0.7], self.META)
        jsonschema.validate(out, CONTRACT)
        self.assertEqual(out["contract_version"], "2.0.0")
        self.assertEqual(list(out["problem_types"]), ["road_damage", "garbage", "illegal_dumping", "waterlogging", "obstruction", "other"])
        self.assertTrue(out["problem_types"]["waterlogging"]["detected"])
        self.assertFalse(out["problem_types"]["illegal_dumping"]["assessed"])  # untrained stays unassessed
        self.assertFalse(out["problem_types"]["other"]["assessed"])  # not all five assessed

    def test_other_is_derived_only_when_all_five_assessed(self):
        none = to_contract([0.1, 0.2, 0.05, 0.3, 0.1], self.ALL)
        jsonschema.validate(none, CONTRACT)
        self.assertTrue(none["problem_types"]["other"]["detected"])
        self.assertAlmostEqual(none["problem_types"]["other"]["confidence"], 0.7)
        some = to_contract([0.1, 0.8, 0.05, 0.3, 0.1], self.ALL)
        jsonschema.validate(some, CONTRACT)
        self.assertFalse(some["problem_types"]["other"]["detected"])

    def test_old_baseline_model_still_maps(self):
        old = {"model_version": "old", "classes": ["waterlogging", "road_damage", "garbage", "construction", "fallen_tree"],
               "assessed": [True, True, True, False, False], "threshold": 0.5}
        out = to_contract([0.9, 0.1, 0.5, 0.0, 0.0], old)
        jsonschema.validate(out, CONTRACT)
        self.assertTrue(out["problem_types"]["garbage"]["detected"])
        self.assertFalse(out["problem_types"]["obstruction"]["assessed"])

    def test_real_model_output_matches_contract(self):
        if not (default_model_dir() / "photo_category.onnx").exists():
            self.skipTest("model not exported")
        path = default_model_dir() / "blank.jpg"
        Image.new("RGB", (300, 200), "gray").save(path)
        try:
            jsonschema.validate(predict(path), CONTRACT)
        finally:
            path.unlink()


if __name__ == "__main__":
    unittest.main()
