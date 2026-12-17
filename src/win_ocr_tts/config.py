"""Configuration dataclasses and JSON persistence for win-ocr-tts."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

VALID_FILTER_MODES = (
    "none",
    "white_text",
    "black_text",
    "target_color",
    "target_color_hsv",
)
VALID_PREVIEW_LAYOUTS = ("horizontal", "vertical", "raw_only", "processed_only")
VALID_TTS_ENGINES = ("edge", "winrt")
DEFAULT_EDGE_VOICE_ID = "zh-CN-XiaoxiaoNeural"
MAX_TARGET_COLORS = 8


def rgb_to_hsv_int(r: int, g: int, b: int) -> tuple[int, int, int]:
    """Convert 8-bit RGB (0..255) to integer HSV: H in 0..359, S in 0..100, V in 0..100."""
    rc = _clamp_int(r, 0, 255) / 255.0
    gc = _clamp_int(g, 0, 255) / 255.0
    bc = _clamp_int(b, 0, 255) / 255.0
    max_c = max(rc, gc, bc)
    min_c = min(rc, gc, bc)
    delta = max_c - min_c

    v = int(round(max_c * 100.0))
    s = 0 if max_c <= 0.0 else int(round((delta / max_c) * 100.0))

    if delta <= 0.0:
        h = 0
    elif max_c == rc:
        h = int(round(60.0 * (((gc - bc) / delta) % 6.0))) % 360
    elif max_c == gc:
        h = int(round(60.0 * (((bc - rc) / delta) + 2.0))) % 360
    else:
        h = int(round(60.0 * (((rc - gc) / delta) + 4.0))) % 360

    return (h, max(0, min(100, s)), max(0, min(100, v)))


def rgb_luma_int(r: int, g: int, b: int) -> int:
    """Return ITU-R BT.601 perceived brightness (0..255) for an 8-bit RGB color."""
    rc = _clamp_int(r, 0, 255)
    gc = _clamp_int(g, 0, 255)
    bc = _clamp_int(b, 0, 255)
    return (299 * rc + 587 * gc + 114 * bc + 500) // 1000


def rgb_chroma_int(r: int, g: int, b: int) -> int:
    """Return RGB chroma max(R,G,B) - min(R,G,B) (0..255)."""
    rc = _clamp_int(r, 0, 255)
    gc = _clamp_int(g, 0, 255)
    bc = _clamp_int(b, 0, 255)
    return max(rc, gc, bc) - min(rc, gc, bc)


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
class TargetColorRule:
    """One shared custom target color with independent RGB and HSV filter tuning."""

    rgb: tuple[int, int, int] = (255, 255, 255)
    # RGB mode ("target_color") per-color parameters
    rgb_tolerance: int = 45
    rgb_min_brightness: int = 0
    rgb_max_brightness: int = 255
    rgb_min_saturation: int = 0
    rgb_max_saturation: int = 255
    # HSV mode ("target_color_hsv") per-color parameters
    hsv_hue_tolerance: int = 180
    hsv_min_saturation: int = 0
    hsv_max_saturation: int = 20
    hsv_min_value: int = 80
    hsv_max_value: int = 100

    @classmethod
    def smart_hsv_defaults(
        cls, rgb: tuple[int, int, int]
    ) -> tuple[int, int, int, int, int]:
        """Derive sensible (hue_tol, min_s, max_s, min_v, max_v) from an RGB color."""
        _, s, v = rgb_to_hsv_int(*rgb)
        if s <= 15:
            # Achromatic (white / black / gray): ignore hue, keep low saturation & local V band.
            return (
                180,
                0,
                max(20, min(100, s + 15)),
                max(0, v - 20),
                min(100, v + 20),
            )
        return (
            18,
            max(15, s - 30),
            min(100, s + 30),
            max(0, v - 30),
            min(100, v + 30),
        )

    @classmethod
    def from_rgb(
        cls,
        rgb: tuple[int, int, int],
        *,
        rgb_tolerance: int = 45,
    ) -> TargetColorRule:
        clean_rgb = (
            _clamp_int(rgb[0], 0, 255),
            _clamp_int(rgb[1], 0, 255),
            _clamp_int(rgb[2], 0, 255),
        )
        hue_tol, min_s, max_s, min_v, max_v = cls.smart_hsv_defaults(clean_rgb)
        return cls(
            rgb=clean_rgb,
            rgb_tolerance=_clamp_int(rgb_tolerance, 0, 255),
            rgb_min_brightness=0,
            rgb_max_brightness=255,
            rgb_min_saturation=0,
            rgb_max_saturation=255,
            hsv_hue_tolerance=hue_tol,
            hsv_min_saturation=min_s,
            hsv_max_saturation=max_s,
            hsv_min_value=min_v,
            hsv_max_value=max_v,
        )

    def reset_rgb_defaults(self, default_tolerance: int = 45) -> None:
        self.rgb_tolerance = _clamp_int(default_tolerance, 0, 255)
        self.rgb_min_brightness = 0
        self.rgb_max_brightness = 255
        self.rgb_min_saturation = 0
        self.rgb_max_saturation = 255

    def reset_hsv_defaults(self) -> None:
        hue_tol, min_s, max_s, min_v, max_v = self.smart_hsv_defaults(self.rgb)
        self.hsv_hue_tolerance = hue_tol
        self.hsv_min_saturation = min_s
        self.hsv_max_saturation = max_s
        self.hsv_min_value = min_v
        self.hsv_max_value = max_v

    def normalized(self) -> TargetColorRule:
        clean_rgb = (
            _clamp_int(self.rgb[0], 0, 255),
            _clamp_int(self.rgb[1], 0, 255),
            _clamp_int(self.rgb[2], 0, 255),
        )
        rgb_min_b = _clamp_int(self.rgb_min_brightness, 0, 255)
        rgb_max_b = _clamp_int(self.rgb_max_brightness, 0, 255)
        if rgb_min_b > rgb_max_b:
            rgb_max_b = rgb_min_b

        rgb_min_s = _clamp_int(self.rgb_min_saturation, 0, 255)
        rgb_max_s = _clamp_int(self.rgb_max_saturation, 0, 255)
        if rgb_min_s > rgb_max_s:
            rgb_max_s = rgb_min_s

        hsv_min_s = _clamp_int(self.hsv_min_saturation, 0, 100)
        hsv_max_s = _clamp_int(self.hsv_max_saturation, 0, 100)
        if hsv_min_s > hsv_max_s:
            hsv_max_s = hsv_min_s

        hsv_min_v = _clamp_int(self.hsv_min_value, 0, 100)
        hsv_max_v = _clamp_int(self.hsv_max_value, 0, 100)
        if hsv_min_v > hsv_max_v:
            hsv_max_v = hsv_min_v

        return TargetColorRule(
            rgb=clean_rgb,
            rgb_tolerance=_clamp_int(self.rgb_tolerance, 0, 255),
            rgb_min_brightness=rgb_min_b,
            rgb_max_brightness=rgb_max_b,
            rgb_min_saturation=rgb_min_s,
            rgb_max_saturation=rgb_max_s,
            hsv_hue_tolerance=_clamp_int(self.hsv_hue_tolerance, 0, 180),
            hsv_min_saturation=hsv_min_s,
            hsv_max_saturation=hsv_max_s,
            hsv_min_value=hsv_min_v,
            hsv_max_value=hsv_max_v,
        )

    def to_dict(self) -> dict[str, Any]:
        norm = self.normalized()
        return {
            "rgb": list(norm.rgb),
            "rgb_tolerance": norm.rgb_tolerance,
            "rgb_min_brightness": norm.rgb_min_brightness,
            "rgb_max_brightness": norm.rgb_max_brightness,
            "rgb_min_saturation": norm.rgb_min_saturation,
            "rgb_max_saturation": norm.rgb_max_saturation,
            "hsv_hue_tolerance": norm.hsv_hue_tolerance,
            "hsv_min_saturation": norm.hsv_min_saturation,
            "hsv_max_saturation": norm.hsv_max_saturation,
            "hsv_min_value": norm.hsv_min_value,
            "hsv_max_value": norm.hsv_max_value,
        }

    @classmethod
    def from_dict(
        cls, data: Any, default_tolerance: int = 45
    ) -> TargetColorRule | None:
        if isinstance(data, (list, tuple)) and len(data) == 3:
            rgb = (
                _safe_int(data[0], 255),
                _safe_int(data[1], 255),
                _safe_int(data[2], 255),
            )
            return cls.from_rgb(rgb, rgb_tolerance=default_tolerance)
        if not isinstance(data, dict):
            return None
        raw_rgb = data.get("rgb")
        if not (isinstance(raw_rgb, (list, tuple)) and len(raw_rgb) == 3):
            return None
        rgb = (
            _safe_int(raw_rgb[0], 255),
            _safe_int(raw_rgb[1], 255),
            _safe_int(raw_rgb[2], 255),
        )
        defaults = cls.from_rgb(rgb, rgb_tolerance=default_tolerance)
        return cls(
            rgb=defaults.rgb,
            rgb_tolerance=_safe_int(data.get("rgb_tolerance"), defaults.rgb_tolerance),
            rgb_min_brightness=_safe_int(
                data.get("rgb_min_brightness"), defaults.rgb_min_brightness
            ),
            rgb_max_brightness=_safe_int(
                data.get("rgb_max_brightness"), defaults.rgb_max_brightness
            ),
            rgb_min_saturation=_safe_int(
                data.get("rgb_min_saturation"), defaults.rgb_min_saturation
            ),
            rgb_max_saturation=_safe_int(
                data.get("rgb_max_saturation"), defaults.rgb_max_saturation
            ),
            hsv_hue_tolerance=_safe_int(
                data.get("hsv_hue_tolerance"), defaults.hsv_hue_tolerance
            ),
            hsv_min_saturation=_safe_int(
                data.get("hsv_min_saturation"), defaults.hsv_min_saturation
            ),
            hsv_max_saturation=_safe_int(
                data.get("hsv_max_saturation"), defaults.hsv_max_saturation
            ),
            hsv_min_value=_safe_int(
                data.get("hsv_min_value"), defaults.hsv_min_value
            ),
            hsv_max_value=_safe_int(
                data.get("hsv_max_value"), defaults.hsv_max_value
            ),
        ).normalized()


@dataclass(init=False)
class ImageFilterSettings:
    """Settings for screenshot pre-processing prior to OCR."""

    mode: str = "white_text"
    white_min_brightness: int = 205
    white_max_saturation: int = 255
    black_max_brightness: int = 20
    black_max_saturation: int = 20
    color_rules: list[TargetColorRule] = field(
        default_factory=lambda: [TargetColorRule.from_rgb((255, 255, 255))]
    )
    color_tolerance: int = 45

    def __init__(
        self,
        mode: str = "white_text",
        white_min_brightness: int = 205,
        white_max_saturation: int = 255,
        black_max_brightness: int = 20,
        black_max_saturation: int = 20,
        color_rules: list[TargetColorRule] | None = None,
        color_tolerance: int = 45,
        target_colors: list[tuple[int, int, int]] | None = None,
    ) -> None:
        self.mode = mode
        self.white_min_brightness = white_min_brightness
        self.white_max_saturation = white_max_saturation
        self.black_max_brightness = black_max_brightness
        self.black_max_saturation = black_max_saturation
        self.color_tolerance = color_tolerance
        if color_rules is not None:
            self.color_rules = list(color_rules)
        elif target_colors is not None:
            self.color_rules = [
                TargetColorRule.from_rgb(rgb, rgb_tolerance=color_tolerance)
                for rgb in target_colors
            ]
        else:
            self.color_rules = [
                TargetColorRule.from_rgb((255, 255, 255), rgb_tolerance=color_tolerance)
            ]

    @property
    def target_colors(self) -> list[tuple[int, int, int]]:
        """Return the shared list of (R, G, B) tuples for compatibility."""
        return [rule.rgb for rule in self.color_rules]

    @property
    def target_rgb(self) -> tuple[int, int, int]:
        """Return the primary (first) target RGB color for compatibility."""
        if self.color_rules:
            return self.color_rules[0].rgb
        return (255, 255, 255)

    def normalized(self) -> ImageFilterSettings:
        mode = self.mode if self.mode in VALID_FILTER_MODES else "white_text"
        tol = _clamp_int(self.color_tolerance, 0, 255)
        cleaned_rules: list[TargetColorRule] = []
        seen_rgbs: set[tuple[int, int, int]] = set()
        for item in self.color_rules:
            if len(cleaned_rules) >= MAX_TARGET_COLORS:
                break
            if isinstance(item, TargetColorRule):
                rule = item.normalized()
            elif isinstance(item, (list, tuple)) and len(item) == 3:
                rule = TargetColorRule.from_rgb(
                    (int(item[0]), int(item[1]), int(item[2])),
                    rgb_tolerance=tol,
                )
            else:
                continue
            if rule.rgb not in seen_rgbs:
                seen_rgbs.add(rule.rgb)
                cleaned_rules.append(rule)
        return ImageFilterSettings(
            mode=mode,
            white_min_brightness=_clamp_int(self.white_min_brightness, 0, 255),
            white_max_saturation=_clamp_int(self.white_max_saturation, 0, 255),
            black_max_brightness=_clamp_int(self.black_max_brightness, 0, 255),
            black_max_saturation=_clamp_int(self.black_max_saturation, 0, 255),
            color_rules=cleaned_rules,
            color_tolerance=tol,
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> ImageFilterSettings:
        if not isinstance(data, dict):
            return cls()
        defaults = cls()
        tol = _clamp_int(
            _safe_int(data.get("color_tolerance"), defaults.color_tolerance), 0, 255
        )

        parsed_rules: list[TargetColorRule] = []
        if "color_rules" in data and isinstance(data["color_rules"], list):
            for entry in data["color_rules"]:
                rule = TargetColorRule.from_dict(entry, default_tolerance=tol)
                if rule is not None:
                    parsed_rules.append(rule)
        elif "target_colors" in data and isinstance(data["target_colors"], list):
            for entry in data["target_colors"]:
                rule = TargetColorRule.from_dict(entry, default_tolerance=tol)
                if rule is not None:
                    parsed_rules.append(rule)
        elif "target_rgb" in data:
            # Backward compatibility with legacy single target_rgb configs
            rule = TargetColorRule.from_dict(data["target_rgb"], default_tolerance=tol)
            if rule is not None:
                parsed_rules.append(rule)
        else:
            parsed_rules = [
                TargetColorRule.from_rgb((255, 255, 255), rgb_tolerance=tol)
            ]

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
            color_rules=parsed_rules,
            color_tolerance=tol,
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
        payload["image_filter"]["color_rules"] = [
            rule.to_dict() for rule in self.image_filter.color_rules
        ]
        payload["image_filter"]["target_colors"] = [
            list(rule.rgb) for rule in self.image_filter.color_rules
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
