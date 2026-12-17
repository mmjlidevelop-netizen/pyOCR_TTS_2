"""Fast Pillow + NumPy screenshot pre-processing filters for OCR."""

from __future__ import annotations

import numpy as np
from PIL import Image

from .config import ImageFilterSettings, rgb_to_hsv_int


def rgb_array_to_hsv(
    arr: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Convert an (H, W, 3) RGB array (0..255) to float32 (H_deg, S_pct, V_pct)."""
    rgb_f = arr.astype(np.float32) / 255.0
    r = rgb_f[:, :, 0]
    g = rgb_f[:, :, 1]
    b = rgb_f[:, :, 2]

    max_c = np.maximum(np.maximum(r, g), b)
    min_c = np.minimum(np.minimum(r, g), b)
    delta = max_c - min_c

    v_pct = max_c * 100.0
    safe_max = np.where(max_c > 0.0, max_c, 1.0)
    s_pct = np.where(max_c > 0.0, (delta / safe_max) * 100.0, 0.0)

    safe_delta = np.where(delta > 0.0, delta, 1.0)
    h_deg = np.zeros_like(max_c, dtype=np.float32)

    non_zero = delta > 0.0
    r_max = non_zero & (max_c == r)
    g_max = non_zero & (max_c == g) & (~r_max)
    b_max = non_zero & (~r_max) & (~g_max)

    h_deg[r_max] = (60.0 * (((g[r_max] - b[r_max]) / safe_delta[r_max]) % 6.0)) % 360.0
    h_deg[g_max] = (60.0 * (((b[g_max] - r[g_max]) / safe_delta[g_max]) + 2.0)) % 360.0
    h_deg[b_max] = (60.0 * (((r[b_max] - g[b_max]) / safe_delta[b_max]) + 4.0)) % 360.0

    return h_deg, s_pct, v_pct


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
    - ``"target_color"``: keep pixels matching ANY rule in ``settings.color_rules``
      using per-color RGB Euclidean tolerance, perceived brightness (luma) band,
      and RGB chroma band.
    - ``"target_color_hsv"``: keep pixels matching ANY rule in ``settings.color_rules``
      using per-color circular Hue tolerance (180° = ignore hue), HSV Saturation
      band (0..100%), and HSV Value band (0..100%).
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
        if normalized.color_rules:
            max_c = arr.max(axis=2)
            min_c = arr.min(axis=2)
            chroma = max_c - min_c
            luma = (
                299 * arr[:, :, 0] + 587 * arr[:, :, 1] + 114 * arr[:, :, 2] + 500
            ) // 1000
            for rule in normalized.color_rules:
                target = np.array(rule.rgb, dtype=np.int32)
                diff = arr - target
                dist_sq = (diff * diff).sum(axis=2)
                rule_mask = dist_sq <= (rule.rgb_tolerance ** 2)
                if rule.rgb_min_brightness > 0:
                    rule_mask &= luma >= rule.rgb_min_brightness
                if rule.rgb_max_brightness < 255:
                    rule_mask &= luma <= rule.rgb_max_brightness
                if rule.rgb_min_saturation > 0:
                    rule_mask &= chroma >= rule.rgb_min_saturation
                if rule.rgb_max_saturation < 255:
                    rule_mask &= chroma <= rule.rgb_max_saturation
                text_mask |= rule_mask
    elif normalized.mode == "target_color_hsv":
        text_mask = np.zeros(arr.shape[:2], dtype=bool)
        if normalized.color_rules:
            h_deg, s_pct, v_pct = rgb_array_to_hsv(arr)
            eps = 1e-4
            for rule in normalized.color_rules:
                rule_mask = (
                    (s_pct >= rule.hsv_min_saturation - eps)
                    & (s_pct <= rule.hsv_max_saturation + eps)
                    & (v_pct >= rule.hsv_min_value - eps)
                    & (v_pct <= rule.hsv_max_value + eps)
                )
                if rule.hsv_hue_tolerance < 180:
                    target_h, _, _ = rgb_to_hsv_int(*rule.rgb)
                    dh = np.abs(h_deg - float(target_h))
                    hue_dist = np.minimum(dh, 360.0 - dh)
                    rule_mask &= hue_dist <= (float(rule.hsv_hue_tolerance) + eps)
                text_mask |= rule_mask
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
