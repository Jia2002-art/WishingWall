"""Char n-gram TF-IDF + multinomial logistic-regression emotion classifier.

The packaged model is a frozen copy of the pilot "v3" model trained on 5000
LLM-authored workplace-feedback sentences::

    TfidfVectorizer(analyzer="char", ngram_range=(1, 4), min_df=2,
                    sublinear_tf=True, norm="l2")
    + LogisticRegression(C=10, max_iter=3000)

Inference is a stdlib-only reimplementation of scikit-learn's transform +
decision function (no numpy / scikit-learn in the runtime image).  The exported
artifact (``data/emotion_linear_v3.bin.gz``) layout::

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

from .classifier import EmotionLabel, EmotionResult

_MAGIC = b"WWEMO1\n"
# Same expression as sklearn's CountVectorizer._white_spaces for analyzer="char".
_WHITESPACE_RUN = re.compile(r"\s\s+")

DEFAULT_MODEL_PATH = Path(__file__).with_name("data") / "emotion_linear_v3.bin.gz"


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

    def _probabilities(self, text: str) -> tuple[float, ...]:
        text = text or ""
        if not text.strip():
            # Empty content carries no signal: neutral with full confidence.
            return tuple(1.0 if label == "neutral" else 0.0 for label in self.labels)

        doc = _WHITESPACE_RUN.sub(" ", text.lower())
        counts: dict[int, int] = {}
        vocab_get = self._vocab.get
        length = len(doc)
        for size in range(self._min_n, min(self._max_n, length) + 1):
            for start in range(length - size + 1):
                index = vocab_get(doc[start : start + size])
                if index is not None:
                    counts[index] = counts.get(index, 0) + 1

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

    def predict_proba(self, text: str) -> dict[str, float]:
        """Class probabilities keyed by label (diagnostics and parity tests)."""
        return dict(zip(self.labels, self._probabilities(text)))

    def classify(self, text: str) -> EmotionResult:
        probabilities = self._probabilities(text)
        best = max(range(len(probabilities)), key=probabilities.__getitem__)
        score = round(probabilities[self._pos_index] - probabilities[self._neg_index], 4)
        return EmotionResult(self.labels[best], score + 0.0)
