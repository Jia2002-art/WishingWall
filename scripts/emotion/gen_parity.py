#!/usr/bin/env python3
"""Generate sklearn reference outputs for the runtime-model parity test.

The parity fixture must only include sentences with at least
``MIN_INFORMATIVE_FEATURES`` distinct in-vocabulary fragments, because shorter
inputs are routed to the lexicon fallback by ``LinearEmotionClassifier.classify``
(their raw probabilities are still checked separately).

Needs scikit-learn / numpy (train-time only).
"""
from __future__ import annotations

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = HERE / "data"
OUT = ROOT / "backend" / "tests" / "data" / "emotion_model_parity.json"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "backend"))

from export_model import build_pipeline, load  # noqa: E402
from app.emotion.linear import LinearEmotionClassifier, MIN_INFORMATIVE_FEATURES  # noqa: E402

TEXTS = [
    "新报销系统太方便了，几分钟就搞定",
    "流程太繁琐了，体验非常糟糕",
    "会议室在五楼",
    "会议室在五楼，茶水间在三楼",
    "这个新系统不难用",
    "说是优化了流程，可我没觉得省了什么步骤",
    "行政这次没让人等太久，报修第二天就上门了",
    "太棒了！！！",
    "？？？！！！",
    "😀👍❤️",
    "楼下的停车位比上个月好找一些",
    "培训资料整理得挺齐全",
    "本周六上午八点到十二点，办公楼停电检修",
    "感谢领导安排的加班餐，冷掉的汉堡格外香",
    "这次团建一点实际内容都没有",
    "谢谢行政同事 辛苦啦",
    "OK  这个 APP 真好用",
    "AB  BA",
    "公司不当人啊！",
    "公司做个人吧",
    "这版界面没有之前那么乱，信息一眼就能看到",
    "新车棚带遮阳棚，夏天停车不挨晒了",
]


def main() -> None:
    train = []
    for name in ("train_all_v3.json", "train_extra_v4.json", "train_amazon_mix_v5.json"):
        train.extend(load(name))
    pipe = build_pipeline().fit([x["text"] for x in train], [x["label"] for x in train])
    runtime = LinearEmotionClassifier()
    if runtime.labels != tuple(str(label) for label in pipe.named_steps["clf"].classes_):
        raise SystemExit("label order mismatch between sklearn and runtime model")

    labels = [str(x) for x in pipe.named_steps["clf"].classes_]
    kept = []
    skipped = []
    for text in TEXTS:
        hits = len(runtime._hit_counts(text.lower()))
        if hits < MIN_INFORMATIVE_FEATURES:
            skipped.append((text, hits))
            continue
        kept.append((text, hits))

    probs = pipe.predict_proba([text for text, _ in kept])
    pred = pipe.predict([text for text, _ in kept])
    cases = []
    for (text, hits), label, row in zip(kept, pred, probs):
        case = {
            "text": text,
            "hits": hits,
            "label": str(label),
            "proba": {labels[i]: round(float(row[i]), 6) for i in range(len(labels))},
        }
        cases.append(case)
        print(f"{str(label):<8} hits={hits:<3}", {labels[i]: round(float(row[i]), 3) for i in range(len(labels))}, repr(text))

    OUT.write_text(
        json.dumps(
            {
                "model": "emotion_linear_v5",
                "note": "reference outputs of the scikit-learn pipeline (float32 export; tolerance 1e-3); "
                "all cases hit >= 3 distinct in-vocabulary fragments",
                "cases": cases,
            },
            ensure_ascii=False,
            indent=1,
        )
        + "\n",
        encoding="utf-8",
    )
    print("kept", len(cases), "skipped", skipped)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
