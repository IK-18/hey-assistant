"""Screenshot capture with mss, downscaled to max 1280px width."""

from __future__ import annotations

import base64
import io
import logging
from dataclasses import dataclass

from PIL import Image

logger = logging.getLogger("hey_ik.perception.screen")

MAX_WIDTH = 1280
VISION_MAX_WIDTH = 768


@dataclass
class Screenshot:
    png_bytes: bytes
    width: int
    height: int
    original_width: int
    original_height: int

    def as_base64(self) -> str:
        return base64.b64encode(self.png_bytes).decode("ascii")

    def as_data_url(self, mime: str = "image/png") -> str:
        return f"data:{mime};base64,{self.as_base64()}"


def downscale_image(image: Image.Image, max_width: int = MAX_WIDTH) -> Image.Image:
    if image.width <= max_width:
        return image
    ratio = max_width / float(image.width)
    height = max(1, int(image.height * ratio))
    return image.resize((max_width, height), Image.Resampling.LANCZOS)


def capture_screenshot(max_width: int = MAX_WIDTH, grabber=None, image_format: str = "PNG", jpeg_quality: int = 70) -> Screenshot:
    """Capture the primary monitor. `grabber` is injectable for tests."""
    if grabber is not None:
        raw = grabber()
        image = raw if isinstance(raw, Image.Image) else Image.frombytes("RGB", raw.size, raw.rgb)
    else:
        import mss

        with mss.mss() as sct:
            monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            raw = sct.grab(monitor)
            image = Image.frombytes("RGB", raw.size, raw.rgb)

    original_width, original_height = image.size
    image = downscale_image(image.convert("RGB"), max_width=max_width)
    buffer = io.BytesIO()
    fmt = (image_format or "PNG").upper()
    if fmt == "JPEG":
        image.save(buffer, format="JPEG", quality=jpeg_quality, optimize=True)
    else:
        image.save(buffer, format="PNG", optimize=True)
    png_bytes = buffer.getvalue()
    logger.info("Captured screenshot %sx%s (from %sx%s).", image.width, image.height, original_width, original_height)
    return Screenshot(
        png_bytes=png_bytes,
        width=image.width,
        height=image.height,
        original_width=original_width,
        original_height=original_height,
    )


def capture_vision_screenshot(max_width: int = VISION_MAX_WIDTH, grabber=None) -> Screenshot:
    """One compact JPEG screenshot for free-tier vision models."""
    return capture_screenshot(max_width=max_width, grabber=grabber, image_format="JPEG", jpeg_quality=68)
