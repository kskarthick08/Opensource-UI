"""Image sanitising for uploads (doc 05, 5.6; doc 06 Phase 5): re-encode, strip metadata, downscale.

Re-encoding through Pillow drops EXIF (location, device), embedded profiles and any payload appended to the file.
Animated formats keep only their first frame.
"""
from __future__ import annotations

import io

from PIL import Image, ImageOps

MAX_EDGE = 2048
MAX_PIXELS = 50_000_000  # reject decompression bombs before decoding


class InvalidImage(ValueError):
    """The bytes are not a decodable, reasonably sized image."""


def reencode_image(data: bytes) -> tuple[bytes, str]:
    """Return (clean bytes, mime). PNG when the image has transparency, JPEG otherwise."""
    try:
        with Image.open(io.BytesIO(data)) as probe:
            if probe.width * probe.height > MAX_PIXELS:
                raise InvalidImage("image is too large")
            img = ImageOps.exif_transpose(probe)  # apply the orientation before the EXIF is dropped
            img.load()
    except InvalidImage:
        raise
    except Exception as exc:  # noqa: BLE001 - Pillow raises many types for corrupt input
        raise InvalidImage("not a valid image") from exc

    img.thumbnail((MAX_EDGE, MAX_EDGE))
    has_alpha = img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)
    out = io.BytesIO()
    if has_alpha:
        img.convert("RGBA").save(out, format="PNG", optimize=True)
        return out.getvalue(), "image/png"
    img.convert("RGB").save(out, format="JPEG", quality=88, optimize=True)
    return out.getvalue(), "image/jpeg"
