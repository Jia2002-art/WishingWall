"""Unit tests for the emotion classifiers (SPEC §6.1, AC-21).

The default engine is the packaged char n-gram linear model; the lexicon rule
engine is still tested on its own as the emergency fallback.
"""
import json
import time
from pathlib import Path

import pytest

from app.emotion import (
    EmotionClassifier,
    EmotionResult,
    LinearEmotionClassifier,
    RuleBasedEmotionClassifier,
    classify_text,
    get_classifier,
)
from app.seed import SEED_CARDS, SEED_EMOTION_SCORES

SAMPLES_PATH = Path(__file__).parent / "data" / "emotion_samples.json"
PARITY_PATH = Path(__file__).parent / "data" / "emotion_model_parity.json"


def _load_samples() -> list[dict]:
    data = json.loads(SAMPLES_PATH.read_text(encoding="utf-8"))
    return data["samples"]


@pytest.fixture(scope="module")
def rule() -> RuleBasedEmotionClassifier:
    return RuleBasedEmotionClassifier(threshold=0.5)


@pytest.fixture(scope="module")
def model() -> LinearEmotionClassifier:
    return LinearEmotionClassifier()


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


def test_rule_engine_sample_set_accuracy_target_90_percent(rule: RuleBasedEmotionClassifier) -> None:
    samples = _load_samples()
    misses = []
    for item in samples:
        result = rule.classify(item["text"])
        if result.label != item["label"]:
            misses.append((item["text"], item["label"], result.label, result.score))
    accuracy = (len(samples) - len(misses)) / len(samples)
    # AC-21 target is >= 90% (solidified here; failures would list the misses).
    assert accuracy >= 0.90, f"accuracy={accuracy:.2%} misses={misses}"
    # The lexicon classifies the whole curated set; keep it strict so
    # regressions are caught early.
    assert accuracy == 1.0, f"misses={misses}"


def test_model_fits_curated_sample_set(model: LinearEmotionClassifier) -> None:
    samples = _load_samples()
    misses = [
        (item["text"], item["label"], model.classify(item["text"]).label)
        for item in samples
        if model.classify(item["text"]).label != item["label"]
    ]
    accuracy = (len(samples) - len(misses)) / len(samples)
    # These short curated sentences were part of the model's training mix, so
    # the model must reproduce them (same-distribution regression check only —
    # independent test_v4 accuracy is 75.0% for v5 (v4 was 74.4%),
    # see scripts/emotion/export_model.py).
    assert accuracy == 1.0, f"misses={misses}"


def test_seed_labels_agree_with_rule_engine(rule: RuleBasedEmotionClassifier) -> None:
    for spec in SEED_CARDS:
        result = rule.classify(spec["text"])
        assert result.label == spec["emotion"], (
            f"{spec['author']} {spec['text'][:20]}... predicted {result.label} "
            f"({result.score}) but curated {spec['emotion']}"
        )
        if spec["emotion"] == "neutral":
            assert abs(result.score) <= 0.5
        else:
            assert abs(result.score) > 0.5


def test_seed_cards_cover_all_three_emotions_with_fixed_scores() -> None:
    assert {spec["emotion"] for spec in SEED_CARDS} == {"positive", "neutral", "negative"}
    assert SEED_EMOTION_SCORES == {"positive": 1.0, "neutral": 0.0, "negative": -1.0}
    for spec in SEED_CARDS:
        score = SEED_EMOTION_SCORES[spec["emotion"]]
        if spec["emotion"] == "neutral":
            assert abs(score) <= 0.5
        else:
            assert abs(score) > 0.5
            assert (score > 0) == (spec["emotion"] == "positive")


def test_negation_flips_and_dampens(rule: RuleBasedEmotionClassifier) -> None:
    assert rule.classify("好").label == "positive"
    plain = rule.classify("好").score
    negated = rule.classify("不好")
    assert negated.label == "negative"
    assert negated.score < 0
    # Polarity flipped AND down-weighted compared with the bare word.
    assert abs(negated.score) < abs(plain)
    # Double negation cancels out (不 + 错 -> positive "不错" is a compound word).
    assert rule.classify("不错").label == "positive"
    # Negation inside "特别" must not act as a negator ("别").
    assert rule.classify("特别好").label == "positive"
    assert rule.classify("不太好").label == "negative"
    assert rule.classify("不方便").label == "negative"
    assert rule.classify("并不难用").label == "positive"


def test_neutral_compounds_are_masked(rule: RuleBasedEmotionClassifier) -> None:
    # "负责人" is a role, not a positive "负责" evaluation.
    assert rule.classify("请各部门负责人于下周一下午提交本季度总结") == EmotionResult(
        "neutral", 0.0
    )
    assert rule.classify("这份文件已经请负责人确认过了") == EmotionResult("neutral", 0.0)
    # "说好的" must not count as "好"; the dropout in "缩水" decides.
    assert rule.classify("说好的福利又缩水了，大家怨声载道").label == "negative"
    # Other "好" compounds that carry no sentiment.
    assert rule.classify("会议室正好在五楼，电梯口右转").label == "neutral"
    assert rule.classify("好像下周三要开会，具体时间等通知").label == "neutral"


def test_longest_match_and_negation_boundary(rule: RuleBasedEmotionClassifier) -> None:
    # "热情" must win over the negative substring "热".
    warm = rule.classify("服务态度很热情")
    assert warm.label == "positive" and warm.score > 0
    # Negation consumed by "难" must not flip the following "解决" again.
    assert rule.classify("这个问题不难解决").label == "positive"
    # Explicit "不X" lexicon entries and contrast still work together.
    assert rule.classify("界面做得不错，但用起来实在太卡了").label == "negative"


def test_degree_adverbs_scale_score(rule: RuleBasedEmotionClassifier) -> None:
    base = rule.classify("满意").score
    strong = rule.classify("非常满意").score
    mild = rule.classify("有点满意").score
    assert strong > base > mild > 0
    slow = rule.classify("慢").score
    slower = rule.classify("非常慢").score
    assert slower < slow < 0
    # Downtoner softens a negative word instead of amplifying it.
    assert rule.classify("有点慢").score > slow


def test_contrast_clause_after_marker_dominates(rule: RuleBasedEmotionClassifier) -> None:
    # Positive first clause, strongly negative second clause -> negative.
    r1 = rule.classify("食堂菜品很丰富，但味道实在太差了")
    assert r1.label == "negative"
    # Negative first clause, positive second clause -> positive.
    r2 = rule.classify("虽然流程有点复杂，但是同事都很热心")
    assert r2.label == "positive"
    # "不但" is not a contrast marker.
    r3 = rule.classify("不但环境很好，而且同事也很热心")
    assert r3.label == "positive"


def test_punctuation_tone_amplifies(rule: RuleBasedEmotionClassifier) -> None:
    plain = rule.classify("太好了").score
    excited = rule.classify("太好了！！！").score
    assert excited > plain > 0
    assert rule.classify("不错～").score > rule.classify("不错").score
    # Pure symbols / emoji cannot decide sentiment -> neutral, score 0.
    assert rule.classify("？？？！！！") == EmotionResult("neutral", 0.0)
    assert rule.classify("😀👍❤️") == EmotionResult("neutral", 0.0)
    assert rule.classify("   ") == EmotionResult("neutral", 0.0)


def test_rule_threshold_is_configurable(rule: RuleBasedEmotionClassifier) -> None:
    strict = RuleBasedEmotionClassifier(threshold=10.0)
    assert strict.classify("非常好的体验").label == "neutral"
    lenient = RuleBasedEmotionClassifier(threshold=0.1)
    # "有点慢" score ~ -0.6 -> negative under 0.5; "排队" alone ~ -0.4 is neutral
    # by default but becomes negative with a 0.1 threshold.
    assert lenient.classify("排队").label == "negative"
    assert rule.classify("排队").label == "neutral"


def test_protocol_and_pluggable_classifier() -> None:
    engine = get_classifier()
    assert isinstance(engine, EmotionClassifier)
    assert isinstance(get_classifier("rule"), RuleBasedEmotionClassifier)

    class ConstantClassifier:
        def classify(self, text: str) -> EmotionResult:
            return EmotionResult("negative", -9.0)

    # A replacement implementation only needs .classify(text); callers unchanged.
    assert isinstance(ConstantClassifier(), EmotionClassifier)
    assert classify_text("非常开心", ConstantClassifier()) == EmotionResult("negative", -9.0)


def test_default_engine_is_the_linear_model() -> None:
    engine = get_classifier()
    assert isinstance(engine, LinearEmotionClassifier)
    # Built once and cached; an unknown engine name fails loudly.
    assert get_classifier() is engine
    assert get_classifier("model") is engine
    with pytest.raises(ValueError):
        get_classifier("llm")


def test_model_matches_sklearn_reference(model: LinearEmotionClassifier) -> None:
    data = json.loads(PARITY_PATH.read_text(encoding="utf-8"))
    assert len(data["cases"]) >= 10
    for case in data["cases"]:
        result = model.classify(case["text"])
        assert result.label == case["label"], (case["text"], result)
        probabilities = model.predict_proba(case["text"])
        for label, expected in case["proba"].items():
            assert probabilities[label] == pytest.approx(expected, abs=1e-3), (case["text"], label)
        expected_score = case["proba"]["positive"] - case["proba"]["negative"]
        assert result.score == pytest.approx(expected_score, abs=2e-3), case["text"]


def test_model_handles_empty_and_symbol_only_input(model: LinearEmotionClassifier) -> None:
    # Empty / whitespace content is neutral with a zero score.
    assert model.classify("") == EmotionResult("neutral", 0.0)
    assert model.classify("   ") == EmotionResult("neutral", 0.0)
    # Pure punctuation / emoji never become positive or negative.
    for text in ("？？？！！！", "😀👍❤️"):
        result = model.classify(text)
        assert result.label == "neutral", (text, result)
        assert abs(result.score) <= 0.5


def test_model_score_sign_follows_label_and_is_deterministic(model: LinearEmotionClassifier) -> None:
    for item in _load_samples():
        result = model.classify(item["text"])
        if result.label == "positive":
            assert result.score > 0, (item["text"], result)
        elif result.label == "negative":
            assert result.score < 0, (item["text"], result)
        else:
            assert abs(result.score) <= 0.5, (item["text"], result)
        assert model.classify(item["text"]) == result


def test_rule_classification_latency_under_20ms(rule: RuleBasedEmotionClassifier) -> None:
    text = "这次的新功能非常棒，但流程有点繁琐，希望继续优化细节！！" * 8
    runs = 100
    started = time.perf_counter()
    for _ in range(runs):
        rule.classify(text)
    elapsed_ms = (time.perf_counter() - started) * 1000
    assert elapsed_ms / runs < 20.0


def test_model_classification_latency_under_20ms(model: LinearEmotionClassifier) -> None:
    # Worst case: a full 500-character card (~600 chars here).
    text = "这次的新功能非常棒，但流程有点繁琐，希望继续优化细节！！" * 22
    runs = 100
    started = time.perf_counter()
    for _ in range(runs):
        model.classify(text)
    elapsed_ms = (time.perf_counter() - started) * 1000
    assert elapsed_ms / runs < 20.0


def test_model_fixes_production_corner_cases(model: LinearEmotionClassifier) -> None:
    """Regressions found in production screenshots on 2026-12-17 (v3 misses).

    v3 leaned on a handful of topic/letter fragments ("！" as positive, "i" from
    "nice", "字" from "签字") and mislabelled short OOV inputs.  v4 added 822
    targeted sentences plus a low-coverage fallback; all four must now be right.
    """
    expected = {
        "公司不当人啊！": "negative",  # v3: positive (！+ 公司 outvoted 不/人)
        "公司做个人吧": "negative",  # v3: neutral (positive 公司 cancelled negative 人/个)
        "hi": "neutral",  # v3: positive (single hit "i" from "nice")
        "字" * 800: "neutral",  # v3: negative (single hit "字" from "签字")
    }
    for text, label in expected.items():
        result = model.classify(text)
        assert result.label == label, (text[:20], result)


def test_model_handles_everyday_short_praise_and_complaints(model: LinearEmotionClassifier) -> None:
    """Normal short praise must not be dragged negative by sarcastic-training bias."""
    for text in ("太棒了", "真棒", "好棒", "真厉害", "nice", "给力", "靠谱", "谢谢"):
        assert model.classify(text).label == "positive", (text, model.classify(text))
    for text in ("垃圾", "太差了", "离谱", "服了", "无语"):
        assert model.classify(text).label == "negative", (text, model.classify(text))
    for text in ("测试", "ok", "hello", "666"):
        assert model.classify(text).label == "neutral", (text, model.classify(text))


def test_low_coverage_input_falls_back_to_rule_engine(
    model: LinearEmotionClassifier, rule: RuleBasedEmotionClassifier
) -> None:
    """<3 distinct vocabulary hits => raw fragments are noise, defer to lexicon."""
    from app.emotion.linear import MIN_INFORMATIVE_FEATURES

    oov = "字" * 800
    assert len(model._hit_counts(oov.lower())) < MIN_INFORMATIVE_FEATURES
    assert model.classify(oov) == rule.classify(oov)
    # predict_proba still exposes the raw model distribution (not the fallback).
    assert set(model.predict_proba(oov)) == {"positive", "neutral", "negative"}
