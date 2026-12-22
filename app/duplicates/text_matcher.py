"""Report-text similarity for duplicate reports, with a multilingual sentence model.

Plug it in with ``DUPLICATE_MATCHER=app.duplicates.text_matcher:TextMatcher``. It
implements ``app.application.fusion.LearnedMatcher``: given a new report and an open
incident, it returns a score from 0 to 1, or None when there is nothing to compare.

* **Text.** The model (``DUPLICATE_TEXT_MODEL``, a sentence-transformers name,
  default ``intfloat/multilingual-e5-small``, which covers Nepali and English) turns
  each description into a vector; the cosine similarity of the two is the text
  signal. The model is downloaded on first use into the usual Hugging Face cache, never
  into git. Without the optional ``sentence-transformers`` package, or if the model
  can't be loaded, the matcher says None and fusion runs on its other signals.
* **Photo.** If fusion already has a photo-similarity score for the pair
  (``embedding_similarity``), the two are combined: the mean when both exist, else
  whichever exists.
* **Scale.** Cosine scores of sentence models crowd near the top, so the raw score is
  mapped: at ``DUPLICATE_TEXT_THRESHOLD`` (chosen with
  ``scripts/eval_duplicate_matcher.py``) it is 0.70, and it rises to at most 0.79 for
  identical text. That always stays **under fusion's 0.80 corroboration level**, so
  similar text raises the fusion score but can never stand in for a matching road or
  photo, or override a merge distance. A photo score, combined with it, can.

It is one weighted signal among category, distance, time and road. It never merges
on its own: fusion's score threshold, category rules and human review still apply.

Text reaches the matcher on ``FusionCandidate.text``: the report pipeline
(``app/services/report_pipeline.py``) fills it with the new report's description and
the incident's three latest report descriptions, only when a matcher is configured.
"""

from __future__ import annotations

import logging
import math
import re
import unicodedata
from collections.abc import Callable, Sequence
from typing import Any, Protocol

from app.infrastructure.config import settings

logger = logging.getLogger(__name__)

#: Fusion treats a similarity at or above this as corroborating evidence (fusion.py).
CORROBORATING = 0.80
#: Text alone never reaches the corroboration level: at the threshold it scores this...
TEXT_AT_THRESHOLD = 0.70
#: ...and at most this, for identical text.
TEXT_MAX = 0.79
#: Texts shorter than this (after cleaning) say too little to compare.
MIN_CHARS = 10


class Encoder(Protocol):
    name: str

    def encode(self, texts: Sequence[str]) -> list[list[float]]: ...


def clean(text: str | None) -> str:
    """Normalise Unicode (Devanagari has composed and decomposed forms) and spaces."""
    if not text:
        return ""
    text = unicodedata.normalize("NFC", text)
    return re.sub(r"\s+", " ", text).strip()


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


def rescale(raw: float, threshold: float) -> float:
    """Map a raw cosine to 0..0.79, with the chosen threshold at 0.70."""
    raw = max(0.0, min(1.0, raw))
    threshold = max(1e-6, min(1 - 1e-6, threshold))
    if raw < threshold:
        return TEXT_AT_THRESHOLD * raw / threshold
    return TEXT_AT_THRESHOLD + (TEXT_MAX - TEXT_AT_THRESHOLD) * (raw - threshold) / (1 - threshold)


class SentenceModelEncoder:
    """A sentence-transformers model loaded by name, downloaded at runtime."""

    def __init__(self, name: str, *, prefix: str | None = None) -> None:
        self.name = name
        # The E5 family expects a "query: " prefix on symmetric tasks.
        self.prefix = prefix if prefix is not None else ("query: " if "e5" in name else "")
        self._model: Any = None

    def _load(self) -> Any:
        if self._model is None:
            import sentence_transformers  # type: ignore[import-not-found,unused-ignore]

            SentenceTransformer = sentence_transformers.SentenceTransformer

            self._model = SentenceTransformer(self.name)
        return self._model

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = self._load().encode(
            [self.prefix + t for t in texts], normalize_embeddings=True, show_progress_bar=False
        )
        return [list(map(float, v)) for v in vectors]


class CharNgramEncoder:
    """A plain baseline: character 3-gram counts. No model, no download.

    Used only by the evaluation script to compare the model against, and in tests.
    """

    name = "char-3gram-baseline"

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        grams = [self._grams(t) for t in texts]
        vocabulary = sorted({g for counts in grams for g in counts})
        index = {g: i for i, g in enumerate(vocabulary)}
        vectors = []
        for counts in grams:
            vector = [0.0] * len(vocabulary)
            for gram, count in counts.items():
                vector[index[gram]] = float(count)
            vectors.append(vector)
        return vectors

    @staticmethod
    def _grams(text: str) -> dict[str, int]:
        text = f"  {clean(text).lower()}  "
        counts: dict[str, int] = {}
        for i in range(len(text) - 2):
            gram = text[i : i + 3]
            counts[gram] = counts.get(gram, 0) + 1
        return counts


class TextMatcher:
    """``LearnedMatcher`` combining report-text similarity with photo similarity."""

    def __init__(
        self,
        encoder: Encoder | None = None,
        *,
        threshold: float | None = None,
        encoder_factory: Callable[[], Encoder] | None = None,
    ) -> None:
        self.threshold = threshold if threshold is not None else settings.duplicate_text_threshold
        self._encoder = encoder
        self._factory = encoder_factory or (
            lambda: SentenceModelEncoder(settings.duplicate_text_model)
        )
        self._failed = False
        self._cache: dict[str, list[float]] = {}

    @property
    def version(self) -> str:
        name = self._encoder.name if self._encoder else settings.duplicate_text_model
        return f"text:{name}@{self.threshold:g}"

    def _vector(self, text: str) -> list[float] | None:
        if text in self._cache:
            return self._cache[text]
        if self._failed:
            return None
        try:
            if self._encoder is None:
                self._encoder = self._factory()
            [vector] = self._encoder.encode([text])
        except Exception as exc:  # missing package, no network for the download, bad model
            self._failed = True
            logger.warning("Text matcher off: the model could not be loaded (%s)", exc)
            return None
        if len(self._cache) > 5000:
            self._cache.clear()
        self._cache[text] = vector
        return vector

    def text_similarity(self, a: str | None, b: str | None) -> float | None:
        """Raw cosine of two descriptions, or None if either says too little."""
        a, b = clean(a), clean(b)
        if len(a) < MIN_CHARS or len(b) < MIN_CHARS:
            return None
        va, vb = self._vector(a), self._vector(b)
        if va is None or vb is None:
            return None
        return cosine(va, vb)

    def similarity(self, report: Any, incident: Any) -> float | None:
        raw = self.text_similarity(getattr(report, "text", None), getattr(incident, "text", None))
        text = None if raw is None else rescale(raw, self.threshold)
        photo = getattr(report, "embedding_similarity", None)
        scores = [s for s in (text, photo) if s is not None]
        if not scores:
            return None
        return sum(scores) / len(scores)
