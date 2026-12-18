"""Fast Pillow + NumPy screenshot pre-processing filters for OCR."""

from __future__ import annotations

import threading
from functools import lru_cache
from importlib import resources

import numpy as np
from PIL import Image

from .config import ColorFilterRule, ImageFilterSettings, rgb_to_hsv_int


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


class PrecomputedImageArrays:
    """Thread-safe lazy cache of RGB + derived luma/chroma/HSV arrays for fast filtering."""

    def __init__(self, image: Image.Image) -> None:
        rgb = image if image.mode == "RGB" else image.convert("RGB")
        self.pil_image = rgb
        self.arr = np.asarray(rgb, dtype=np.int32)
        self._lock = threading.Lock()
        self._luma: np.ndarray | None = None
        self._chroma: np.ndarray | None = None
        self._hsv: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None

    @classmethod
    def from_image(cls, image: Image.Image) -> PrecomputedImageArrays:
        return cls(image)

    def _ensure_rgb_derived(self) -> tuple[np.ndarray, np.ndarray]:
        if self._luma is None or self._chroma is None:
            with self._lock:
                if self._luma is None or self._chroma is None:
                    max_c = self.arr.max(axis=2)
                    min_c = self.arr.min(axis=2)
                    self._chroma = max_c - min_c
                    self._luma = (
                        299 * self.arr[:, :, 0]
                        + 587 * self.arr[:, :, 1]
                        + 114 * self.arr[:, :, 2]
                        + 500
                    ) // 1000
        assert self._luma is not None and self._chroma is not None
        return self._luma, self._chroma

    def _ensure_hsv(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        if self._hsv is None:
            with self._lock:
                if self._hsv is None:
                    self._hsv = rgb_array_to_hsv(self.arr)
        return self._hsv

    @property
    def luma(self) -> np.ndarray:
        return self._ensure_rgb_derived()[0]

    @property
    def chroma(self) -> np.ndarray:
        return self._ensure_rgb_derived()[1]

    @property
    def h_deg(self) -> np.ndarray:
        return self._ensure_hsv()[0]

    @property
    def s_pct(self) -> np.ndarray:
        return self._ensure_hsv()[1]

    @property
    def v_pct(self) -> np.ndarray:
        return self._ensure_hsv()[2]


def _compute_rgb_rule_mask(
    arr: np.ndarray,
    luma: np.ndarray,
    chroma: np.ndarray,
    rule: ColorFilterRule,
) -> np.ndarray:
    target = np.array(rule.rgb, dtype=np.int32)
    diff = arr - target
    dist_sq = (diff * diff).sum(axis=2)
    mask = dist_sq <= (rule.rgb_tolerance ** 2)
    if rule.rgb_min_brightness > 0:
        mask &= luma >= rule.rgb_min_brightness
    if rule.rgb_max_brightness < 255:
        mask &= luma <= rule.rgb_max_brightness
    if rule.rgb_min_saturation > 0:
        mask &= chroma >= rule.rgb_min_saturation
    if rule.rgb_max_saturation < 255:
        mask &= chroma <= rule.rgb_max_saturation
    return mask


def _compute_hsv_rule_mask(
    h_deg: np.ndarray,
    s_pct: np.ndarray,
    v_pct: np.ndarray,
    rule: ColorFilterRule,
) -> np.ndarray:
    eps = 1e-4
    mask = (
        (s_pct >= rule.hsv_min_saturation - eps)
        & (s_pct <= rule.hsv_max_saturation + eps)
        & (v_pct >= rule.hsv_min_value - eps)
        & (v_pct <= rule.hsv_max_value + eps)
    )
    if rule.hsv_hue_tolerance < 180:
        target_h, _, _ = rgb_to_hsv_int(*rule.rgb)
        dh = np.abs(h_deg - float(target_h))
        hue_dist = np.minimum(dh, 360.0 - dh)
        mask &= hue_dist <= (float(rule.hsv_hue_tolerance) + eps)
    return mask


def apply_rule_to_precomputed(
    precomputed: PrecomputedImageArrays,
    rule: ColorFilterRule,
) -> Image.Image:
    """Apply a single ColorFilterRule (ignoring enabled flag) to precomputed arrays."""
    norm = rule.normalized()
    if norm.mode == "hsv":
        mask = _compute_hsv_rule_mask(
            precomputed.h_deg, precomputed.s_pct, precomputed.v_pct, norm
        )
    else:
        mask = _compute_rgb_rule_mask(
            precomputed.arr, precomputed.luma, precomputed.chroma, norm
        )
    out = np.full(precomputed.arr.shape, 255, dtype=np.uint8)
    out[mask] = 0
    return Image.fromarray(out, mode="RGB")


@lru_cache(maxsize=4)
def load_color_filter_test_preview(
    max_width: int = 544,
    max_height: int = 306,
) -> PrecomputedImageArrays | None:
    """Load and cache a downscaled precomputed copy of color_filter_test.webp."""
    try:
        asset = resources.files("win_ocr_tts").joinpath(
            "assets", "color_filter_test.webp"
        )
        with resources.as_file(asset) as img_path:
            if not img_path.is_file():
                return None
            with Image.open(img_path) as img:
                rgb = img.convert("RGB")
                rgb.thumbnail(
                    (max(64, int(max_width)), max(64, int(max_height))),
                    Image.Resampling.LANCZOS,
                )
                return PrecomputedImageArrays.from_image(rgb)
    except Exception:
        return None


def process_image_precomputed(
    precomputed: PrecomputedImageArrays,
    settings: ImageFilterSettings,
) -> Image.Image:
    """Apply enabled RGB/HSV rules using cached PrecomputedImageArrays (fast repeat runs)."""
    normalized = settings.normalized()
    active_rules = [rule for rule in normalized.color_rules if rule.enabled]
    if not active_rules:
        return precomputed.pil_image.copy()

    arr = precomputed.arr
    text_mask = np.zeros(arr.shape[:2], dtype=bool)

    has_rgb = any(rule.mode == "rgb" for rule in active_rules)
    has_hsv = any(rule.mode == "hsv" for rule in active_rules)

    luma = chroma = None
    if has_rgb:
        luma, chroma = precomputed._ensure_rgb_derived()

    h_deg = s_pct = v_pct = None
    if has_hsv:
        h_deg, s_pct, v_pct = precomputed._ensure_hsv()

    for rule in active_rules:
        if rule.mode == "hsv":
            assert h_deg is not None and s_pct is not None and v_pct is not None
            text_mask |= _compute_hsv_rule_mask(h_deg, s_pct, v_pct, rule)
        else:
            assert luma is not None and chroma is not None
            text_mask |= _compute_rgb_rule_mask(arr, luma, chroma, rule)

    out = np.full(arr.shape, 255, dtype=np.uint8)
    out[text_mask] = 0
    return Image.fromarray(out, mode="RGB")


def process_image(image: Image.Image, settings: ImageFilterSettings) -> Image.Image:
    """Apply enabled custom RGB/HSV color filter rules to a screenshot before OCR.

    - If no rules are enabled (or the rule list is empty), returns an RGB copy of
      the original unfiltered image so disabling all rules naturally falls back to
      direct OCR on the raw screenshot.
    - Otherwise, keeps pixels matching ANY enabled rule (RGB or HSV) as crisp black
      text (0) on a pure white background (255) for optimal Windows OCR accuracy.
    """
    normalized = settings.normalized()
    rgb = image if image.mode == "RGB" else image.convert("RGB")
    active_rules = [rule for rule in normalized.color_rules if rule.enabled]
    if not active_rules:
        return rgb.copy()
    return process_image_precomputed(PrecomputedImageArrays(rgb), normalized)


def sample_pixel_rgb(image: Image.Image, x: int, y: int) -> tuple[int, int, int]:
    """Return the clamped (R, G, B) value at pixel coordinate (x, y)."""
    rgb = image.convert("RGB")
    cx = max(0, min(rgb.width - 1, int(x)))
    cy = max(0, min(rgb.height - 1, int(y)))
    pixel = rgb.getpixel((cx, cy))
    return (int(pixel[0]), int(pixel[1]), int(pixel[2]))
