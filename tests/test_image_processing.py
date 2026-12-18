"""Unit tests for unified custom color filtering (mixed RGB/HSV) and test-chart cache."""

from __future__ import annotations

import numpy as np
from PIL import Image

from win_ocr_tts.config import ColorFilterRule, ImageFilterSettings
from win_ocr_tts.image_processing import (
    PrecomputedImageArrays,
    apply_rule_to_precomputed,
    load_color_filter_test_preview,
    process_image,
    process_image_precomputed,
    sample_pixel_rgb,
)


def _make_mixed_color_image() -> Image.Image:
    """Create a 40x20 image with white, black, red (wrap 0/360), yellow, and noise patches."""
    arr = np.full((20, 40, 3), 120, dtype=np.uint8)
    # Row 0: Pure white text & pale yellow near-white noise
    arr[0:5, 0:10] = (255, 255, 255)
    arr[0:5, 10:20] = (255, 255, 210)
    # Row 0: Pure black text & dark red near-black noise
    arr[0:5, 20:30] = (10, 10, 10)
    arr[0:5, 30:40] = (45, 0, 0)
    # Row 10: Red wrapping slightly below 360 deg (~356 deg) & above 0 deg (~6 deg)
    arr[10:15, 0:10] = (255, 0, 18)
    arr[10:15, 10:20] = (255, 25, 0)
    # Row 10: Bright yellow text & green noise
    arr[10:15, 20:30] = (255, 240, 30)
    arr[10:15, 30:40] = (0, 220, 40)
    return Image.fromarray(arr, mode="RGB")


def test_custom_color_mixed_rgb_and_hsv_rules_in_single_filter() -> None:
    img = _make_mixed_color_image()

    # Mix RGB rules (white, black) and HSV rules (red wrapping 0/360, yellow)
    white_rgb_rule = ColorFilterRule(
        rgb=(255, 255, 255),
        mode="rgb",
        rgb_tolerance=60,
        rgb_min_brightness=220,
        rgb_max_brightness=255,
        rgb_min_saturation=0,
        rgb_max_saturation=20,
    )
    black_rgb_rule = ColorFilterRule(
        rgb=(0, 0, 0),
        mode="rgb",
        rgb_tolerance=60,
        rgb_min_brightness=0,
        rgb_max_brightness=30,
        rgb_min_saturation=0,
        rgb_max_saturation=15,
    )
    red_hsv_rule = ColorFilterRule(
        rgb=(255, 0, 0),
        mode="hsv",
        hsv_hue_tolerance=12,
        hsv_min_saturation=60,
        hsv_max_saturation=100,
        hsv_min_value=50,
        hsv_max_value=100,
    )
    yellow_hsv_rule = ColorFilterRule.from_rgb((255, 240, 30), mode="hsv")

    out = process_image(
        img,
        ImageFilterSettings(
            color_rules=[
                white_rgb_rule,
                black_rgb_rule,
                red_hsv_rule,
                yellow_hsv_rule,
            ],
        ),
    )
    out_arr = np.asarray(out)

    # Kept pixels become crisp black (0, 0, 0)
    assert tuple(out_arr[2, 5]) == (0, 0, 0)    # white (RGB)
    assert tuple(out_arr[2, 25]) == (0, 0, 0)   # black (RGB)
    assert tuple(out_arr[12, 5]) == (0, 0, 0)   # red ~356 deg (HSV)
    assert tuple(out_arr[12, 15]) == (0, 0, 0)  # red ~6 deg (HSV)
    assert tuple(out_arr[12, 25]) == (0, 0, 0)  # yellow (HSV)

    # Noise and mid-gray background become pure white (255, 255, 255)
    assert tuple(out_arr[2, 15]) == (255, 255, 255)   # pale yellow noise
    assert tuple(out_arr[2, 35]) == (255, 255, 255)   # dark red noise
    assert tuple(out_arr[12, 35]) == (255, 255, 255)  # green noise
    assert tuple(out_arr[18, 35]) == (255, 255, 255)  # mid-gray background


def test_disabled_rules_are_ignored_and_all_disabled_preserves_original_image() -> None:
    img = _make_mixed_color_image()
    enabled_white = ColorFilterRule.from_rgb((255, 255, 255), mode="rgb", enabled=True)
    disabled_yellow = ColorFilterRule.from_rgb(
        (255, 240, 30), mode="hsv", enabled=False
    )

    out = process_image(
        img,
        ImageFilterSettings(
            color_rules=[enabled_white, disabled_yellow],
        ),
    )
    out_arr = np.asarray(out)
    assert tuple(out_arr[2, 5]) == (0, 0, 0)
    assert tuple(out_arr[12, 25]) == (255, 255, 255)

    # All disabled or empty list -> bypasses filter and returns original image copy
    out_all_off = process_image(
        img,
        ImageFilterSettings(color_rules=[disabled_yellow]),
    )
    assert np.array_equal(np.asarray(out_all_off), np.asarray(img))
    assert out_all_off is not img

    out_empty = process_image(
        img,
        ImageFilterSettings(color_rules=[]),
    )
    assert np.array_equal(np.asarray(out_empty), np.asarray(img))
    assert out_empty is not img


def test_precomputed_single_rule_matches_process_image_and_loads_asset() -> None:
    img = _make_mixed_color_image()
    pre = PrecomputedImageArrays.from_image(img)

    for rule in (
        ColorFilterRule.from_rgb((255, 255, 255), mode="rgb", enabled=False),
        ColorFilterRule.from_rgb((255, 240, 30), mode="hsv", enabled=False),
    ):
        single = apply_rule_to_precomputed(pre, rule)
        rule_enabled = rule.duplicate()
        rule_enabled.enabled = True
        full = process_image(
            img, ImageFilterSettings(color_rules=[rule_enabled])
        )
        assert np.array_equal(np.asarray(single), np.asarray(full))

    chart = load_color_filter_test_preview(320, 180)
    assert chart is not None
    assert chart.pil_image.width <= 320
    assert chart.pil_image.height <= 180
    filtered_chart = apply_rule_to_precomputed(
        chart, ColorFilterRule.from_rgb((255, 255, 255), mode="hsv")
    )
    assert filtered_chart.size == chart.pil_image.size


def test_sample_pixel_rgb_clamps_out_of_bounds() -> None:
    img = _make_mixed_color_image()
    assert sample_pixel_rgb(img, -10, -5) == (255, 255, 255)
    assert sample_pixel_rgb(img, 999, 999) == (120, 120, 120)


def test_process_image_precomputed_matches_process_image_and_is_lazy() -> None:
    img = _make_mixed_color_image()
    pre = PrecomputedImageArrays(img)
    assert pre._luma is None and pre._chroma is None and pre._hsv is None

    rgb_only = ImageFilterSettings(
        color_rules=[ColorFilterRule.from_rgb((255, 255, 255), mode="rgb")]
    )
    out_rgb = process_image_precomputed(pre, rgb_only)
    assert pre._luma is not None and pre._chroma is not None
    assert pre._hsv is None  # HSV never computed for RGB-only rules
    assert np.array_equal(np.asarray(out_rgb), np.asarray(process_image(img, rgb_only)))

    mixed = ImageFilterSettings(
        color_rules=[
            ColorFilterRule.from_rgb((255, 255, 255), mode="rgb"),
            ColorFilterRule.from_rgb((255, 240, 30), mode="hsv"),
        ]
    )
    out_mixed = process_image_precomputed(pre, mixed)
    assert pre._hsv is not None
    assert np.array_equal(np.asarray(out_mixed), np.asarray(process_image(img, mixed)))
