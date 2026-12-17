"""Char n-gram TF-IDF + multinomial logistic-regression emotion classifier.

The packaged model is a frozen copy of the "v5" model: the 5822-sentence v4
workplace corpus (5000 LLM-authored sentences + 822 supplemental sentences)
plus 3906 short Amazon-zh reviews.  Polarity sources are 50/50 while neutrals
stay entirely workplace-authored, so adding public reviews does not dilute the
"notice / process / statement" neutral class::

    TfidfVectorizer(analyzer="char", ngram_range=(1, 4), min_df=2,
                    sublinear_tf=True, norm="l2")
    + LogisticRegression(C=20, max_iter=3000)

Inference is a stdlib-only reimplementation of scikit-learn's transform +
decision function (no numpy / scikit-learn in the runtime image).  The exported
artifact (``data/emotion_linear_v5.bin.gz``; v4 is kept for rollback) layout::

    b"WWEMO1\\n"
    + one JSON header line (labels, vocab_size, ngram_range, lowercase,
      sublinear_tf, intercept, ...)
    + vocab entries in feature-index order (uint16 LE byte length + UTF-8 token)
    + float32 LE idf[V]
    + float32 LE coef[K][V] (row-major, one row per label)

Keeping preprocessing in sync with scikit-learn matters:

- ``lowercase=True`` -> ``str.lower()``;
- sklearn's char analyzer collapses runs of whitespace (``\\s\\s+``) to " ";
- n-grams are generated with multiplicity, then counted per vocabulary index
  (unknown n-grams are dropped, as ``min_df`` already pruned them);
- ``sublinear_tf`` uses ``1 + ln(tf)``, ``idf`` is the fitted vector, then L2.

``EmotionResult.score`` is ``P(positive) - P(negative)`` in [-1, 1]: the sign
follows the predicted label and a neutral prediction stays close to 0.

Low-coverage guard (added 2026-12-17 after production misses on inputs like
"hi", "字"*800 and "公司做个人吧"): when fewer than 3 *distinct* vocabulary
fragments are hit, the sentence is essentially out-of-vocabulary and the
remaining fragments are topic/letter noise.  ``classify`` then falls back to
the lexicon rule engine (score clipped to [-1, 1]) instead of trusting the
linear model; ``predict_proba`` still exposes the raw model distribution.
"""
from __future__ import annotations

import gzip
import json
import math
import re
import struct
import sys
from array import array
from pathlib import Path

from .classifier import EmotionLabel, EmotionResult, RuleBasedEmotionClassifier

_MAGIC = b"WWEMO1\n"
# Same expression as sklearn's CountVectorizer._white_spaces for analyzer="char".
_WHITESPACE_RUN = re.compile(r"\s\s+")

DEFAULT_MODEL_PATH = Path(__file__).with_name("data") / "emotion_linear_v5.bin.gz"

# Below this many distinct in-vocabulary fragments the linear model has too
# little signal to be trusted; ``classify`` delegates to the lexicon rules.
MIN_INFORMATIVE_FEATURES = 3


def _read_floats(raw: bytes, offset: int, count: int) -> array:
    end = offset + count * 4
    if end > len(raw):
        raise ValueError("truncated emotion model file")
    values = array("f")
    values.frombytes(raw[offset:end])
    if sys.byteorder != "little":
        values.byteswap()
    return values


class LinearEmotionClassifier:
    """Packaged linear emotion model behind the ``EmotionClassifier`` protocol."""

    def __init__(self, model_path: str | Path | None = None) -> None:
        path = Path(model_path) if model_path is not None else DEFAULT_MODEL_PATH
        self.model_path = path
        with gzip.open(path, "rb") as handle:
            raw = handle.read()
        if not raw.startswith(_MAGIC):
            raise ValueError(f"{path} is not a WishingWall emotion model")
        cursor = len(_MAGIC)
        newline = raw.index(b"\n", cursor)
        header = json.loads(raw[cursor:newline].decode("utf-8"))
        cursor = newline + 1

        if header.get("format") != 1:
            raise ValueError(f"unsupported emotion model format: {header.get('format')!r}")
        if not header.get("lowercase") or not header.get("sublinear_tf") or header.get("norm") != "l2":
            raise ValueError("emotion model uses unsupported preprocessing settings")

        labels = tuple(header["labels"])
        vocab_size = int(header["vocab_size"])
        vocab: dict[str, int] = {}
        for index in range(vocab_size):
            if cursor + 2 > len(raw):
                raise ValueError("truncated emotion model file")
            (size,) = struct.unpack_from("<H", raw, cursor)
            cursor += 2
            token = raw[cursor : cursor + size].decode("utf-8")
            cursor += size
            vocab[token] = index

        idf = _read_floats(raw, cursor, vocab_size)
        cursor += vocab_size * 4
        coef = []
        for _ in labels:
            coef.append(_read_floats(raw, cursor, vocab_size))
            cursor += vocab_size * 4
        if cursor != len(raw):
            raise ValueError("trailing bytes after emotion model payload")

        self.labels: tuple[EmotionLabel, ...] = labels
        self._vocab = vocab
        self._idf = idf
        self._coef = tuple(coef)
        self._intercept = tuple(float(value) for value in header["intercept"])
        self._min_n, self._max_n = (int(value) for value in header["ngram_range"])
        self._pos_index = labels.index("positive")
        self._neg_index = labels.index("negative")
        self._fallback: RuleBasedEmotionClassifier | None = None

    def _hit_counts(self, doc: str) -> dict[int, int]:
        counts: dict[int, int] = {}
        vocab_get = self._vocab.get
        length = len(doc)
        for size in range(self._min_n, min(self._max_n, length) + 1):
            for start in range(length - size + 1):
                index = vocab_get(doc[start : start + size])
                if index is not None:
                    counts[index] = counts.get(index, 0) + 1
        return counts

    def _probabilities_from_counts(self, doc: str, counts: dict[int, int]) -> tuple[float, ...]:
        entries: list[tuple[int, float]] = []
        norm_sq = 0.0
        idf = self._idf
        for index, term_freq in counts.items():
            weight = (1.0 + math.log(term_freq)) * idf[index]  # sublinear tf * idf
            entries.append((index, weight))
            norm_sq += weight * weight
        inv_norm = 1.0 / math.sqrt(norm_sq) if norm_sq else 0.0

        logits = []
        for row, bias in zip(self._coef, self._intercept):
            dot = 0.0
            for index, weight in entries:
                dot += row[index] * weight
            logits.append(bias + inv_norm * dot)

        top = max(logits)
        exps = [math.exp(value - top) for value in logits]
        total = sum(exps)
        return tuple(value / total for value in exps)

    def _probabilities(self, text: str) -> tuple[float, ...]:
        text = text or ""
        if not text.strip():
            # Empty content carries no signal: neutral with full confidence.
            return tuple(1.0 if label == "neutral" else 0.0 for label in self.labels)
        doc = _WHITESPACE_RUN.sub(" ", text.lower())
        return self._probabilities_from_counts(doc, self._hit_counts(doc))

    def _rule_fallback(self) -> RuleBasedEmotionClassifier:
        if self._fallback is None:
            self._fallback = RuleBasedEmotionClassifier()
        return self._fallback

    def predict_proba(self, text: str) -> dict[str, float]:
        """Raw model probabilities keyed by label (diagnostics and parity tests).

        Does not apply the low-coverage rule fallback used by ``classify``.
        """
        return dict(zip(self.labels, self._probabilities(text)))

    def classify(self, text: str) -> EmotionResult:
        text = text or ""
        if not text.strip():
            return EmotionResult("neutral", 0.0)
        doc = _WHITESPACE_RUN.sub(" ", text.lower())
        counts = self._hit_counts(doc)
        if len(counts) < MIN_INFORMATIVE_FEATURES:
            # Out-of-vocabulary input: the remaining hits are letter/topic noise
            # (e.g. "i" from "nice").  Let the deterministic lexicon decide.
            ruled = self._rule_fallback().classify(text)
            score = max(-1.0, min(1.0, ruled.score))
            return EmotionResult(ruled.label, score + 0.0)
        probabilities = self._probabilities_from_counts(doc, counts)
        best = max(range(len(probabilities)), key=probabilities.__getitem__)
        score = round(probabilities[self._pos_index] - probabilities[self._neg_index], 4)
        return EmotionResult(self.labels[best], score + 0.0)
