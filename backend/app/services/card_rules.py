import hashlib
import math

CANVAS_WIDTH = 1820.0
CANVAS_HEIGHT = 1010.0

# Sticker geometry (logical px). Kept in sync with frontend/src/lib/canvas.ts.
CARD_WIDTH = 300.0
CARD_PADDING = 24.0
CARD_TEXT_WIDTH = CARD_WIDTH - CARD_PADDING * 2  # 252
CARD_FONT_SIZE = 14.0
CARD_LINE_HEIGHT = 22.0
CARD_FOOTER_HEIGHT = 30.0
CARD_FOOTER_GAP = 16.0
CARD_MAX_LINES = 10
CARD_CHROME_HEIGHT = CARD_PADDING * 2 + CARD_FOOTER_HEIGHT + CARD_FOOTER_GAP  # 94
CARD_UNITS_PER_LINE = CARD_TEXT_WIDTH / CARD_FONT_SIZE  # 18

# Fixed left sidebar inside the logical stage; cards must never sit underneath it.
SIDEBAR_WIDTH = 72.0
# Small breathing room so the rotated edge of a card also clears the sidebar.
CARD_EDGE_MARGIN = 12.0
CARD_SAFE_LEFT = SIDEBAR_WIDTH + CARD_EDGE_MARGIN  # 84


def rotation_for(card_id: str) -> float:
    """Deterministic sticker tilt in [-4.0, 4.0] derived from the card id."""
    digest = hashlib.sha256(card_id.encode("utf-8")).hexdigest()
    return round((int(digest[:8], 16) % 801 - 400) / 100.0, 2)


def visual_units(text: str) -> float:
    """Approximate rendered width in em units: wide glyphs 1.0, others 0.5."""
    units = 0.0
    for ch in text:
        if ch == "\n":
            continue
        units += 1.0 if ord(ch) >= 0x1100 else 0.5
    return units


def estimate_lines(text: str) -> int:
    units = visual_units(text)
    lines = max(1, math.ceil(units / CARD_UNITS_PER_LINE))
    return min(lines, CARD_MAX_LINES)


def estimate_card_height(text: str) -> float:
    """Logical height of the sticker body (clamped to CARD_MAX_LINES)."""
    return CARD_CHROME_HEIGHT + estimate_lines(text) * CARD_LINE_HEIGHT


def clamp_card_position(x: float, y: float, card_height: float) -> tuple[float, float]:
    """Clamp the card center so the whole body stays inside the visible logical canvas."""
    half_w = CARD_WIDTH / 2
    half_h = min(max(card_height, 0.0), CANVAS_HEIGHT) / 2
    return (
        round(min(max(x, CARD_SAFE_LEFT + half_w), CANVAS_WIDTH - half_w), 2),
        round(min(max(y, half_h), CANVAS_HEIGHT - half_h), 2),
    )
