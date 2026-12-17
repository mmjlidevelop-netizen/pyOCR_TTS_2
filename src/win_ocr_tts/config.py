"""Configuration dataclasses and JSON persistence for win-ocr-tts."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

VALID_FILTER_MODES = ("none", "white_text", "black_text", "target_color")
VALID_PREVIEW_LAYOUTS = ("horizontal", "vertical", "raw_only", "processed_only")
VALID_TTS_ENGINES = ("edge", "winrt")
DEFAULT_EDGE_VOICE_ID = "zh-CN-XiaoxiaoNeural"
MAX_TARGET_COLORS = 8


@dataclass
class CaptureRegion:
    """Physical screen coordinates for a rectangular capture region."""

    left: int
    top: int
    width: int
    height: int

    def is_valid(self) -> bool:
        return self.width > 0 and self.height > 0

    def to_mss_monitor(self) -> dict[str, int]:
        return {
            "left": int(self.left),
            "top": int(self.top),
            "width": int(self.width),
            "height": int(self.height),
        }

    def format_label(self) -> str:
        return f"({self.left}, {self.top}) {self.width} × {self.height}"

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> CaptureRegion | None:
        if not isinstance(data, dict):
            return None
        try:
            region = cls(
                left=int(data["left"]),
                top=int(data["top"]),
                width=int(data["width"]),
                height=int(data["height"]),
            )
        except (KeyError, TypeError, ValueError):
            return None
        return region if region.is_valid() else None


@dataclass
class TtsSettings:
    """Settings for Text-to-Speech (Microsoft Edge Neural TTS & Windows WinRT offline TTS)."""

    engine: str = "edge"
    voice_id: str = ""
    edge_voice_id: str = DEFAULT_EDGE_VOICE_ID
    rate: float = 1.0
    pitch: float = 1.0
    volume: float = 1.0
    auto_speak: bool = True
    interrupt_previous: bool = True

    def normalized(self) -> TtsSettings:
        engine = str(self.engine or "edge").strip().lower()
        if engine not in VALID_TTS_ENGINES:
            engine = "edge"
        edge_voice = str(self.edge_voice_id or "").strip() or DEFAULT_EDGE_VOICE_ID
        return TtsSettings(
            engine=engine,
            voice_id=str(self.voice_id or ""),
            edge_voice_id=edge_voice,
            rate=max(0.5, min(3.0, float(self.rate))),
            pitch=max(0.5, min(2.0, float(self.pitch))),
            volume=max(0.0, min(1.0, float(self.volume))),
            auto_speak=bool(self.auto_speak),
            interrupt_previous=bool(self.interrupt_previous),
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> TtsSettings:
        if not isinstance(data, dict):
            return cls()
        defaults = cls()
        return cls(
            engine=str(data.get("engine", defaults.engine)),
            voice_id=str(data.get("voice_id", defaults.voice_id)),
            edge_voice_id=str(data.get("edge_voice_id", defaults.edge_voice_id)),
            rate=_safe_float(data.get("rate"), defaults.rate),
            pitch=_safe_float(data.get("pitch"), defaults.pitch),
            volume=_safe_float(data.get("volume"), defaults.volume),
            auto_speak=bool(data.get("auto_speak", defaults.auto_speak)),
            interrupt_previous=bool(
                data.get("interrupt_previous", defaults.interrupt_previous)
            ),
        ).normalized()


@dataclass
class ImageFilterSettings:
    """Settings for screenshot pre-processing prior to OCR."""

    mode: str = "white_text"
    white_min_brightness: int = 205
    white_max_saturation: int = 255
    black_max_brightness: int = 20
    black_max_saturation: int = 20
    target_colors: list[tuple[int, int, int]] = field(
        default_factory=lambda: [(255, 255, 255)]
    )
    color_tolerance: int = 45

    @property
    def target_rgb(self) -> tuple[int, int, int]:
        """Return the primary (first) target RGB color for compatibility."""
        if self.target_colors:
            return self.target_colors[0]
        return (255, 255, 255)

    def normalized(self) -> ImageFilterSettings:
        mode = self.mode if self.mode in VALID_FILTER_MODES else "white_text"
        cleaned_colors: list[tuple[int, int, int]] = []
        for item in self.target_colors[:MAX_TARGET_COLORS]:
            if isinstance(item, (list, tuple)) and len(item) == 3:
                rgb = (
                    _clamp_int(item[0], 0, 255),
                    _clamp_int(item[1], 0, 255),
                    _clamp_int(item[2], 0, 255),
                )
                if rgb not in cleaned_colors:
                    cleaned_colors.append(rgb)
        return ImageFilterSettings(
            mode=mode,
            white_min_brightness=_clamp_int(self.white_min_brightness, 0, 255),
            white_max_saturation=_clamp_int(self.white_max_saturation, 0, 255),
            black_max_brightness=_clamp_int(self.black_max_brightness, 0, 255),
            black_max_saturation=_clamp_int(self.black_max_saturation, 0, 255),
            target_colors=cleaned_colors,
            color_tolerance=_clamp_int(self.color_tolerance, 0, 255),
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> ImageFilterSettings:
        if not isinstance(data, dict):
            return cls()
        defaults = cls()

        parsed_colors: list[tuple[int, int, int]] = []
        if "target_colors" in data and isinstance(data["target_colors"], list):
            for entry in data["target_colors"][:MAX_TARGET_COLORS]:
                if isinstance(entry, (list, tuple)) and len(entry) == 3:
                    parsed_colors.append(
                        (
                            _safe_int(entry[0], 255),
                            _safe_int(entry[1], 255),
                            _safe_int(entry[2], 255),
                        )
                    )
        elif "target_rgb" in data:
            # Backward compatibility with legacy single target_rgb configs
            raw_rgb = data["target_rgb"]
            if isinstance(raw_rgb, (list, tuple)) and len(raw_rgb) == 3:
                parsed_colors.append(
                    (
                        _safe_int(raw_rgb[0], 255),
                        _safe_int(raw_rgb[1], 255),
                        _safe_int(raw_rgb[2], 255),
                    )
                )
        else:
            parsed_colors = list(defaults.target_colors)

        return cls(
            mode=str(data.get("mode", defaults.mode)),
            white_min_brightness=_safe_int(
                data.get("white_min_brightness"), defaults.white_min_brightness
            ),
            white_max_saturation=_safe_int(
                data.get("white_max_saturation"), defaults.white_max_saturation
            ),
            black_max_brightness=_safe_int(
                data.get("black_max_brightness"), defaults.black_max_brightness
            ),
            black_max_saturation=_safe_int(
                data.get("black_max_saturation"), defaults.black_max_saturation
            ),
            target_colors=parsed_colors,
            color_tolerance=_safe_int(
                data.get("color_tolerance"), defaults.color_tolerance
            ),
        ).normalized()


@dataclass
class HotkeySettings:
    """Global hotkey keybindings."""

    capture_region: str = "Ctrl+Alt+S"
    set_default_region: str = "Ctrl+Alt+D"
    capture_default_region: str = "Ctrl+Alt+Q"
    stop_speaking: str = "Ctrl+Alt+X"

    def as_action_map(self) -> dict[str, str]:
        return {
            "capture_region": self.capture_region.strip(),
            "set_default_region": self.set_default_region.strip(),
            "capture_default_region": self.capture_default_region.strip(),
            "stop_speaking": self.stop_speaking.strip(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> HotkeySettings:
        if not isinstance(data, dict):
            return cls()
        defaults = cls()
        return cls(
            capture_region=str(data.get("capture_region", defaults.capture_region)),
            set_default_region=str(
                data.get("set_default_region", defaults.set_default_region)
            ),
            capture_default_region=str(
                data.get("capture_default_region", defaults.capture_default_region)
            ),
            stop_speaking=str(data.get("stop_speaking", defaults.stop_speaking)),
        )


@dataclass
class AppConfig:
    """Top-level persistent application configuration."""

    ocr_language: str = ""
    clean_cjk_spaces: bool = True
    tts: TtsSettings = field(default_factory=TtsSettings)
    image_filter: ImageFilterSettings = field(default_factory=ImageFilterSettings)
    hotkeys: HotkeySettings = field(default_factory=HotkeySettings)
    default_region: CaptureRegion | None = None
    minimize_to_tray: bool = True
    start_minimized: bool = False
    preview_layout: str = "vertical"

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["image_filter"]["target_colors"] = [
            list(rgb) for rgb in self.image_filter.target_colors
        ]
        return payload

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> AppConfig:
        if not isinstance(data, dict):
            return cls()
        defaults = cls()
        layout = str(data.get("preview_layout", defaults.preview_layout))
        if layout not in VALID_PREVIEW_LAYOUTS:
            layout = defaults.preview_layout
        return cls(
            ocr_language=str(data.get("ocr_language", defaults.ocr_language)),
            clean_cjk_spaces=bool(
                data.get("clean_cjk_spaces", defaults.clean_cjk_spaces)
            ),
            tts=TtsSettings.from_dict(data.get("tts")),
            image_filter=ImageFilterSettings.from_dict(data.get("image_filter")),
            hotkeys=HotkeySettings.from_dict(data.get("hotkeys")),
            default_region=CaptureRegion.from_dict(data.get("default_region")),
            minimize_to_tray=bool(
                data.get("minimize_to_tray", defaults.minimize_to_tray)
            ),
            start_minimized=bool(
                data.get("start_minimized", defaults.start_minimized)
            ),
            preview_layout=layout,
        )


def get_default_config_path() -> Path:
    """Return the per-user config.json path."""
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / "win-ocr-tts" / "config.json"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "win-ocr-tts" / "config.json"


def load_config(path: Path | None = None) -> AppConfig:
    """Load configuration from disk, returning defaults if missing or invalid."""
    cfg_path = path or get_default_config_path()
    if not cfg_path.exists():
        return AppConfig()
    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return AppConfig()
    return AppConfig.from_dict(raw)


def load_config_strict(path: Path) -> AppConfig:
    """Load configuration from an explicit file, raising errors if missing or invalid."""
    if not path.exists():
        raise FileNotFoundError(f"找不到設定檔：{path}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"設定檔格式不正確（根層必須為 JSON 物件）：{path}")
    return AppConfig.from_dict(raw)


def save_config(config: AppConfig, path: Path | None = None) -> Path:
    """Persist configuration atomically to disk."""
    cfg_path = path or get_default_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = cfg_path.with_suffix(".json.tmp")
    tmp_path.write_text(
        json.dumps(config.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(tmp_path, cfg_path)
    return cfg_path


def _clamp_int(value: Any, low: int, high: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = low
    return max(low, min(high, parsed))


def _safe_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
