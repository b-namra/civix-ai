"""The text matcher in the live report pipeline: it reads the new report's text and
the incident's reports' text, shows up in the explanation, and never merges alone."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from app.application import fusion
from app.domain.models import Observation
from app.duplicates.text_matcher import TextMatcher
from tests.integration.conftest import City


class Recorder:
    """Every description points the same way; remembers what it was asked to read."""

    name = "recorder"

    def __init__(self) -> None:
        self.seen: list[str] = []

    def encode(self, texts: list[str]) -> list[list[float]]:
        self.seen.extend(texts)
        return [[1.0, 0.0] for _ in texts]


@pytest.fixture
def recorder() -> Iterator[Recorder]:
    encoder = Recorder()
    fusion.set_matcher(TextMatcher(encoder, threshold=0.9))
    yield encoder
    fusion.set_matcher(None)


async def test_the_pipeline_compares_report_texts_through_the_matcher(
    city: City, recorder: Recorder
) -> None:
    await city.report(0, "FLOOD")
    await city.report(10, "FLOOD")  # 10 m away, same category: the same flood
    [incident] = await city.incidents()
    assert incident.observation_count == 2
    links = await city.links()
    [second] = [link for link in links if link.explanation["outcome"] == "ATTACHED"]
    [candidate] = second.explanation["candidates"]
    assert candidate["factors"]["similarity_source"] == "matcher:text:recorder@0.9"
    assert candidate["factors"]["embedding_similarity"] == pytest.approx(0.79)
    assert "test report" in recorder.seen  # both the new report and the incident's text


async def test_matching_text_alone_does_not_merge_a_far_pothole(
    city: City, recorder: Recorder
) -> None:
    await city.report(0, "POTHOLE")
    await city.report(60, "POTHOLE")  # same text, same category, 60 m apart, no road
    incidents = await city.incidents()
    reports = await city.rows(Observation, Observation.municipality_id == city.municipality_id)
    assert len(reports) == 2
    # Either kept apart or sent to a person; never merged on text.
    links = await city.links()
    decisions = {link.fusion_decision.value for link in links}
    assert "SAME_INCIDENT" not in decisions
    assert len(incidents) == 2
