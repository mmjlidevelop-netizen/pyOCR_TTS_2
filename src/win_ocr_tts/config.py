"""Configuration dataclasses and JSON persistence for win-ocr-tts."""

from __future__ import annotations

import json
import os
import sys
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

VALID_COLOR_RULE_MODES = ("rgb", "hsv")
VALID_PREVIEW_LAYOUTS = ("horizontal", "vertical", "raw_only", "processed_only")
VALID_TTS_ENGINES = ("edge", "winrt")
DEFAULT_EDGE_VOICE_ID = "zh-CN-XiaoxiaoNeural"
DEFAULT_RULE_ID = "default-white"


def new_rule_id() -> str:
    """Generate a short unique identifier for a ColorFilterRule."""
    return uuid.uuid4().hex[:12]


def format_rgb_hex(r: int, g: int, b: int) -> str:
    """Format an 8-bit RGB triple as uppercase #RRGGBB."""
    return (
        f"#{_clamp_int(r, 0, 255):02X}"
        f"{_clamp_int(g, 0, 255):02X}"
        f"{_clamp_int(b, 0, 255):02X}"
    )


def parse_hex_rgb(text: str) -> tuple[int, int, int] | None:
    """Parse '#RRGGBB' or 'RRGGBB' (or 3-digit '#RGB') into an (R, G, B) tuple."""
    raw = str(text or "").strip().lstrip("#")
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    if len(raw) != 6:
        return None
    try:
        return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))
    except ValueError:
        return None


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
class ColorFilterRule:
    """One custom color rule that independently uses either RGB or HSV filtering."""

    id: str = field(default_factory=new_rule_id)
    rgb: tuple[int, int, int] = (255, 255, 255)
    enabled: bool = True
    mode: str = "rgb"  # "rgb" or "hsv"
    # RGB mode parameters
    rgb_tolerance: int = 45
    rgb_min_brightness: int = 0
    rgb_max_brightness: int = 255
    rgb_min_saturation: int = 0
    rgb_max_saturation: int = 255
    # HSV mode parameters
    hsv_hue_tolerance: int = 180
    hsv_min_saturation: int = 0
    hsv_max_saturation: int = 20
    hsv_min_value: int = 80
    hsv_max_value: int = 100

    @property
    def hex_code(self) -> str:
        return format_rgb_hex(*self.rgb)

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
        mode: str = "rgb",
        enabled: bool = True,
        rgb_tolerance: int = 45,
        rule_id: str | None = None,
    ) -> ColorFilterRule:
        clean_rgb = (
            _clamp_int(rgb[0], 0, 255),
            _clamp_int(rgb[1], 0, 255),
            _clamp_int(rgb[2], 0, 255),
        )
        clean_mode = mode if mode in VALID_COLOR_RULE_MODES else "rgb"
        hue_tol, min_s, max_s, min_v, max_v = cls.smart_hsv_defaults(clean_rgb)
        return cls(
            id=str(rule_id).strip() if rule_id else new_rule_id(),
            rgb=clean_rgb,
            enabled=bool(enabled),
            mode=clean_mode,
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

    def duplicate(self) -> ColorFilterRule:
        """Clone this rule with a brand-new unique id."""
        norm = self.normalized()
        return ColorFilterRule(
            id=new_rule_id(),
            rgb=norm.rgb,
            enabled=norm.enabled,
            mode=norm.mode,
            rgb_tolerance=norm.rgb_tolerance,
            rgb_min_brightness=norm.rgb_min_brightness,
            rgb_max_brightness=norm.rgb_max_brightness,
            rgb_min_saturation=norm.rgb_min_saturation,
            rgb_max_saturation=norm.rgb_max_saturation,
            hsv_hue_tolerance=norm.hsv_hue_tolerance,
            hsv_min_saturation=norm.hsv_min_saturation,
            hsv_max_saturation=norm.hsv_max_saturation,
            hsv_min_value=norm.hsv_min_value,
            hsv_max_value=norm.hsv_max_value,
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

    def normalized(self) -> ColorFilterRule:
        clean_id = str(self.id or "").strip() or new_rule_id()
        clean_rgb = (
            _clamp_int(self.rgb[0], 0, 255),
            _clamp_int(self.rgb[1], 0, 255),
            _clamp_int(self.rgb[2], 0, 255),
        )
        clean_mode = (
            self.mode if self.mode in VALID_COLOR_RULE_MODES else "rgb"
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

        return ColorFilterRule(
            id=clean_id,
            rgb=clean_rgb,
            enabled=bool(self.enabled),
            mode=clean_mode,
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
            "id": norm.id,
            "rgb": list(norm.rgb),
            "enabled": norm.enabled,
            "mode": norm.mode,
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
    def from_dict(cls, data: Any) -> ColorFilterRule | None:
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
        raw_id = str(data.get("id") or "").strip() or None
        defaults = cls.from_rgb(rgb, rule_id=raw_id)
        return cls(
            id=defaults.id,
            rgb=defaults.rgb,
            enabled=bool(data.get("enabled", defaults.enabled)),
            mode=str(data.get("mode", defaults.mode)).strip().lower(),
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


@dataclass
class ImageFilterSettings:
    """Settings for screenshot pre-processing prior to OCR (always custom RGB/HSV color filter)."""

    color_rules: list[ColorFilterRule] = field(
        default_factory=lambda: [
            ColorFilterRule.from_rgb((255, 255, 255), rule_id=DEFAULT_RULE_ID)
        ]
    )

    def normalized(self) -> ImageFilterSettings:
        cleaned_rules: list[ColorFilterRule] = []
        seen_ids: set[str] = set()
        for item in self.color_rules:
            if not isinstance(item, ColorFilterRule):
                continue
            rule = item.normalized()
            if rule.id in seen_ids:
                rule.id = new_rule_id()
            seen_ids.add(rule.id)
            cleaned_rules.append(rule)
        return ImageFilterSettings(color_rules=cleaned_rules)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> ImageFilterSettings:
        if not isinstance(data, dict):
            return cls()
        raw_rules = data.get("color_rules")
        if isinstance(raw_rules, list):
            parsed_rules: list[ColorFilterRule] = []
            for entry in raw_rules:
                rule = ColorFilterRule.from_dict(entry)
                if rule is not None:
                    parsed_rules.append(rule)
        else:
            parsed_rules = [
                ColorFilterRule.from_rgb((255, 255, 255), rule_id=DEFAULT_RULE_ID)
            ]
        return cls(color_rules=parsed_rules).normalized()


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
class CaptureArchiveSettings:
    """Before/After screenshot archive & auto-save debug settings."""

    auto_save: bool = False
    save_dir: str = ""
    max_count: int = 50
    max_mb: int = 100
    last_manual_dir: str = ""

    def normalized(self) -> CaptureArchiveSettings:
        return CaptureArchiveSettings(
            auto_save=bool(self.auto_save),
            save_dir=str(self.save_dir or "").strip(),
            max_count=_clamp_int(self.max_count, 1, 1000),
            max_mb=_clamp_int(self.max_mb, 5, 2048),
            last_manual_dir=str(self.last_manual_dir or "").strip(),
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> CaptureArchiveSettings:
        if not isinstance(data, dict):
            return cls()
        defaults = cls()
        return cls(
            auto_save=bool(data.get("auto_save", defaults.auto_save)),
            save_dir=str(data.get("save_dir", defaults.save_dir)),
            max_count=_clamp_int(
                data.get("max_count", defaults.max_count), 1, 1000
            ),
            max_mb=_clamp_int(data.get("max_mb", defaults.max_mb), 5, 2048),
            last_manual_dir=str(
                data.get("last_manual_dir", defaults.last_manual_dir)
            ),
        ).normalized()


@dataclass
class AppConfig:
    """Top-level persistent application configuration."""

    ocr_language: str = ""
    clean_cjk_spaces: bool = True
    tts: TtsSettings = field(default_factory=TtsSettings)
    image_filter: ImageFilterSettings = field(default_factory=ImageFilterSettings)
    hotkeys: HotkeySettings = field(default_factory=HotkeySettings)
    capture_archive: CaptureArchiveSettings = field(
        default_factory=CaptureArchiveSettings
    )
    default_region: CaptureRegion | None = None
    minimize_to_tray: bool = True
    start_minimized: bool = False
    preview_layout: str = "vertical"

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["image_filter"]["color_rules"] = [
            rule.to_dict() for rule in self.image_filter.color_rules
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
            capture_archive=CaptureArchiveSettings.from_dict(
                data.get("capture_archive")
            ),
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


_PRESET_FORBIDDEN_CHARS = set('<>:"/\\|?*')
_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def get_presets_dir(config_dir: Path | None = None) -> Path:
    """Return the system-managed directory for named configuration presets."""
    base = config_dir if config_dir is not None else get_default_config_path().parent
    return base / "presets"


def validate_preset_name(name: str) -> str:
    """Validate and normalize a user-entered preset name for safe cross-platform storage."""
    cleaned = (name or "").strip()
    if not cleaned:
        raise ValueError("請輸入設定名稱。")
    if len(cleaned) > 64:
        raise ValueError("設定名稱不可超過 64 個字元。")
    if cleaned in {".", ".."} or cleaned.endswith("."):
        raise ValueError("設定名稱不可為 '.'、'..' 或以 '.' 結尾。")
    if any(ord(ch) < 32 or ch in _PRESET_FORBIDDEN_CHARS for ch in cleaned):
        raise ValueError('設定名稱不可包含 / \\ : * ? " < > | 或控制字元。')
    if cleaned.upper() in _WINDOWS_RESERVED_NAMES:
        raise ValueError(f"設定名稱不可使用系統保留字：{cleaned}")
    return cleaned


def get_preset_path(name: str, config_dir: Path | None = None) -> Path:
    """Return the validated JSON file path for a named preset inside the system presets folder."""
    clean = validate_preset_name(name)
    presets_dir = get_presets_dir(config_dir)
    target = presets_dir / f"{clean}.json"
    if target.resolve().parent != presets_dir.resolve():
        raise ValueError("無效的設定名稱路徑。")
    return target


def list_named_presets(config_dir: Path | None = None) -> list[str]:
    """Return sorted names of all saved presets in the system presets directory."""
    presets_dir = get_presets_dir(config_dir)
    if not presets_dir.is_dir():
        return []
    names = [
        entry.stem
        for entry in presets_dir.iterdir()
        if entry.is_file() and entry.suffix.lower() == ".json" and entry.stem
    ]
    names.sort(key=lambda s: s.casefold())
    return names


def save_named_preset(
    name: str,
    config: AppConfig,
    config_dir: Path | None = None,
) -> Path:
    """Save ``config`` as a named preset inside the system presets directory."""
    target = get_preset_path(name, config_dir=config_dir)
    return save_config(config, target)


def load_named_preset(name: str, config_dir: Path | None = None) -> AppConfig:
    """Load a named preset strictly from the system presets directory."""
    target = get_preset_path(name, config_dir=config_dir)
    return load_config_strict(target)


def delete_named_preset(name: str, config_dir: Path | None = None) -> bool:
    """Delete a named preset from the system presets directory. Returns True if removed."""
    target = get_preset_path(name, config_dir=config_dir)
    if not target.is_file():
        return False
    target.unlink()
    return True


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
