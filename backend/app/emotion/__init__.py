"""Emotion classification package (SPEC §6.1).

Usage from business code::

    from app.emotion import classify_text
    result = classify_text(card_plain_text)  # EmotionResult(label, score)
"""
from .classifier import (
    EmotionClassifier,
    EmotionLabel,
    EmotionResult,
    RuleBasedEmotionClassifier,
    classify_text,
    default_classifier,
    get_classifier,
)

__all__ = [
    "EmotionClassifier",
    "EmotionLabel",
    "EmotionResult",
    "RuleBasedEmotionClassifier",
    "classify_text",
    "default_classifier",
    "get_classifier",
]
