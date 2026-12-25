"""Unit tests for configuration dataclasses, ColorFilterRule, and JSON persistence."""

from __future__ import annotations

from pathlib import Path

import pytest

from win_ocr_tts.app import parse_cli_args, resolve_startup_config
from win_ocr_tts.config import (
    DEFAULT_EDGE_VOICE_ID,
    DEFAULT_RULE_ID,
    AppConfig,
    CaptureRegion,
    ColorFilterRule,
    HotkeySettings,
    ImageFilterSettings,
    TtsSettings,
    delete_named_preset,
    format_rgb_hex,
    get_presets_dir,
    list_named_presets,
    load_config,
    load_config_strict,
    load_named_preset,
    parse_hex_rgb,
    rgb_to_hsv_int,
    save_config,
    save_named_preset,
    validate_preset_name,
)


def test_default_config_values() -> None:
    cfg = AppConfig()
    assert len(cfg.image_filter.color_rules) == 1
    first = cfg.image_filter.color_rules[0]
    assert first.id == DEFAULT_RULE_ID
    assert first.rgb == (255, 255, 255)
    assert first.hex_code == "#FFFFFF"
    assert first.enabled is True
    assert first.mode == "rgb"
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


def test_hex_formatting_and_parsing() -> None:
    assert format_rgb_hex(255, 240, 30) == "#FFF01E"
    assert format_rgb_hex(0, 15, 255) == "#000FFF"
    assert parse_hex_rgb("#FFF01E") == (255, 240, 30)
    assert parse_hex_rgb("00aaff") == (0, 170, 255)
    assert parse_hex_rgb("#0f8") == (0, 255, 136)
    assert parse_hex_rgb("not-hex") is None
    assert parse_hex_rgb("#12345") is None


def test_save_and_load_roundtrip_with_unlimited_mixed_rules_and_duplicates(
    tmp_path: Path,
) -> None:
    cfg_file = tmp_path / "subdir" / "config.json"
    rules = [
        ColorFilterRule(
            id=f"rule-{i}",
            rgb=(i * 15, (i * 25) % 256, 200),
            enabled=(i % 3 != 0),
            mode="hsv" if i % 2 == 1 else "rgb",
            rgb_tolerance=30 + i,
            rgb_min_brightness=10 + i,
            rgb_max_brightness=240 - i,
            rgb_min_saturation=5,
            rgb_max_saturation=250,
            hsv_hue_tolerance=15 + i,
            hsv_min_saturation=20,
            hsv_max_saturation=95,
            hsv_min_value=30,
            hsv_max_value=100,
        )
        for i in range(12)
    ]
    # Add an explicit duplicate with the exact same RGB as rule-0
    rules.append(rules[0].duplicate())
    assert len(rules) == 13
    assert rules[-1].rgb == rules[0].rgb
    assert rules[-1].id != rules[0].id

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
            color_rules=rules,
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
    assert len(loaded.image_filter.color_rules) == 13


def test_color_filter_rule_smart_hsv_defaults_and_duplicate() -> None:
    white_rule = ColorFilterRule.from_rgb((255, 255, 255), mode="hsv")
    assert white_rule.hsv_hue_tolerance == 180
    assert white_rule.hsv_min_saturation == 0
    assert white_rule.hsv_max_saturation <= 25
    assert white_rule.hsv_min_value >= 75

    black_rule = ColorFilterRule.from_rgb((0, 0, 0), mode="hsv")
    assert black_rule.hsv_hue_tolerance == 180
    assert black_rule.hsv_max_value <= 25

    yellow_rule = ColorFilterRule.from_rgb((255, 240, 30), mode="hsv")
    h, s, v = rgb_to_hsv_int(255, 240, 30)
    assert 50 <= h <= 60
    assert s >= 80
    assert v == 100
    assert yellow_rule.hsv_hue_tolerance == 18
    assert yellow_rule.hsv_min_saturation > 0

    cloned = yellow_rule.duplicate()
    assert cloned.id != yellow_rule.id
    assert cloned.rgb == yellow_rule.rgb
    assert cloned.mode == yellow_rule.mode
    assert cloned.hsv_hue_tolerance == yellow_rule.hsv_hue_tolerance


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


def test_normalization_clamps_out_of_range_and_fixes_inverted_ranges() -> None:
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
                "mode": "unsupported_legacy_mode",
                "color_rules": [
                    {
                        "id": "dup-id",
                        "rgb": [300, -10, 128],
                        "enabled": True,
                        "mode": "invalid_space",
                        "rgb_tolerance": 999,
                        "rgb_min_brightness": 200,
                        "rgb_max_brightness": 100,
                        "rgb_min_saturation": 150,
                        "rgb_max_saturation": 40,
                        "hsv_hue_tolerance": 500,
                        "hsv_min_saturation": 80,
                        "hsv_max_saturation": 20,
                        "hsv_min_value": 90,
                        "hsv_max_value": 30,
                    },
                    {
                        "id": "dup-id",
                        "rgb": [10, 20, 30],
                        "enabled": False,
                        "mode": "hsv",
                    },
                ],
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
    assert len(cfg.image_filter.color_rules) == 2

    first, second = cfg.image_filter.color_rules
    assert first.rgb == (255, 0, 128)
    assert first.mode == "rgb"
    assert first.rgb_tolerance == 255
    assert first.rgb_min_brightness == 200 and first.rgb_max_brightness == 200
    assert first.rgb_min_saturation == 150 and first.rgb_max_saturation == 150
    assert first.hsv_hue_tolerance == 180
    assert first.hsv_min_saturation == 80 and first.hsv_max_saturation == 80
    assert first.hsv_min_value == 90 and first.hsv_max_value == 90

    # Duplicate rule id must be regenerated to remain unique
    assert second.id != first.id
    assert second.enabled is False
    assert second.mode == "hsv"
    assert cfg.preview_layout == "vertical"
    assert cfg.default_region is None


def test_capture_archive_settings_defaults_clamping_and_roundtrip(tmp_path: Path) -> None:
    default_cfg = AppConfig()
    assert default_cfg.capture_archive.auto_save is False
    assert default_cfg.capture_archive.max_count == 50
    assert default_cfg.capture_archive.max_mb == 100

    clamped = AppConfig.from_dict(
        {
            "capture_archive": {
                "auto_save": True,
                "save_dir": "  C:/tmp/shots  ",
                "max_count": 99999,
                "max_mb": 1,
                "last_manual_dir": "  D:/manual  ",
            }
        }
    )
    assert clamped.capture_archive.auto_save is True
    assert clamped.capture_archive.save_dir == "C:/tmp/shots"
    assert clamped.capture_archive.max_count == 1000
    assert clamped.capture_archive.max_mb == 5
    assert clamped.capture_archive.last_manual_dir == "D:/manual"

    cfg_path = tmp_path / "cfg.json"
    save_config(clamped, cfg_path)
    assert load_config(cfg_path) == clamped


def test_named_presets_crud_and_name_validation(tmp_path: Path) -> None:
    assert list_named_presets(tmp_path) == []

    # Invalid names must be rejected
    for bad in ("", "   ", "../evil", "a/b", "a\\b", "foo:bar", "CON", "end."):
        with pytest.raises(ValueError):
            validate_preset_name(bad)

    cfg_a = AppConfig(
        ocr_language="ja-JP",
        preview_layout="horizontal",
        default_region=CaptureRegion(10, 20, 300, 100),
    )
    cfg_b = AppConfig(ocr_language="zh-Hant-TW", preview_layout="raw_only")

    saved_a = save_named_preset("  遊戲A 字幕  ", cfg_a, config_dir=tmp_path)
    saved_b = save_named_preset("動畫設定", cfg_b, config_dir=tmp_path)

    assert saved_a.parent == get_presets_dir(tmp_path)
    assert saved_a.name == "遊戲A 字幕.json"
    assert saved_b.name == "動畫設定.json"
    assert list_named_presets(tmp_path) == ["動畫設定", "遊戲A 字幕"]

    loaded_a = load_named_preset("遊戲A 字幕", config_dir=tmp_path)
    assert loaded_a == cfg_a

    assert delete_named_preset("遊戲A 字幕", config_dir=tmp_path) is True
    assert delete_named_preset("遊戲A 字幕", config_dir=tmp_path) is False
    assert list_named_presets(tmp_path) == ["動畫設定"]
