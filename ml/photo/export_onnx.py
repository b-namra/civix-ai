"""Export best.pt to ONNX and check it gives the same answers as PyTorch.

    python ml/photo/export_onnx.py

Output (outside git): <data>/models/problem_types.onnx and problem_types.json
(class order, which classes were trained, threshold, model version).
"""

import json

import numpy as np
import onnxruntime as ort
import torch
from common import CLASSES, DATA
from torch import nn
from train import SIZE, Photos, build_model, read_manifest

MODEL_VERSION = "problem-types-baseline-0.1"
THRESHOLD = 0.5


class WithSigmoid(nn.Module):
    """Same network, but the output is already a 0-1 probability."""

    def __init__(self, net):
        super().__init__()
        self.net = net

    def forward(self, x):
        return self.net(x).sigmoid()


def main():
    saved = torch.load(DATA / "models" / "best.pt", map_location="cpu")
    net = build_model()
    net.load_state_dict(saved["model"])
    model = WithSigmoid(net).eval()
    out = DATA / "models" / "problem_types.onnx"
    example = torch.randn(2, 3, SIZE, SIZE)
    torch.onnx.export(model, (example,), out, input_names=["photo"], output_names=["probabilities"],
                      dynamic_axes={"photo": {0: "batch"}, "probabilities": {0: "batch"}},
                      opset_version=17, dynamo=False)
    meta = {"model_version": MODEL_VERSION, "classes": CLASSES, "assessed": saved["assessed"],
            "threshold": THRESHOLD, "input_size": SIZE}
    (DATA / "models" / "problem_types.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    # Same real photos through both runtimes: the answers must agree.
    # (Random noise is a poor check: it sits far from any photo and amplifies rounding.)
    rows = read_manifest()["val"][:16]
    batch = torch.stack([Photos(rows, False)[i][0] for i in range(len(rows))])
    with torch.no_grad():
        expected = model(batch).numpy()
    got = ort.InferenceSession(str(out), providers=["CPUExecutionProvider"]).run(None, {"photo": batch.numpy()})[0]
    gap = float(np.abs(expected - got).max())
    print(f"wrote {out} ({out.stat().st_size / 2**20:.1f} MiB); "
          f"largest PyTorch/ONNX difference on {len(rows)} real photos: {gap:.2e}")
    assert gap < 1e-3, "ONNX output differs from PyTorch"

if __name__ == "__main__":
    main()
