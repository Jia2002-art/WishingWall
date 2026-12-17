"""Unit tests for the rule-based emotion engine (SPEC §6.1, AC-21)."""
import json
import time
from pathlib import Path

import pytest

from app.emotion import (
    EmotionClassifier,
    EmotionResult,
    RuleBasedEmotionClassifier,
    classify_text,
    get_classifier,
)
from app.seed import SEED_CARDS

SAMPLES_PATH = Path(__file__).parent / "data" / "emotion_samples.json"


def _load_samples() -> list[dict]:
    data = json.loads(SAMPLES_PATH.read_text(encoding="utf-8"))
    return data["samples"]


def test_sample_set_shape_covers_required_categories() -> None:
    samples = _load_samples()
    assert len(samples) >= 20
    labels = {item["label"] for item in samples}
    assert labels == {"positive", "negative", "neutral"}
    tags = {tag for item in samples for tag in item["tags"]}
    assert {"negation", "contrast", "emoji"} <= tags
    # Both "但" and "不过" style turns are represented.
    contrast_texts = [item["text"] for item in samples if "contrast" in item["tags"]]
    assert any("但" in text for text in contrast_texts)
    assert any("不过" in text for text in contrast_texts)


def test_sample_set_accuracy_target_90_percent() -> None:
    clf = RuleBasedEmotionClassifier(threshold=0.5)
    samples = _load_samples()
    misses = []
    for item in samples:
        result = clf.classify(item["text"])
        if result.label != item["label"]:
            misses.append((item["text"], item["label"], result.label, result.score))
    accuracy = (len(samples) - len(misses)) / len(samples)
    # AC-21 target is >= 90% (solidified here; failures would list the misses).
    assert accuracy >= 0.90, f"accuracy={accuracy:.2%} misses={misses}"
    # Current lexicon classifies the whole curated set; keep it strict so
    # regressions are caught early.
    assert accuracy == 1.0, f"misses={misses}"


def test_seed_labels_agree_with_engine() -> None:
    for spec in SEED_CARDS:
        result = classify_text(spec["text"])
        assert result.label == spec["emotion"], (
            f"{spec['author']} {spec['text'][:20]}... predicted {result.label} "
            f"({result.score}) but curated {spec['emotion']}"
        )
        if spec["emotion"] == "neutral":
            assert abs(result.score) <= 0.5
        else:
            assert abs(result.score) > 0.5


def test_negation_flips_and_dampens() -> None:
    assert classify_text("好").label == "positive"
    plain = classify_text("好").score
    negated = classify_text("不好")
    assert negated.label == "negative"
    assert negated.score < 0
    # Polarity flipped AND down-weighted compared with the bare word.
    assert abs(negated.score) < abs(plain)
    # Double negation cancels out (不 + 错 -> positive "不错" is a compound word).
    assert classify_text("不错").label == "positive"
    # Negation inside "特别" must not act as a negator ("别").
    assert classify_text("特别好").label == "positive"
    assert classify_text("不太好").label == "negative"
    assert classify_text("不方便").label == "negative"
    assert classify_text("并不难用").label == "positive"


def test_neutral_compounds_are_masked() -> None:
    # "负责人" is a role, not a positive "负责" evaluation.
    assert classify_text("请各部门负责人于下周一下午提交本季度总结") == EmotionResult(
        "neutral", 0.0
    )
    assert classify_text("这份文件已经请负责人确认过了") == EmotionResult("neutral", 0.0)
    # "说好的" must not count as "好"; the dropout in "缩水" decides.
    assert classify_text("说好的福利又缩水了，大家怨声载道").label == "negative"
    # Other "好" compounds that carry no sentiment.
    assert classify_text("会议室正好在五楼，电梯口右转").label == "neutral"
    assert classify_text("好像下周三要开会，具体时间等通知").label == "neutral"


def test_longest_match_and_negation_boundary() -> None:
    # "热情" must win over the negative substring "热".
    warm = classify_text("服务态度很热情")
    assert warm.label == "positive" and warm.score > 0
    # Negation consumed by "难" must not flip the following "解决" again.
    assert classify_text("这个问题不难解决").label == "positive"
    # Explicit "不X" lexicon entries and contrast still work together.
    assert classify_text("界面做得不错，但用起来实在太卡了").label == "negative"


def test_degree_adverbs_scale_score() -> None:
    base = classify_text("满意").score
    strong = classify_text("非常满意").score
    mild = classify_text("有点满意").score
    assert strong > base > mild > 0
    slow = classify_text("慢").score
    slower = classify_text("非常慢").score
    assert slower < slow < 0
    # Downtoner softens a negative word instead of amplifying it.
    assert classify_text("有点慢").score > slow


def test_contrast_clause_after_marker_dominates() -> None:
    # Positive first clause, strongly negative second clause -> negative.
    r1 = classify_text("食堂菜品很丰富，但味道实在太差了")
    assert r1.label == "negative"
    # Negative first clause, positive second clause -> positive.
    r2 = classify_text("虽然流程有点复杂，但是同事都很热心")
    assert r2.label == "positive"
    # "不但" is not a contrast marker.
    r3 = classify_text("不但环境很好，而且同事也很热心")
    assert r3.label == "positive"


def test_punctuation_tone_amplifies() -> None:
    plain = classify_text("太好了").score
    excited = classify_text("太好了！！！").score
    assert excited > plain > 0
    assert classify_text("不错～").score > classify_text("不错").score
    # Pure symbols / emoji cannot decide sentiment -> neutral, score 0.
    assert classify_text("？？？！！！") == EmotionResult("neutral", 0.0)
    assert classify_text("😀👍❤️") == EmotionResult("neutral", 0.0)
    assert classify_text("   ") == EmotionResult("neutral", 0.0)


def test_threshold_is_configurable() -> None:
    strict = RuleBasedEmotionClassifier(threshold=10.0)
    assert strict.classify("非常好的体验").label == "neutral"
    lenient = RuleBasedEmotionClassifier(threshold=0.1)
    # "有点慢" score ~ -0.6 -> negative under 0.5; "排队" alone ~ -0.4 is neutral
    # by default but becomes negative with a 0.1 threshold.
    mild = classify_text("排队", lenient)
    assert mild.label == "negative"
    assert classify_text("排队").label == "neutral"


def test_protocol_and_pluggable_classifier() -> None:
    engine = get_classifier()
    assert isinstance(engine, EmotionClassifier)

    class ConstantClassifier:
        def classify(self, text: str) -> EmotionResult:
            return EmotionResult("negative", -9.0)

    # A replacement implementation only needs .classify(text); callers unchanged.
    assert isinstance(ConstantClassifier(), EmotionClassifier)
    assert classify_text("非常开心", ConstantClassifier()) == EmotionResult("negative", -9.0)


def test_classification_latency_under_20ms() -> None:
    clf = RuleBasedEmotionClassifier(threshold=0.5)
    text = "这次的新功能非常棒，但流程有点繁琐，希望继续优化细节！！" * 8
    runs = 100
    started = time.perf_counter()
    for _ in range(runs):
        clf.classify(text)
    elapsed_ms = (time.perf_counter() - started) * 1000
    assert elapsed_ms / runs < 20.0
