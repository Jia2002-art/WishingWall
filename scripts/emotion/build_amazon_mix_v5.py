#!/usr/bin/env python3
"""构建 v5 混训用的公开语料切片（可复现）。

来源：SetFit/amazon_reviews_multi_zh 的中文 train 分片（20 万条，五星各 4 万，MIT）。
可用 HuggingFace datasets 重新下载并逐行写成 JSONL::

    from datasets import load_dataset
    ds = load_dataset("SetFit/amazon_reviews_multi_zh", "zh", split="train")
    with open("amazon_train_full.jsonl", "w", encoding="utf-8") as f:
        for row in ds:
            f.write(json.dumps(row, ensure_ascii=False) + "\\n")

过滤口径（与 .tmp_eval/mix_train_eval.py 中 M2 完全一致）：
- 只用 1–2 星(label 0/1) -> negative、4–5 星(label 3/4) -> positive；
  3 星(label 2) 是「物流快但封面褶皱 / 一般般」式褒贬抵消，与本项目「通知/流程/陈述」中性口径冲突，剔除。
- 长度 ≤32 字、汉字数 ≥2（本项目训练/目标场景是短留言）。
- 剔除与三套评测集含 8 字子串重合的样本（防数据泄漏），剔除与训练文本完全重复者。
- 正负各抽与现有职场语料正负同等数量（1945 / 1961），中性全部保留职场语料：
  即「正负来源一半一半、中性不稀释」。

Usage::

    python scripts/emotion/build_amazon_mix_v5.py [--input PATH] [--output PATH]
"""
from __future__ import annotations

import argparse
import json
import random
import re
from collections import Counter
from pathlib import Path

from sklearn.model_selection import train_test_split

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(__file__).resolve().parent / "data"
DEFAULT_INPUT = ROOT / ".tmp_eval" / "datasets" / "amazon_train_full.jsonl"
EVAL_FILES = ("test_v4_360.json", "fresh_holdout_180.json", "blind_300.json")


def load(name: str) -> list[dict]:
    return json.loads((DATA / name).read_text(encoding="utf-8"))["samples"]


def ngrams(text: str, n: int = 8) -> set[str]:
    return {text[i : i + n] for i in range(max(0, len(text) - n + 1))}


def build_pool(source: Path) -> dict[str, list[str]]:
    eval_ngrams: set[str] = set()
    eval_texts: set[str] = set()
    for name in EVAL_FILES:
        for row in load(name):
            eval_texts.add(row["text"])
            eval_ngrams |= ngrams(row["text"])

    pool: dict[str, list[str]] = {"positive": [], "negative": []}
    seen: set[str] = set()
    for line in source.read_text(encoding="utf-8").splitlines():
        if not line:
            continue
        row = json.loads(line)
        label = row["label"]
        if label == 2:
            continue
        text = row["text"].strip()
        if len(text) > 32 or len(re.findall(r"[\u4e00-\u9fff]", text)) < 2:
            continue
        if text in eval_texts or (ngrams(text) & eval_ngrams):
            continue
        if text in seen:
            continue
        seen.add(text)
        pool["negative" if label in (0, 1) else "positive"].append(text)
    return pool


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the v5 Amazon mixed-training slice.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="Amazon zh JSONL (see docstring)")
    parser.add_argument("--output", type=Path, default=DATA / "train_amazon_mix_v5.json")
    args = parser.parse_args()
    if not args.input.exists():
        raise SystemExit(f"input not found: {args.input}")

    work = load("train_all_v3.json") + load("train_extra_v4.json")
    counts_work = Counter(r["label"] for r in work)
    pool = build_pool(args.input)
    if min(len(pool["positive"]), len(pool["negative"])) < max(counts_work["positive"], counts_work["negative"]):
        raise SystemExit("public corpus pool too small after filtering")

    # Reproduce the exact M2 sample from the isolated experiment (M1 draws consume
    # the same RNG first, so the seed sequence stays identical).
    idx, _ = train_test_split(
        range(len(work)), train_size=len(work) // 2,
        stratify=[r["label"] for r in work], random_state=42,
    )
    counts_m1 = Counter(work[i]["label"] for i in idx)
    random.seed(42)
    random.sample(pool["positive"], counts_m1["positive"])
    random.sample(pool["negative"], counts_m1["negative"])
    chosen_pos = random.sample(pool["positive"], counts_work["positive"])
    chosen_neg = random.sample(pool["negative"], counts_work["negative"])

    rows = [{"text": text, "source": "amazon_reviews_multi_zh", "label": "positive"}
            for text in chosen_pos]
    rows += [{"text": text, "source": "amazon_reviews_multi_zh", "label": "negative"}
             for text in chosen_neg]
    args.output.write_text(
        json.dumps({"samples": rows}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print("pool", {k: len(v) for k, v in pool.items()})
    print("wrote", args.output.relative_to(ROOT), len(rows), dict(Counter(r["label"] for r in rows)))


if __name__ == "__main__":
    main()
