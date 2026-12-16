"""Rich-text sanitizing for card content.

The editor only offers six inline/block formats: bold, italic, underline,
strikethrough, unordered list, ordered list.  The server never trusts the
client: every write goes through :func:`sanitize_html`, which

* keeps only whitelisted tags (mapped to canonical names, attributes dropped),
* drops dangerous container tags together with their content (script/style/...),
* turns ``<div>`` / ``<p>`` boundaries into ``<br>`` so editor paragraphs survive,
* escapes all text nodes.

:func:`html_to_text` produces the plain-text form used for length validation,
``content_text`` storage and (later) emotion classification.
"""
from __future__ import annotations

import re
from html import escape
from html.parser import HTMLParser

MAX_RAW_INPUT = 20000

TAG_ALIASES = {
    "b": "b",
    "strong": "b",
    "i": "i",
    "em": "i",
    "u": "u",
    "s": "s",
    "strike": "s",
    "del": "s",
    "ul": "ul",
    "ol": "ol",
    "li": "li",
    "br": "br",
}
ALLOWED_TAGS = set(TAG_ALIASES)
VOID_TAGS = {"br"}
BLOCK_BREAK_TAGS = {"div", "p"}
DROP_CONTENT_TAGS = {
    "script",
    "style",
    "iframe",
    "object",
    "embed",
    "template",
    "svg",
    "math",
    "noscript",
    "head",
    "title",
    "textarea",
}
# Tags whose closing boundary should act as a whitespace separator in text form.
_TEXT_BREAK_TAGS = {"br", "li", "ul", "ol", "div", "p"}


class _Sanitizer(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.stack: list[str] = []
        self.drop_stack: list[str] = []

    def _ends_with_br(self) -> bool:
        return bool(self.out) and self.out[-1].endswith("<br>")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if self.drop_stack:
            if tag in DROP_CONTENT_TAGS:
                self.drop_stack.append(tag)
            return
        if tag in DROP_CONTENT_TAGS:
            self.drop_stack = [tag]
            return
        if tag in BLOCK_BREAK_TAGS:
            # Only insert a separator when there is previous content; keeps the
            # first paragraph from starting with a stray <br>.
            if self.out and not self._ends_with_br():
                self.out.append("<br>")
            return
        canonical = TAG_ALIASES.get(tag)
        if canonical is None:
            return
        if canonical in VOID_TAGS:
            self.out.append(f"<{canonical}>")
            return
        if canonical == "li" and self.stack and self.stack[-1] == "li":
            # Implicitly close a sibling <li> (browsers do this for <li>a<li>b).
            self.stack.pop()
            self.out.append("</li>")
        self.stack.append(canonical)
        self.out.append(f"<{canonical}>")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if not self.drop_stack and tag == "br":
            self.out.append("<br>")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self.drop_stack:
            if tag in DROP_CONTENT_TAGS and tag in self.drop_stack:
                while self.drop_stack:
                    if self.drop_stack.pop() == tag:
                        break
            return
        canonical = TAG_ALIASES.get(tag)
        if canonical is None or canonical in VOID_TAGS:
            return
        if canonical not in self.stack:
            return
        # Close back to the matching open tag (also covers mis-nested input).
        while self.stack:
            top = self.stack.pop()
            self.out.append(f"</{top}>")
            if top == canonical:
                break

    def handle_data(self, data: str) -> None:
        if self.drop_stack:
            return
        self.out.append(escape(data, quote=False))

    def handle_comment(self, data: str) -> None:
        return

    def handle_decl(self, decl: str) -> None:
        return

    def handle_pi(self, data: str) -> None:
        return

    def unknown_decl(self, data: str) -> None:
        return

    def result(self) -> str:
        while self.stack:
            self.out.append(f"</{self.stack.pop()}>")
        return "".join(self.out)


def sanitize_html(raw: str | None) -> str:
    """Return whitelist-only HTML for ``raw``.  Never raises on bad input."""
    if not raw or not isinstance(raw, str):
        return ""
    if len(raw) > MAX_RAW_INPUT:
        raw = raw[:MAX_RAW_INPUT]
    parser = _Sanitizer()
    try:
        parser.feed(raw)
        parser.close()
    except Exception:  # noqa: BLE001 - defensive: treat malformed input as plain text
        return escape(raw, quote=False)
    return parser.result()


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.drop_stack: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if self.drop_stack:
            if tag in DROP_CONTENT_TAGS:
                self.drop_stack.append(tag)
            return
        if tag in DROP_CONTENT_TAGS:
            self.drop_stack = [tag]
            return
        if tag in _TEXT_BREAK_TAGS:
            self.parts.append(" ")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self.drop_stack and tag.lower() in _TEXT_BREAK_TAGS:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self.drop_stack:
            if tag in DROP_CONTENT_TAGS and tag in self.drop_stack:
                while self.drop_stack:
                    if self.drop_stack.pop() == tag:
                        break
            return
        if tag in _TEXT_BREAK_TAGS:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self.drop_stack:
            self.parts.append(data)


def html_to_text(html: str | None) -> str:
    """Plain text of an HTML fragment with collapsed whitespace."""
    if not html:
        return ""
    extractor = _TextExtractor()
    try:
        extractor.feed(html)
        extractor.close()
    except Exception:  # noqa: BLE001
        return re.sub(r"\s+", " ", html).strip()
    text = "".join(extractor.parts)
    return re.sub(r"\s+", " ", text).strip()


def count_chars(text: str) -> int:
    """Length used for the 1-500 limit: characters excluding all whitespace."""
    return len(re.sub(r"\s+", "", text))
