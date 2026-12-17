"""Unit tests for rich-text sanitizing and card geometry rules (no services needed)."""
from app.services import card_rules, richtext


def test_sanitize_keeps_whitelisted_formatting() -> None:
    raw = (
        "<b>粗</b><strong>粗2</strong><i>斜</i><em>斜2</em><u>下划线</u>"
        "<s>删除</s><strike>删除2</strike><del>删除3</del>"
        "<ul><li>一</li><li>二</li></ul><ol><li>甲</li></ol>"
    )
    out = richtext.sanitize_html(raw)
    assert out == (
        "<b>粗</b><b>粗2</b><i>斜</i><i>斜2</i><u>下划线</u>"
        "<s>删除</s><s>删除2</s><s>删除3</s>"
        "<ul><li>一</li><li>二</li></ul><ol><li>甲</li></ol>"
    )


def test_sanitize_strips_attributes_and_dangerous_tags() -> None:
    raw = (
        '<b onclick="alert(1)" class="x">hi</b>'
        '<img src=x onerror="alert(1)">'
        '<script>alert("xss")</script>'
        '<style>body{display:none}</style>'
        '<iframe src="https://evil.example"></iframe>'
        '<a href="javascript:alert(1)">link</a>'
    )
    out = richtext.sanitize_html(raw)
    assert out == "<b>hi</b>link"
    assert "script" not in out.lower()
    assert "onclick" not in out
    assert "onerror" not in out
    assert "javascript" not in out


def test_sanitize_escapes_text_and_handles_breaks() -> None:
    raw = "a < b & c > d\n<div>第二段</div><p>第三段</p>"
    out = richtext.sanitize_html(raw)
    assert "&lt;" in out and "&amp;" in out and "&gt;" in out
    assert out.count("<br>") == 2
    assert "<div>" not in out and "<p>" not in out


def test_sanitize_balances_mismatched_tags() -> None:
    out = richtext.sanitize_html("<b><i>text</b></i>")
    assert out == "<b><i>text</i></b>"
    out2 = richtext.sanitize_html("<ul><li>one<li>two</ul>")
    assert out2 == "<ul><li>one</li><li>two</li></ul>"


def test_html_to_text_and_count_chars() -> None:
    html = "<b>你好</b> <i>world</i><ul><li>第一</li><li>第二</li></ul>"
    text = richtext.html_to_text(html)
    assert "你好" in text and "world" in text and "第一" in text and "第二" in text
    assert "<" not in text
    assert richtext.count_chars(" 你 好\n世 界 ") == 4
    assert richtext.count_chars(richtext.html_to_text("<br><b></b>")) == 0


def test_sanitize_empty_and_none() -> None:
    assert richtext.sanitize_html("") == ""
    assert richtext.sanitize_html(None) == ""
    assert richtext.html_to_text(None) == ""


def test_rotation_is_deterministic_and_bounded() -> None:
    values = [card_rules.rotation_for(f"card-{i}") for i in range(50)]
    assert values == [card_rules.rotation_for(f"card-{i}") for i in range(50)]
    assert all(-4.0 <= v <= 4.0 for v in values)
    assert len(set(values)) > 10


def test_estimate_height_matches_design_cards() -> None:
    # 5 lines -> body 204; 4 lines -> body 182 (see Figma frame dumps).
    text_5_lines = "点赞这次新上行的财务审批系统！ 以前报销流程简直是职场黑洞，现在手机上一键提交，进度透明化，平均打款时间缩短了一半。这种能实实在在减少无效内耗的工具升级，建议全公司推广。"
    assert card_rules.estimate_lines(text_5_lines) == 5
    assert card_rules.estimate_card_height(text_5_lines) == 204.0

    text_2_lines = "这段时间 IT 服务台的响应速度明显变快了，报修当天基本都能解决。"
    assert card_rules.estimate_lines(text_2_lines) == 2
    assert card_rules.estimate_card_height(text_2_lines) == 138.0


def test_estimate_height_caps_at_ten_lines() -> None:
    long_text = "字" * 480
    assert card_rules.estimate_lines(long_text) == 10
    assert card_rules.estimate_card_height(long_text) == 94.0 + 220.0


def test_clamp_card_position() -> None:
    x, y = card_rules.clamp_card_position(0, 0, 204.0)
    assert (x, y) == (card_rules.CARD_SAFE_LEFT + card_rules.CARD_WIDTH / 2, 102.0)
    assert x == 234.0  # left edge stays clear of the 72px sidebar + 12px margin
    x, y = card_rules.clamp_card_position(5000, 5000, 204.0)
    assert (x, y) == (1670.0, 908.0)
    x, y = card_rules.clamp_card_position(600.5, 400.25, 204.0)
    assert (x, y) == (600.5, 400.25)
