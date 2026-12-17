"""Avatar image storage and URL helpers.

Seed avatars are bundled PNGs under ``app/static/avatars/<hash>.png``.
User uploads live in ``app/static/uploads/avatars/<uuid>.<ext>`` on a shared
Docker volume so every API replica can serve them. Files are validated by
magic bytes (no SVG/HTML) and written atomically with a random name.
"""
from __future__ import annotations

import math
import os
from pathlib import Path
from uuid import uuid4

from app.config import settings
from app.errors import AppError

STATIC_ROOT = Path(__file__).resolve().parent.parent / "static"
UPLOAD_REL_DIR = "uploads/avatars"
UPLOAD_DIR = STATIC_ROOT / "uploads" / "avatars"


def avatar_url(avatar_type: str, avatar_value: str) -> str | None:
    if avatar_type != "image":
        return None
    if "." in avatar_value:
        return f"/api/static/{UPLOAD_REL_DIR}/{avatar_value}"
    # Bundled seed assets are addressed by their hash without an extension.
    return f"/api/static/avatars/{avatar_value}.png"


def sniff_image_extension(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def save_avatar_bytes(data: bytes) -> str:
    """Validate and persist an uploaded avatar, returning its stored filename."""
    if len(data) > settings.avatar_max_bytes:
        limit_mb = max(1, math.ceil(settings.avatar_max_bytes / (1024 * 1024)))
        raise AppError(413, "FILE_TOO_LARGE", f"图片大小不能超过 {limit_mb}MB")
    ext = sniff_image_extension(data)
    if ext is None:
        raise AppError(400, "VALIDATION", "仅支持 PNG、JPG、WebP 格式的图片")
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid4().hex}.{ext}"
    tmp = UPLOAD_DIR / f".{filename}.tmp"
    tmp.write_bytes(data)
    os.replace(tmp, UPLOAD_DIR / filename)
    return filename


def delete_uploaded_avatar(value: str) -> None:
    """Best-effort removal of a previously uploaded avatar.

    Only files inside the upload directory are touched; bundled seed assets
    (hash names without an extension) are never deleted.
    """
    if not value or "." not in value or Path(value).name != value:
        return
    try:
        (UPLOAD_DIR / value).unlink(missing_ok=True)
    except OSError:
        pass


def clear_uploaded_avatars() -> int:
    """Remove every uploaded avatar (used when the demo dataset is reset)."""
    removed = 0
    if not UPLOAD_DIR.is_dir():
        return 0
    for path in UPLOAD_DIR.iterdir():
        if not path.is_file():
            continue
        try:
            path.unlink()
            removed += 1
        except OSError:
            pass
    return removed
