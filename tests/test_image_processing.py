"""Unit tests for screenshot color filtering (single and multi-color) and pixel sampling."""

from __future__ import annotations

import numpy as np
from PIL import Image

from win_ocr_tts.config import ImageFilterSettings, TargetColorRule
from win_ocr_tts.image_processing import process_image, sample_pixel_rgb


def _make_noisy_subtitle_image() -> Image.Image:
    """Create a 40x20 test image with colored noise and white/yellow/cyan text blocks."""
    arr = np.zeros((20, 40, 3), dtype=np.uint8)
    # Dark blue background
    arr[:, :] = (20, 30, 60)
    # Bright red noise
    arr[0:5, 0:10] = (255, 40, 40)
    # Bright green noise
    arr[0:5, 10:20] = (40, 255, 40)
    # Bright yellow text block
    arr[0:5, 20:30] = (255, 240, 30)
    # Bright cyan text block
    arr[0:5, 30:40] = (40, 230, 255)
    # White text pixels (slightly off-white to test tolerance)
    arr[10:15, 5:15] = (245, 248, 250)
    # Pure white text pixels
    arr[10:15, 20:30] = (255, 255, 255)
    return Image.fromarray(arr, mode="RGB")


def test_white_text_filter_keeps_white_and_removes_colored_noise() -> None:
    img = _make_noisy_subtitle_image()
    settings = ImageFilterSettings(
        mode="white_text",
        white_min_brightness=200,
        white_max_saturation=45,
    )

    out = process_image(img, settings)
    out_arr = np.asarray(out)

    # White & near-white text pixels become crisp black (0, 0, 0)
    assert tuple(out_arr[12, 8]) == (0, 0, 0)
    assert tuple(out_arr[12, 25]) == (0, 0, 0)

    # Dark background, red, green, yellow, and cyan become pure white
    assert tuple(out_arr[18, 35]) == (255, 255, 255)
    assert tuple(out_arr[2, 5]) == (255, 255, 255)
    assert tuple(out_arr[2, 15]) == (255, 255, 255)
    assert tuple(out_arr[2, 25]) == (255, 255, 255)
    assert tuple(out_arr[2, 35]) == (255, 255, 255)


def test_black_text_filter_keeps_black_and_removes_bright_and_colored_noise() -> None:
    arr = np.full((20, 40, 3), 240, dtype=np.uint8)
    # Pure white background patch
    arr[0:5, 0:10] = (255, 255, 255)
    # Bright colored noise
    arr[0:5, 10:20] = (255, 220, 40)
    # Dark red noise (max_c=55 <= 60, but chroma=50 > 20 -> filtered out)
    arr[0:5, 20:30] = (55, 5, 5)
    # Dark blue noise (max_c=55 <= 60, but chroma=45 > 20 -> filtered out)
    arr[0:5, 30:40] = (10, 15, 55)
    # Pure black text pixels
    arr[10:15, 5:15] = (0, 0, 0)
    # Near-black / dark gray text pixels (max_c=42 <= 60, chroma=4 <= 20)
    arr[10:15, 20:30] = (38, 40, 42)
    img = Image.fromarray(arr, mode="RGB")

    settings = ImageFilterSettings(
        mode="black_text",
        black_max_brightness=60,
        black_max_saturation=20,
    )
    out = process_image(img, settings)
    out_arr = np.asarray(out)

    # Pure black and near-black text pixels become crisp black (0, 0, 0)
    assert tuple(out_arr[12, 8]) == (0, 0, 0)
    assert tuple(out_arr[12, 25]) == (0, 0, 0)

    # Light background, bright colors, and dark colored noise become pure white
    assert tuple(out_arr[18, 35]) == (255, 255, 255)
    assert tuple(out_arr[2, 5]) == (255, 255, 255)
    assert tuple(out_arr[2, 15]) == (255, 255, 255)
    assert tuple(out_arr[2, 25]) == (255, 255, 255)
    assert tuple(out_arr[2, 35]) == (255, 255, 255)


def test_target_color_filter_keeps_multiple_selected_colors_only() -> None:
    img = _make_noisy_subtitle_image()
    yellow = sample_pixel_rgb(img, 25, 2)
    cyan = sample_pixel_rgb(img, 35, 2)
    white = sample_pixel_rgb(img, 25, 12)
    assert yellow == (255, 240, 30)
    assert cyan == (40, 230, 255)
    assert white == (255, 255, 255)

    settings = ImageFilterSettings(
        mode="target_color",
        target_colors=[yellow, cyan, white],
        color_tolerance=30,
    )
    out = process_image(img, settings)
    out_arr = np.asarray(out)

    # All 3 selected colors become black text
    assert tuple(out_arr[2, 25]) == (0, 0, 0)
    assert tuple(out_arr[2, 35]) == (0, 0, 0)
    assert tuple(out_arr[12, 25]) == (0, 0, 0)

    # Red/green noise and dark background become white background
    assert tuple(out_arr[2, 5]) == (255, 255, 255)
    assert tuple(out_arr[2, 15]) == (255, 255, 255)
    assert tuple(out_arr[18, 35]) == (255, 255, 255)


def test_target_color_empty_list_outputs_blank_white() -> None:
    img = _make_noisy_subtitle_image()
    out = process_image(
        img, ImageFilterSettings(mode="target_color", target_colors=[], color_tolerance=30)
    )
    assert np.all(np.asarray(out) == 255)


def test_none_filter_preserves_original_pixels() -> None:
    img = _make_noisy_subtitle_image()
    out = process_image(img, ImageFilterSettings(mode="none"))
    assert np.array_equal(np.asarray(out), np.asarray(img))
    assert out is not img


def test_sample_pixel_rgb_clamps_out_of_bounds() -> None:
    img = _make_noisy_subtitle_image()
    assert sample_pixel_rgb(img, -10, -5) == (255, 40, 40)
    assert sample_pixel_rgb(img, 999, 999) == (20, 30, 60)


def test_target_color_rgb_per_color_brightness_and_saturation_bands() -> None:
    arr = np.full((20, 40, 3), 120, dtype=np.uint8)
    # Pure white text (luma=255, chroma=0)
    arr[0:5, 0:10] = (255, 255, 255)
    # Pale yellow near-white noise (dist from white=45, luma=250, chroma=45)
    arr[0:5, 10:20] = (255, 255, 210)
    # Pure black text (luma=0, chroma=0)
    arr[0:5, 20:30] = (10, 10, 10)
    # Dark red noise near black (dist from black=45, luma=13, chroma=45)
    arr[0:5, 30:40] = (45, 0, 0)
    # Bright yellow text (luma=220, chroma=225)
    arr[10:15, 0:10] = (255, 240, 30)
    # Pale cream noise near yellow (chroma=35 -> filtered out by yellow min_sat=120)
    arr[10:15, 10:20] = (240, 235, 205)
    img = Image.fromarray(arr, mode="RGB")

    white_rule = TargetColorRule(
        rgb=(255, 255, 255),
        rgb_tolerance=60,
        rgb_min_brightness=220,
        rgb_max_brightness=255,
        rgb_min_saturation=0,
        rgb_max_saturation=20,
    )
    black_rule = TargetColorRule(
        rgb=(0, 0, 0),
        rgb_tolerance=60,
        rgb_min_brightness=0,
        rgb_max_brightness=30,
        rgb_min_saturation=0,
        rgb_max_saturation=15,
    )
    yellow_rule = TargetColorRule(
        rgb=(255, 240, 30),
        rgb_tolerance=190,
        rgb_min_brightness=180,
        rgb_max_brightness=255,
        rgb_min_saturation=120,
        rgb_max_saturation=255,
    )

    out = process_image(
        img,
        ImageFilterSettings(
            mode="target_color",
            color_rules=[white_rule, black_rule, yellow_rule],
        ),
    )
    out_arr = np.asarray(out)

    # White, black, and yellow text kept as black (0, 0, 0)
    assert tuple(out_arr[2, 5]) == (0, 0, 0)
    assert tuple(out_arr[2, 25]) == (0, 0, 0)
    assert tuple(out_arr[12, 5]) == (0, 0, 0)

    # Pale yellow, dark red, pale cream, and mid-gray background filtered to white
    assert tuple(out_arr[2, 15]) == (255, 255, 255)
    assert tuple(out_arr[2, 35]) == (255, 255, 255)
    assert tuple(out_arr[12, 15]) == (255, 255, 255)
    assert tuple(out_arr[18, 35]) == (255, 255, 255)


def test_target_color_hsv_circular_hue_and_achromatic_rules() -> None:
    arr = np.full((20, 40, 3), 120, dtype=np.uint8)
    # Red wrapping slightly below 360 deg (~356 deg)
    arr[0:5, 0:10] = (255, 0, 18)
    # Red slightly above 0 deg (~6 deg)
    arr[0:5, 10:20] = (255, 25, 0)
    # Pure green noise (120 deg)
    arr[0:5, 20:30] = (0, 220, 40)
    # Dark brownish-red shadow (same hue ~5 deg, but low V=16%)
    arr[0:5, 30:40] = (40, 5, 0)
    # Pure white text (V=100%, S=0%)
    arr[10:15, 0:10] = (250, 250, 250)
    # Pure black text (V=0%, S=0%)
    arr[10:15, 10:20] = (8, 8, 8)
    img = Image.fromarray(arr, mode="RGB")

    red_rule = TargetColorRule(
        rgb=(255, 0, 0),
        hsv_hue_tolerance=12,
        hsv_min_saturation=60,
        hsv_max_saturation=100,
        hsv_min_value=50,
        hsv_max_value=100,
    )
    white_rule = TargetColorRule.from_rgb((255, 255, 255))
    black_rule = TargetColorRule.from_rgb((0, 0, 0))

    out = process_image(
        img,
        ImageFilterSettings(
            mode="target_color_hsv",
            color_rules=[red_rule, white_rule, black_rule],
        ),
    )
    out_arr = np.asarray(out)

    # Both sides of 0/360 red hue, plus white and black achromatic rules, are kept
    assert tuple(out_arr[2, 5]) == (0, 0, 0)
    assert tuple(out_arr[2, 15]) == (0, 0, 0)
    assert tuple(out_arr[12, 5]) == (0, 0, 0)
    assert tuple(out_arr[12, 15]) == (0, 0, 0)

    # Green, dark brown-red shadow, and mid-gray background are filtered out
    assert tuple(out_arr[2, 25]) == (255, 255, 255)
    assert tuple(out_arr[2, 35]) == (255, 255, 255)
    assert tuple(out_arr[18, 35]) == (255, 255, 255)


def test_target_color_hsv_empty_rules_outputs_blank_white() -> None:
    img = _make_noisy_subtitle_image()
    out = process_image(
        img, ImageFilterSettings(mode="target_color_hsv", color_rules=[])
    )
    assert np.all(np.asarray(out) == 255)
