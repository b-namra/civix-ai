"""The prediction output must satisfy contract.json (needs the exported model)."""

import json
import unittest

import jsonschema
from common import HERE
from predict import default_model_dir, predict, to_contract
from PIL import Image

CONTRACT = json.loads((HERE / "contract.json").read_text(encoding="utf-8"))


class ContractTest(unittest.TestCase):
    META = {"model_version": "t", "classes": ["waterlogging", "road_damage", "garbage", "construction", "fallen_tree"],
            "assessed": [True, True, True, False, False], "threshold": 0.5}

    def test_mapping_matches_contract(self):
        out = to_contract([0.9, 0.1, 0.5, 0.7, 0.7], self.META)
        jsonschema.validate(out, CONTRACT)
        self.assertTrue(out["problem_types"]["waterlogging"]["detected"])
        self.assertFalse(out["problem_types"]["construction"]["assessed"])  # untrained stays unassessed

    def test_real_model_output_matches_contract(self):
        if not (default_model_dir() / "problem_types.onnx").exists():
            self.skipTest("model not exported")
        path = default_model_dir() / "blank.jpg"
        Image.new("RGB", (300, 200), "gray").save(path)
        try:
            jsonschema.validate(predict(path), CONTRACT)
        finally:
            path.unlink()


if __name__ == "__main__":
    unittest.main()
