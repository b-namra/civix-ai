#!/usr/bin/env python3
"""Offline evaluation of the duplicate text matcher on a labelled pair set.

For each pair it computes the raw cosine similarity of the two texts, then reports
precision, recall and F1 at the chosen threshold (``DUPLICATE_TEXT_THRESHOLD`` or
``--threshold``), the threshold with the best F1 on this set, and a sweep. Pairs too
short to compare get no score and are reported separately (as misses for positives).

    python scripts/eval_duplicate_matcher.py                      # configured model
    python scripts/eval_duplicate_matcher.py --encoder baseline   # character 3-grams
    python scripts/eval_duplicate_matcher.py --model sentence-transformers/LaBSE

The default pair set is SYNTHETIC (evaluation/duplicates/pairs_synthetic.jsonl).
Writes a JSON report with ``--out``.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.duplicates.text_matcher import (  # noqa: E402
    CharNgramEncoder,
    Encoder,
    SentenceModelEncoder,
    TextMatcher,
)
from app.infrastructure.config import settings  # noqa: E402

PAIRS = Path(__file__).resolve().parents[1] / "evaluation/duplicates/pairs_synthetic.jsonl"


@dataclass(frozen=True)
class Scored:
    id: str
    same: bool
    score: float | None
    note: str


def score_pairs(pairs: list[dict[str, Any]], encoder: Encoder) -> list[Scored]:
    if isinstance(encoder, CharNgramEncoder):
        # The baseline's vocabulary is per call, so encode each pair together.
        out = []
        for p in pairs:
            matcher = TextMatcher(_PairEncoder(encoder, p["a"], p["b"]), threshold=0.5)
            out.append(
                Scored(p["id"], p["same"], matcher.text_similarity(p["a"], p["b"]), p["note"])
            )
        return out
    matcher = TextMatcher(encoder, threshold=0.5)
    return [
        Scored(p["id"], p["same"], matcher.text_similarity(p["a"], p["b"]), p.get("note", ""))
        for p in pairs
    ]


class _PairEncoder:
    """Gives the baseline both texts of a pair at once, so they share one vocabulary."""

    def __init__(self, base: CharNgramEncoder, a: str, b: str) -> None:
        self.name = base.name
        from app.duplicates.text_matcher import clean

        texts = [clean(a), clean(b)]
        vectors = base.encode(texts)
        self._vectors = dict(zip(texts, vectors, strict=True))

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vectors[t] for t in texts]


def metrics(scored: list[Scored], threshold: float) -> dict[str, Any]:
    tp = sum(1 for s in scored if s.same and s.score is not None and s.score >= threshold)
    fp = sum(1 for s in scored if not s.same and s.score is not None and s.score >= threshold)
    fn = sum(1 for s in scored if s.same and (s.score is None or s.score < threshold))
    tn = sum(1 for s in scored if not s.same and (s.score is None or s.score < threshold))
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "threshold": round(threshold, 3),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": round(precision, 3),
        "recall": round(recall, 3),
        "f1": round(f1, 3),
    }


def evaluate(pairs: list[dict[str, Any]], encoder: Encoder, threshold: float) -> dict[str, Any]:
    scored = score_pairs(pairs, encoder)
    sweep = [metrics(scored, t / 100) for t in range(30, 100, 2)]
    best = max(sweep, key=lambda m: (m["f1"], m["precision"]))
    mistakes = [
        {
            "id": s.id,
            "same": s.same,
            "score": None if s.score is None else round(s.score, 3),
            "note": s.note,
        }
        for s in scored
        if (s.score is not None and s.score >= threshold) != s.same
    ]
    return {
        "encoder": encoder.name,
        "pairs": len(scored),
        "positives": sum(s.same for s in scored),
        "no_score": sum(s.score is None for s in scored),
        "synthetic": all(p.get("synthetic") for p in pairs),
        "at_chosen_threshold": metrics(scored, threshold),
        "best_f1_on_this_set": best,
        "sweep": sweep,
        "mistakes_at_chosen_threshold": mistakes,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pairs", default=str(PAIRS))
    parser.add_argument("--encoder", choices=["model", "baseline"], default="model")
    parser.add_argument("--model", default=settings.duplicate_text_model)
    parser.add_argument("--threshold", type=float, default=None)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)

    pairs = [json.loads(line) for line in Path(args.pairs).read_text("utf-8").splitlines() if line]
    if args.encoder == "baseline":
        encoder: Encoder = CharNgramEncoder()
        threshold = args.threshold if args.threshold is not None else 0.5
    else:
        encoder = SentenceModelEncoder(args.model)
        threshold = (
            args.threshold if args.threshold is not None else settings.duplicate_text_threshold
        )
    report = evaluate(pairs, encoder, threshold)
    at, best = report["at_chosen_threshold"], report["best_f1_on_this_set"]
    print(
        f"{report['encoder']} on {report['pairs']} pairs "
        f"({report['positives']} same, {report['no_score']} without a score"
        f"{', SYNTHETIC' if report['synthetic'] else ''})\n"
        f"  at threshold {at['threshold']}: precision {at['precision']}, recall "
        f"{at['recall']}, F1 {at['f1']} (tp {at['tp']}, fp {at['fp']}, fn {at['fn']}, "
        f"tn {at['tn']})\n"
        f"  best F1 on this set: {best['f1']} at {best['threshold']} "
        f"(precision {best['precision']}, recall {best['recall']})"
    )
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False), "utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
