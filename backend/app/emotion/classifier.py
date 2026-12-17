"""Rule-based Chinese emotion classifier (SPEC §6.1).

The classifier is deliberately small, deterministic and network-free so that a
card's emotion is computed in well under 20 ms on the write path.  It follows
five rules:

1. weighted sentiment words from ``lexicon.py`` (longest match wins);
2. negation window: an odd number of negations in the 3 characters before a
   sentiment word flips its polarity and dampens the weight (the window never
   reaches back past the previous sentiment word);
3. degree adverbs in the same window scale the weight (the nearest one wins);
4. exclamation marks / tildes slightly amplify the magnitude of the total;
5. contrast clauses ("但", "不过", "却", ...): the clause after the marker has
   more weight than the clauses before it.

Polarity characters inside ``lexicon.NEUTRAL_COMPOUNDS`` ("负责人", "说好的")
are masked before scoring so they never count as sentiment words.

The public surface is the ``EmotionClassifier`` protocol plus ``classify_text``;
replacing the rules with an ML model / LLM later only requires implementing the
protocol, callers (``card_service``) stay untouched.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable

from app.config import settings

from . import lexicon

EmotionLabel = Literal["positive", "neutral", "negative"]

_SENSE: dict[str, float] = {}
for _word, _weight in lexicon.POSITIVE_WORDS.items():
    _SENSE[_word] = float(_weight)
for _word, _weight in lexicon.NEGATIVE_WORDS.items():
    # Positive entries win if a word was accidentally added to both lists.
    _SENSE.setdefault(_word, -float(_weight))
_MAX_WORD_LEN = max((len(word) for word in _SENSE), default=1)

_NEGATIONS_LONGEST_FIRST = tuple(sorted(lexicon.NEGATIONS, key=len, reverse=True))
_DEGREES_LONGEST_FIRST = tuple(
    sorted(lexicon.DEGREE_ADVERBS.items(), key=lambda item: len(item[0]), reverse=True)
)
# "不但" is not a contrast marker, "非但" neither; negative lookbehind handles it.
# Strings that contain "不/没/别" but are not negations; masked before counting
# so "特别" does not count "别" and "不少" does not flip the following word.
_NON_NEGATING_COMPOUNDS = ("不少", "不错", "不断", "不过", "不仅", "不只", "不但", "不论", "不管")
_NEUTRAL_COMPOUNDS_LONGEST_FIRST = tuple(
    sorted(lexicon.NEUTRAL_COMPOUNDS, key=len, reverse=True)
)
_CONTRAST_RE = re.compile(
    "(?<!不)(?<!非)(" + "|".join(sorted(lexicon.CONTRAST_MARKERS, key=len, reverse=True)) + ")"
)


@dataclass(frozen=True)
class EmotionResult:
    label: EmotionLabel
    score: float


@runtime_checkable
class EmotionClassifier(Protocol):
    """Interface for pluggable emotion classifiers (rules now, model/LLM later)."""

    def classify(self, text: str) -> EmotionResult:  # pragma: no cover - protocol
        ...


def _count_negations(prefix: str) -> int:
    cleaned = prefix
    for token, _ in _DEGREES_LONGEST_FIRST:
        if token in cleaned:
            cleaned = cleaned.replace(token, "\u25a1" * len(token))
    for token in _NON_NEGATING_COMPOUNDS:
        if token in cleaned:
            cleaned = cleaned.replace(token, "\u25a1" * len(token))
    count = 0
    index = 0
    while index < len(cleaned):
        for token in _NEGATIONS_LONGEST_FIRST:
            if cleaned.startswith(token, index):
                count += 1
                index += len(token)
                break
        else:
            index += 1
    return count


def _degree_factor(prefix: str) -> float:
    """Return the multiplier of the degree adverb closest to the sentiment word."""
    factor = 1.0
    best_end = -1
    for token, value in _DEGREES_LONGEST_FIRST:
        start = prefix.rfind(token)
        if start == -1:
            continue
        end = start + len(token)
        if end > best_end:
            best_end = end
            factor = value
    return factor


def _score_clause(clause: str) -> float:
    score = 0.0
    index = 0
    length = len(clause)
    last_match_end = 0
    while index < length:
        matched: tuple[float, int] | None = None
        max_len = min(_MAX_WORD_LEN, length - index)
        for size in range(max_len, 0, -1):
            weight = _SENSE.get(clause[index : index + size])
            if weight is not None:
                matched = (weight, size)
                break
        if matched is None:
            index += 1
            continue
        weight, size = matched
        # The modifier window never reaches back past the previous sentiment
        # word, so a negation already consumed by it ("不难解决") cannot flip
        # the next word twice.
        prefix = clause[max(last_match_end, index - 3) : index]
        value = weight * _degree_factor(prefix)
        if _count_negations(prefix) % 2 == 1:
            value *= -lexicon.NEGATION_DAMPEN
        score += value
        index += size
        last_match_end = index
    return score


def _mask_neutral_compounds(text: str) -> str:
    """Mask polarity characters inside neutral compounds ("负责人", "说好的")."""
    cleaned = text
    for token in _NEUTRAL_COMPOUNDS_LONGEST_FIRST:
        if token in cleaned:
            cleaned = cleaned.replace(token, "\u25a1" * len(token))
    return cleaned


def _split_clauses(text: str) -> list[str]:
    return [part for part in _CONTRAST_RE.split(text) if part and part.strip()]


def _tone_factor(text: str) -> float:
    exclamations = min(text.count("!") + text.count("！"), lexicon.EXCLAMATION_CAP)
    tildes = min(text.count("~") + text.count("～"), lexicon.TILDE_CAP)
    return 1.0 + exclamations * lexicon.EXCLAMATION_STEP + tildes * lexicon.TILDE_STEP


class RuleBasedEmotionClassifier:
    """Lexicon + negation / degree / tone / contrast rules (SPEC §6.1)."""

    def __init__(self, threshold: float | None = None) -> None:
        self.threshold = settings.emotion_threshold if threshold is None else float(threshold)

    def classify(self, text: str) -> EmotionResult:
        # NFKC folds full-width punctuation and compatibility forms; whitespace
        # never carries sentiment.
        normalized = unicodedata.normalize("NFKC", text or "")
        normalized = _mask_neutral_compounds(normalized)
        clauses = _split_clauses(normalized)
        if not clauses:
            return EmotionResult("neutral", 0.0)

        score = 0.0
        last = len(clauses) - 1
        for idx, clause in enumerate(clauses):
            weight = (
                lexicon.PRE_CONTRAST_WEIGHT if idx < last else lexicon.POST_CONTRAST_WEIGHT
            ) if last > 0 else 1.0
            score += _score_clause(clause) * weight
        score *= _tone_factor(normalized)
        score = round(score, 4)

        if score > self.threshold:
            label: EmotionLabel = "positive"
        elif score < -self.threshold:
            label = "negative"
        else:
            label = "neutral"
        return EmotionResult(label, score)


default_classifier = RuleBasedEmotionClassifier()


def get_classifier() -> EmotionClassifier:
    return default_classifier


def classify_text(text: str, classifier: EmotionClassifier | None = None) -> EmotionResult:
    """Classify card plain text; pass a custom classifier to swap the backend."""
    return (classifier or default_classifier).classify(text)
