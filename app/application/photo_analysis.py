"""Plug-in point for photo AI.

To add a model, implement :class:`PhotoAnalyser` and pass it to the report
pipeline. Return ``None`` whenever there is no real model output: the pipeline
then records ``NOT_ANALYSED`` and writes no ``ai_analyses`` row.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from app.application.ai_contract import AIAnalysisResult
from app.domain.core_models import MediaAsset


class PhotoAnalyser(Protocol):
    async def analyse(self, media: Sequence[MediaAsset]) -> AIAnalysisResult | None:
        """Analyse the report's media, or return ``None`` if it cannot."""
        ...


class NoPhotoAnalyser:
    """Default until a validated model exists."""

    async def analyse(self, media: Sequence[MediaAsset]) -> AIAnalysisResult | None:
        return None


__all__ = ["NoPhotoAnalyser", "PhotoAnalyser"]
