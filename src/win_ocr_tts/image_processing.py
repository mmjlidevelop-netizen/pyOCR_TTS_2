"""Fast Pillow + NumPy screenshot pre-processing filters for OCR."""

from __future__ import annotations

import numpy as np
from PIL import Image

from .config import ImageFilterSettings


def process_image(image: Image.Image, settings: ImageFilterSettings) -> Image.Image:
    """Apply the configured color filter to a screenshot before OCR.

    Supported modes:
    - ``"none"``: return an RGB copy of the original image unchanged.
    - ``"white_text"``: keep bright, low-saturation pixels (white/near-white text)
      and filter out colored noise/backgrounds. Outputs high-contrast black text on
      a pure white background for optimal Windows OCR accuracy.
    - ``"black_text"``: keep dark, low-saturation pixels (black/near-black text)
      and filter out bright or colored noise/backgrounds. Outputs high-contrast
      black text on a pure white background for optimal Windows OCR accuracy.
    - ``"target_color"``: keep pixels within Euclidean RGB distance of ANY color
      in ``settings.target_colors`` (up to 8 colors) and filter out everything else,
      outputting black text on a pure white background.
    """
    normalized = settings.normalized()
    rgb = image.convert("RGB")

    if normalized.mode == "none":
        return rgb.copy()

    arr = np.asarray(rgb, dtype=np.int32)

    if normalized.mode == "white_text":
        max_c = arr.max(axis=2)
        min_c = arr.min(axis=2)
        chroma = max_c - min_c
        text_mask = (min_c >= normalized.white_min_brightness) & (
            chroma <= normalized.white_max_saturation
        )
    elif normalized.mode == "black_text":
        max_c = arr.max(axis=2)
        min_c = arr.min(axis=2)
        chroma = max_c - min_c
        text_mask = (max_c <= normalized.black_max_brightness) & (
            chroma <= normalized.black_max_saturation
        )
    elif normalized.mode == "target_color":
        text_mask = np.zeros(arr.shape[:2], dtype=bool)
        tol_sq = normalized.color_tolerance ** 2
        for target_rgb in normalized.target_colors:
            target = np.array(target_rgb, dtype=np.int32)
            diff = arr - target
            dist_sq = (diff * diff).sum(axis=2)
            text_mask |= dist_sq <= tol_sq
    else:
        return rgb.copy()

    # Pure white background (255) with crisp black text (0) for Windows OCR.
    out = np.full(arr.shape, 255, dtype=np.uint8)
    out[text_mask] = 0
    return Image.fromarray(out, mode="RGB")


def sample_pixel_rgb(image: Image.Image, x: int, y: int) -> tuple[int, int, int]:
    """Return the clamped (R, G, B) value at pixel coordinate (x, y)."""
    rgb = image.convert("RGB")
    cx = max(0, min(rgb.width - 1, int(x)))
    cy = max(0, min(rgb.height - 1, int(y)))
    pixel = rgb.getpixel((cx, cy))
    return (int(pixel[0]), int(pixel[1]), int(pixel[2]))
