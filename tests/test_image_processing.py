"""Unit tests for screenshot color filtering (single and multi-color) and pixel sampling."""

from __future__ import annotations

import numpy as np
from PIL import Image

from win_ocr_tts.config import ImageFilterSettings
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
