#!/usr/bin/env python3
"""Train, verify and export the packaged emotion model.

Runtime inference (``backend/app/emotion/linear.py``) is stdlib-only and reads
``backend/app/emotion/data/emotion_linear_v5.bin.gz``.  This script reproduces
that artifact with scikit-learn (a train-time dependency only; the API image
does not ship scikit-learn / numpy).

v4 = v3 (5000 LLM-authored sentences, C=10) + 822 supplemental sentences
(``train_extra_v4.json``, built by ``build_extra_v4.py``) with C=20.  The
supplement fixes concrete production misclassifications found on 2026-12-17:
normal praise ("太棒了"/"真棒"/"厉害") was labelled negative because v3 only
had sarcastic uses; colloquial complaints ("公司不当人"/"做个人吧"), short
English/placeholder inputs ("hi"/"ok"/"测试") and repeated characters were
uncovered; and "！" had become a strong positive signal (133 pos / 19 neg).

v5 = v4 + 3906 short Amazon-zh reviews (``train_amazon_mix_v5.json``, built by
``build_amazon_mix_v5.py`` from SetFit/amazon_reviews_multi_zh): 1-2 stars ->
negative, 4-5 stars -> positive, 3 stars dropped (its "neutral" is a hedged
pro/con review, not the workplace "notice / process / statement" neutral).
Polarity sources are 50/50, neutrals stay entirely workplace-authored, and
hyperparameters are unchanged (C=20, no sample weights).  The v4 artifact is
kept on disk as a rollback option.

Usage::

    python scripts/emotion/export_model.py            # retrain, export, verify
    python scripts/emotion/export_model.py --check    # verify existing artifact

Data files live next to this script in ``data/``:

- ``train_all_v3.json``   5000 training sentences (LLM-authored, v3 mix)
- ``train_extra_v4.json`` 822 supplemental sentences (v4: normal praise,
  online slang complaints, neutral short/English/placeholder inputs, notices
  with exclamation marks, neutral process descriptions; built by
  ``build_extra_v4.py``)
- ``train_amazon_mix_v5.json`` 3906 short public reviews (1945 pos / 1961 neg,
  built by ``build_amazon_mix_v5.py``)
- ``blind_300.json``      earlier blind set (used to guide v3 data, sanity only)
- ``fresh_holdout_180.json``  held-out set written after v3
- ``test_v4_360.json``    independent hand-written test set (main acceptance)

All labels were authored by an LLM and await human review; see
``.tmp_eval/pilot/PILOT_REPORT.md`` / ``TEST_V4_REPORT.md`` for the full study.
"""
from __future__ import annotations

import argparse
import gzip
import json
import pathlib
import struct
import sys

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

ROOT = pathlib.Path(__file__).resolve().parents[2]
DATA = pathlib.Path(__file__).resolve().parent / "data"
OUT_PATH = ROOT / "backend" / "app" / "emotion" / "data" / "emotion_linear_v5.bin.gz"
MAGIC = b"WWEMO1\n"
sys.path.insert(0, str(ROOT / "backend"))

DATASETS = ("test_v4_360.json", "fresh_holdout_180.json", "blind_300.json")
TRAIN_FILES = ("train_all_v3.json", "train_extra_v4.json", "train_amazon_mix_v5.json")


def load(name: str) -> list[dict]:
    path = DATA / name
    return json.loads(path.read_text(encoding="utf-8"))["samples"]


def build_pipeline() -> Pipeline:
    return Pipeline(
        [
            (
                "tfidf",
                TfidfVectorizer(
                    analyzer="char",
                    ngram_range=(1, 4),
                    min_df=2,
                    sublinear_tf=True,
                    norm="l2",
                ),
            ),
            ("clf", LogisticRegression(C=20.0, max_iter=3000)),
        ]
    )


def export(pipe: Pipeline, out_path: pathlib.Path, train_size: int) -> None:
    vec = pipe.named_steps["tfidf"]
    clf = pipe.named_steps["clf"]
    vocabulary = vec.vocabulary_
    vocab_size = len(vocabulary)
    tokens = [""] * vocab_size
    for token, index in vocabulary.items():
        tokens[index] = token
    if sorted(vocabulary.values()) != list(range(vocab_size)):
        raise SystemExit("unexpected vocabulary index layout")

    header = {
        "format": 1,
        "model": "char_tfidf_logreg_v5",
        "C": 20.0,
        "labels": [str(label) for label in clf.classes_],
        "vocab_size": vocab_size,
        "ngram_range": list(vec.ngram_range),
        "min_df": vec.min_df,
        "lowercase": bool(vec.lowercase),
        "sublinear_tf": bool(vec.sublinear_tf),
        "norm": str(vec.norm),
        "train_size": train_size,
        "train_files": list(TRAIN_FILES),
        "intercept": [float(value) for value in clf.intercept_],
    }

    parts = [MAGIC, json.dumps(header, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), b"\n"]
    for token in tokens:
        encoded = token.encode("utf-8")
        parts.append(struct.pack("<H", len(encoded)))
        parts.append(encoded)
    parts.append(np.asarray(vec.idf_, dtype="<f4").tobytes())
    parts.append(np.asarray(clf.coef_, dtype="<f4").tobytes())
    payload = b"".join(parts)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(gzip.compress(payload, compresslevel=9, mtime=0))


def verify(pipe: Pipeline) -> dict[str, dict]:
    from app.emotion.linear import LinearEmotionClassifier

    runtime = LinearEmotionClassifier(OUT_PATH)
    if runtime.labels != tuple(str(label) for label in pipe.named_steps["clf"].classes_):
        raise SystemExit("label order mismatch between sklearn and runtime model")
    report: dict[str, dict] = {}
    text_key = "text"
    for name in DATASETS:
        rows = load(name)
        texts = [row[text_key] for row in rows]
        expected = [row["label"] for row in rows]
        sk_proba = pipe.predict_proba(texts)
        sk_pred = [str(label) for label in pipe.predict(texts)]
        label_mismatch = 0
        max_diff = 0.0
        correct = 0
        for text, gold, sk_label, probs in zip(texts, expected, sk_pred, sk_proba):
            rt = runtime.predict_proba(text)
            for k, label in enumerate(pipe.named_steps["clf"].classes_):
                diff = abs(rt[str(label)] - float(probs[k]))
                if diff > max_diff:
                    max_diff = diff
            rt_label = runtime.classify(text).label
            if rt_label != sk_label:
                label_mismatch += 1
            if rt_label == gold:
                correct += 1
        report[name] = {
            "n": len(rows),
            "accuracy": round(correct / len(rows), 4),
            "label_mismatch": label_mismatch,
            "max_probability_diff": max_diff,
        }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Train, verify and export the packaged emotion model.")
    parser.add_argument("--check", action="store_true", help="verify the existing artifact without rewriting it")
    args = parser.parse_args()

    train = []
    for name in TRAIN_FILES:
        train.extend(load(name))
    pipe = build_pipeline()
    pipe.fit([row["text"] for row in train], [row["label"] for row in train])

    if args.check:
        if not OUT_PATH.exists():
            raise SystemExit(f"artifact not found: {OUT_PATH}")
    else:
        export(pipe, OUT_PATH, len(train))
        print(f"exported {OUT_PATH.relative_to(ROOT)} ({OUT_PATH.stat().st_size / 1024:.1f} KiB)")

    report = verify(pipe)
    for name, stats in report.items():
        print(
            f"{name:<24} acc={stats['accuracy']:.4f} "
            f"label_mismatch={stats['label_mismatch']} "
            f"max_prob_diff={stats['max_probability_diff']:.2e}"
        )
    test_acc = report["test_v4_360.json"]["accuracy"]
    if test_acc < 0.745:
        raise SystemExit(
            f"unexpected test_v4 accuracy {test_acc:.4f} (expected 0.7500 with sklearn 1.3.2; "
            "v4 was 0.7444, v3 was 0.7500 — v5 mixes public polarity evidence without "
            "diluting the workplace-only neutral class)"
        )
    if any(stats["label_mismatch"] for stats in report.values()):
        raise SystemExit("runtime classifier disagrees with sklearn predictions")
    if max(stats["max_probability_diff"] for stats in report.values()) > 1e-4:
        raise SystemExit("runtime probabilities drift from sklearn")


if __name__ == "__main__":
    main()
