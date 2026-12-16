import hashlib

CANVAS_WIDTH = 1820.0
CANVAS_HEIGHT = 1010.0


def rotation_for(card_id: str) -> float:
    """Deterministic sticker tilt in [-4.0, 4.0] derived from the card id."""
    digest = hashlib.sha256(card_id.encode("utf-8")).hexdigest()
    return round((int(digest[:8], 16) % 801 - 400) / 100.0, 2)
