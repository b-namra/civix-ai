"""The duplicate text matcher: one signal for fusion, never a merge on its own."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.application import fusion
from app.application.fusion import FusionCandidate, FusionDecision, evaluate_fusion
from app.domain.enums import IncidentCategory
from app.duplicates.text_matcher import CharNgramEncoder, TextMatcher, rescale

PAIRS = Path(__file__).resolve().parents[2] / "evaluation/duplicates/pairs_synthetic.jsonl"
NOW = datetime(2026, 12, 22, 8, 0, tzinfo=UTC)


class FakeEncoder:
    """Texts mentioning the same keyword point the same way; others are orthogonal."""

    name = "fake"

    def __init__(self) -> None:
        self.calls = 0

    def encode(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        out = []
        for text in texts:
            t = text.lower()
            out.append([float("pothole" in t or "खाल्डो" in t), float("tree" in t), 0.1])
        return out


class BrokenEncoder:
    name = "broken"

    def encode(self, texts: list[str]) -> list[list[float]]:
        raise OSError("no network to download the model")


@dataclass(frozen=True)
class TextCandidate(FusionCandidate):
    text: str | None = None


def _pair(text_a: str, text_b: str, **report: object) -> tuple[TextCandidate, TextCandidate]:
    a = TextCandidate(
        category=report.pop("category", IncidentCategory.POTHOLE),  # type: ignore[arg-type]
        latitude=27.7,
        longitude=float(report.pop("lon", 85.3)),  # type: ignore[arg-type]
        observed_at=NOW,
        text=text_a,
        **report,  # type: ignore[arg-type]
    )
    b = TextCandidate(
        category=IncidentCategory.POTHOLE,
        latitude=27.7,
        longitude=85.3,
        observed_at=NOW - timedelta(hours=1),
        text=text_b,
    )
    return a, b


def test_text_alone_stays_under_fusions_corroboration_level() -> None:
    assert rescale(0.88, 0.88) == pytest.approx(0.70)
    assert rescale(0.44, 0.88) == pytest.approx(0.35)
    assert rescale(1.0, 0.88) == pytest.approx(0.79)  # never 0.80, which corroborates
    assert rescale(-0.3, 0.88) == 0.0


def test_similar_reports_score_high_in_nepali_and_english_and_photo_counts_too() -> None:
    encoder = FakeEncoder()
    matcher = TextMatcher(encoder, threshold=0.9)
    same, other = _pair("Big pothole near Baneshwor", "बानेश्वरमा ठूलो खाल्डो छ")
    assert matcher.similarity(same, other) == pytest.approx(0.79)
    different = _pair("Big pothole near Baneshwor", "A tree has fallen on the road")
    assert matcher.similarity(*different) < 0.1
    # A photo score is combined with the text score (the mean of the two).
    with_photo = _pair(
        "Big pothole near Baneshwor", "बानेश्वरमा ठूलो खाल्डो छ", embedding_similarity=0.5
    )
    assert matcher.similarity(*with_photo) == pytest.approx((0.79 + 0.5) / 2)
    # Too little text: no text score, so only the photo (or nothing) is left.
    short = _pair("Pothole.", "बानेश्वरमा ठूलो खाल्डो छ", embedding_similarity=0.5)
    assert matcher.similarity(*short) == 0.5
    assert matcher.similarity(*_pair("Pothole.", "Hole")) is None
    calls = encoder.calls
    matcher.similarity(same, other)
    assert encoder.calls == calls  # texts are cached


def test_a_model_that_cant_load_turns_the_signal_off(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING)
    matcher = TextMatcher(encoder_factory=BrokenEncoder, threshold=0.9)
    assert matcher.similarity(*_pair("Big pothole near Baneshwor", "Pothole at Baneshwor")) is None
    assert matcher.similarity(*_pair("Another long report", "Yet another one")) is None
    assert sum("Text matcher off" in r.getMessage() for r in caplog.records) == 1


def test_text_alone_never_merges() -> None:
    fusion.set_matcher(TextMatcher(FakeEncoder(), threshold=0.9))
    try:
        # Identical text, but another category: still a new incident.
        report, incident = _pair(
            "Big pothole near Baneshwor",
            "Big pothole near Baneshwor",
            category=IncidentCategory.ILLEGAL_DUMPING,
        )
        result = evaluate_fusion(report, incident)
        assert result.decision is FusionDecision.NEW_INCIDENT
        assert result.factors["similarity_source"].startswith("matcher:text:fake")
        # Identical text, same category, but 120 m apart for a point problem: a person decides.
        far, near = _pair("Big pothole near Baneshwor", "Big pothole near Baneshwor", lon=85.30122)
        decision = evaluate_fusion(far, near)
        assert decision.decision is FusionDecision.POSSIBLE_MATCH
        assert decision.requires_human_merge
        assert "too_far_to_merge_without_image_evidence" in decision.reasons
        assert decision.factors["corroborated"] is False  # text never stands in for a photo
    finally:
        fusion.set_matcher(None)


def test_it_plugs_in_by_name() -> None:
    try:
        matcher = fusion.load_matcher("app.duplicates.text_matcher:TextMatcher")
        assert matcher is not None and matcher.version.startswith("text:")
    finally:
        fusion.set_matcher(None)


def test_the_pair_set_is_synthetic_and_the_evaluation_runs(tmp_path: Path) -> None:
    from scripts.eval_duplicate_matcher import evaluate, main

    pairs = [json.loads(line) for line in PAIRS.read_text("utf-8").splitlines()]
    assert len(pairs) == 60 and all(p["synthetic"] is True for p in pairs)
    assert sum(p["same"] for p in pairs) == 35
    report = evaluate(pairs, CharNgramEncoder(), 0.5)
    at = report["at_chosen_threshold"]
    assert report["synthetic"] and report["no_score"] == 1
    assert at["tp"] + at["fp"] + at["fn"] + at["tn"] == 60
    assert 0 <= report["best_f1_on_this_set"]["f1"] <= 1
    out = tmp_path / "report.json"
    assert main(["--encoder", "baseline", "--out", str(out)]) == 0
    assert json.loads(out.read_text())["encoder"] == "char-3gram-baseline"
