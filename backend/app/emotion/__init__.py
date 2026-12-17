"""Emotion classification package (SPEC §6.1).

Default engine: the packaged char n-gram linear model
(``LinearEmotionClassifier``, stdlib-only inference from
``data/emotion_linear_v5.bin.gz``; v4 is kept for rollback).  The lexicon rule engine is kept behind
``EMOTION_ENGINE=rule`` as an emergency fallback.

Usage from business code::

    from app.emotion import classify_text
    result = classify_text(card_plain_text)  # EmotionResult(label, score)
"""
from __future__ import annotations

from functools import lru_cache

from .classifier import (
    EmotionClassifier,
    EmotionLabel,
    EmotionResult,
    RuleBasedEmotionClassifier,
)
from .linear import LinearEmotionClassifier

__all__ = [
    "EmotionClassifier",
    "EmotionLabel",
    "EmotionResult",
    "LinearEmotionClassifier",
    "RuleBasedEmotionClassifier",
    "classify_text",
    "get_classifier",
]


@lru_cache(maxsize=4)
def _build_classifier(engine: str) -> EmotionClassifier:
    if engine == "model":
        return LinearEmotionClassifier()
    if engine == "rule":
        return RuleBasedEmotionClassifier()
    raise ValueError(f"unknown emotion engine {engine!r}; expected 'model' or 'rule'")


def get_classifier(engine: str | None = None) -> EmotionClassifier:
    """Return the cached classifier for ``engine`` (default: settings.emotion_engine)."""
    if engine is None:
        from app.config import settings

        engine = settings.emotion_engine
    return _build_classifier((engine or "model").strip().lower())


def classify_text(text: str, classifier: EmotionClassifier | None = None) -> EmotionResult:
    """Classify card plain text; pass a custom classifier to swap the backend."""
    return (classifier or get_classifier()).classify(text)
