"""Unit tests for configuration dataclasses, backward compat, and JSON persistence."""

from __future__ import annotations

from pathlib import Path

import pytest

from win_ocr_tts.app import parse_cli_args, resolve_startup_config
from win_ocr_tts.config import (
    DEFAULT_EDGE_VOICE_ID,
    MAX_TARGET_COLORS,
    AppConfig,
    CaptureRegion,
    HotkeySettings,
    ImageFilterSettings,
    TtsSettings,
    load_config,
    load_config_strict,
    save_config,
)


def test_default_config_values() -> None:
    cfg = AppConfig()
    assert cfg.image_filter.mode == "white_text"
    assert cfg.image_filter.white_min_brightness == 205
    assert cfg.image_filter.white_max_saturation == 255
    assert cfg.image_filter.black_max_brightness == 20
    assert cfg.image_filter.black_max_saturation == 20
    assert cfg.image_filter.target_colors == [(255, 255, 255)]
    assert cfg.preview_layout == "vertical"
    assert cfg.hotkeys.capture_region == "Ctrl+Alt+S"
    assert cfg.hotkeys.set_default_region == "Ctrl+Alt+D"
    assert cfg.hotkeys.capture_default_region == "Ctrl+Alt+Q"
    assert cfg.hotkeys.stop_speaking == "Ctrl+Alt+X"
    assert cfg.tts.engine == "edge"
    assert cfg.tts.edge_voice_id == DEFAULT_EDGE_VOICE_ID
    assert cfg.tts.auto_speak is True
    assert cfg.minimize_to_tray is True
    assert cfg.default_region is None


def test_save_and_load_roundtrip_with_multiple_colors(tmp_path: Path) -> None:
    cfg_file = tmp_path / "subdir" / "config.json"
    colors = [
        (255, 255, 255),
        (255, 240, 30),
        (80, 220, 255),
        (120, 255, 120),
    ]
    original = AppConfig(
        ocr_language="zh-Hant-TW",
        clean_cjk_spaces=False,
        tts=TtsSettings(
            engine="winrt",
            voice_id="Microsoft Hanhan",
            edge_voice_id="zh-TW-HsiaoChenNeural",
            rate=1.35,
            pitch=0.95,
            volume=0.8,
            auto_speak=True,
            interrupt_previous=False,
        ),
        image_filter=ImageFilterSettings(
            mode="black_text",
            white_min_brightness=210,
            white_max_saturation=30,
            black_max_brightness=65,
            black_max_saturation=25,
            target_colors=colors,
            color_tolerance=60,
        ),
        hotkeys=HotkeySettings(
            capture_region="Ctrl+Shift+1",
            set_default_region="Ctrl+Shift+2",
            capture_default_region="Ctrl+Shift+3",
            stop_speaking="F9",
        ),
        default_region=CaptureRegion(left=100, top=800, width=1200, height=180),
        minimize_to_tray=False,
        start_minimized=True,
        preview_layout="raw_only",
    )

    save_config(original, cfg_file)
    loaded = load_config(cfg_file)
    assert loaded == original


def test_legacy_single_target_rgb_loads_into_target_colors() -> None:
    cfg = AppConfig.from_dict(
        {
            "image_filter": {
                "mode": "target_color",
                "target_rgb": [250, 200, 50],
                "color_tolerance": 40,
            }
        }
    )
    assert cfg.image_filter.target_colors == [(250, 200, 50)]
    assert cfg.image_filter.target_rgb == (250, 200, 50)


def test_target_colors_capped_at_max_8_and_deduplicated() -> None:
    raw_colors = [[i * 20, i * 10, i * 5] for i in range(12)]
    raw_colors.insert(1, [0, 0, 0])  # duplicate of index 0
    cfg = AppConfig.from_dict({"image_filter": {"target_colors": raw_colors}})
    assert len(cfg.image_filter.target_colors) <= MAX_TARGET_COLORS
    assert len(cfg.image_filter.target_colors) == len(set(cfg.image_filter.target_colors))


def test_load_missing_or_corrupt_config_returns_defaults(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist.json"
    assert load_config(missing) == AppConfig()
    with pytest.raises(FileNotFoundError):
        load_config_strict(missing)

    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{not valid json", encoding="utf-8")
    assert load_config(corrupt) == AppConfig()


def test_cli_config_import_resolves_and_persists(tmp_path: Path) -> None:
    exported_path = tmp_path / "exported.json"
    default_path = tmp_path / "appdata" / "config.json"

    exported_cfg = AppConfig(
        ocr_language="ja-JP",
        preview_layout="horizontal",
        default_region=CaptureRegion(left=50, top=60, width=500, height=120),
    )
    save_config(exported_cfg, exported_path)

    args, qt_args = parse_cli_args(["--config", str(exported_path), "--style", "Fusion"])
    assert args.config == exported_path
    assert qt_args == ["--style", "Fusion"]

    loaded_cfg, active_path = resolve_startup_config(args.config, default_path)
    assert active_path == default_path
    assert loaded_cfg == exported_cfg
    assert load_config(default_path) == exported_cfg


def test_normalization_clamps_out_of_range_values() -> None:
    cfg = AppConfig.from_dict(
        {
            "tts": {
                "engine": "invalid_engine",
                "edge_voice_id": "   ",
                "rate": 99.0,
                "pitch": -1.0,
                "volume": 5.0,
            },
            "image_filter": {
                "mode": "unsupported_mode",
                "white_min_brightness": 999,
                "white_max_saturation": -10,
                "black_max_brightness": 500,
                "black_max_saturation": -20,
                "target_colors": [[300, -5, 128]],
                "color_tolerance": 400,
            },
            "preview_layout": "invalid_layout",
            "default_region": {"left": 10, "top": 20, "width": 0, "height": 50},
        }
    )
    assert cfg.tts.engine == "edge"
    assert cfg.tts.edge_voice_id == DEFAULT_EDGE_VOICE_ID
    assert cfg.tts.rate == 3.0
    assert cfg.tts.pitch == 0.5
    assert cfg.tts.volume == 1.0
    assert cfg.image_filter.mode == "white_text"
    assert cfg.image_filter.white_min_brightness == 255
    assert cfg.image_filter.white_max_saturation == 0
    assert cfg.image_filter.black_max_brightness == 255
    assert cfg.image_filter.black_max_saturation == 0
    assert cfg.image_filter.target_colors == [(255, 0, 128)]
    assert cfg.image_filter.color_tolerance == 255
    assert cfg.preview_layout == "vertical"
    assert cfg.default_region is None
