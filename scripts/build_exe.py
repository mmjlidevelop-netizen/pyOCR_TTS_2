"""Build a standalone Windows executable for win-ocr-tts using PyInstaller."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENTRY_SCRIPT = ROOT / "scripts" / "pyinstaller_entry.py"
ASSET_FILE = ROOT / "src" / "win_ocr_tts" / "assets" / "color_filter_test.webp"
BUILD_DIR = ROOT / "build"
DIST_DIR = ROOT / "dist"
ICON_PATH = BUILD_DIR / "win-ocr-tts.ico"

WINRT_HIDDEN_IMPORTS = [
    "winrt",
    "winrt.runtime",
    "winrt.system",
    "winrt.windows.foundation",
    "winrt.windows.foundation.collections",
    "winrt.windows.globalization",
    "winrt.windows.graphics.imaging",
    "winrt.windows.media.core",
    "winrt.windows.media.ocr",
    "winrt.windows.media.playback",
    "winrt.windows.media.speechsynthesis",
    "winrt.windows.storage",
    "winrt.windows.storage.streams",
]


def generate_app_ico(output_path: Path) -> Path:
    """Render a multi-resolution Windows .ico matching the in-app tray icon."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    # Render crisp icons with Pillow using Segoe UI / Microsoft JhengHei Bold
    from PIL import Image, ImageDraw, ImageFont

    sizes = [16, 24, 32, 48, 64, 128, 256]
    base_size = 256
    img = Image.new("RGBA", (base_size, base_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    margin = 16
    radius = int(base_size * 0.22)
    draw.rounded_rectangle(
        (margin, margin, base_size - margin, base_size - margin),
        radius=radius,
        fill=(37, 99, 235, 255),
    )

    font = None
    for font_name in ("msjhbd.ttc", "msjh.ttc", "seguisb.ttf", "segoeui.ttf"):
        try:
            font = ImageFont.truetype(font_name, int(base_size * 0.56))
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default()

    text = "文"
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = (base_size - tw) / 2 - bbox[0]
    ty = (base_size - th) / 2 - bbox[1]
    draw.text((tx, ty), text, fill=(255, 255, 255, 255), font=font)

    img.save(output_path, format="ICO", sizes=[(s, s) for s in sizes])
    return output_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build win-ocr-tts Windows .exe")
    parser.add_argument(
        "--onefile",
        action="store_true",
        help="Bundle into a single standalone .exe (slower startup) instead of --onedir.",
    )
    parser.add_argument(
        "--console",
        action="store_true",
        help="Keep console window open for stdout/stderr debugging.",
    )
    args = parser.parse_args(argv)

    if not ASSET_FILE.is_file():
        raise FileNotFoundError(f"Missing required asset: {ASSET_FILE}")

    ico = generate_app_ico(ICON_PATH)
    sep = ";" if os.name == "nt" else ":"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile" if args.onefile else "--onedir",
        "--console" if args.console else "--windowed",
        "--name",
        "win-ocr-tts",
        "--icon",
        str(ico),
        "--paths",
        str(ROOT / "src"),
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(BUILD_DIR / "pyinstaller"),
        "--specpath",
        str(BUILD_DIR),
        "--add-data",
        f"{ASSET_FILE}{sep}win_ocr_tts/assets",
        "--collect-all",
        "winrt",
        "--collect-all",
        "edge_tts",
        "--collect-data",
        "certifi",
        "--exclude-module",
        "pytest",
        "--exclude-module",
        "tkinter",
    ]
    for mod in WINRT_HIDDEN_IMPORTS:
        cmd.extend(["--hidden-import", mod])
    cmd.append(str(ENTRY_SCRIPT))

    print("Running:", " ".join(cmd))
    res = subprocess.run(cmd, cwd=str(ROOT), check=False)
    if res.returncode != 0:
        return res.returncode

    if args.onefile:
        exe_path = DIST_DIR / "win-ocr-tts.exe"
    else:
        exe_path = DIST_DIR / "win-ocr-tts" / "win-ocr-tts.exe"
    print(f"\nBuild complete: {exe_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
