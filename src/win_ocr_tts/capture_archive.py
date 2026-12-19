"""Lossless Before/After screenshot archiving and bounded auto-save cleanup."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image

from .config import ImageFilterSettings, get_default_config_path

_AUTO_SUFFIXES = ("_auto_before.png", "_auto_after.png", "_auto_meta.json")


@dataclass
class SavedCaptureBundle:
    """Paths and size metadata for a saved Before/After capture pair."""

    before_path: Path
    after_path: Path
    meta_path: Path
    stem: str
    total_bytes: int


def get_default_capture_save_dir(config_dir: Path | None = None) -> Path:
    """Return the default directory for auto-saved debug Before/After captures."""
    base = config_dir if config_dir is not None else get_default_config_path().parent
    return base / "captures"


def resolve_capture_save_dir(
    configured_dir: str,
    config_dir: Path | None = None,
) -> Path:
    """Resolve user-configured capture directory or fall back to the default path."""
    cleaned = (configured_dir or "").strip()
    if cleaned:
        return Path(cleaned).expanduser()
    return get_default_capture_save_dir(config_dir=config_dir)


def _unique_stem(save_dir: Path, base_prefix: str, tag: str) -> str:
    candidate = f"{base_prefix}_{tag}"
    counter = 1
    while (
        (save_dir / f"{candidate}_before.png").exists()
        or (save_dir / f"{candidate}_after.png").exists()
        or (save_dir / f"{candidate}_meta.json").exists()
    ):
        candidate = f"{base_prefix}_{counter:02d}_{tag}"
        counter += 1
    return candidate


def save_capture_pair(
    save_dir: Path,
    before_image: Image.Image,
    after_image: Image.Image | None,
    *,
    source: str = "manual",
    ocr_text: str = "",
    ocr_language: str = "",
    used_fallback: bool = False,
    filter_settings: ImageFilterSettings | None = None,
    timestamp: datetime | None = None,
) -> SavedCaptureBundle:
    """Save lossless before/after PNGs plus JSON metadata into ``save_dir``."""
    tag = "auto" if source == "auto" else "manual"
    now = timestamp or datetime.now()
    ms = now.microsecond // 1000
    base_prefix = f"{now.strftime('%Y%m%d_%H%M%S')}_{ms:03d}"

    save_dir.mkdir(parents=True, exist_ok=True)
    stem = _unique_stem(save_dir, base_prefix, tag)

    before_rgb = before_image if before_image.mode == "RGB" else before_image.convert("RGB")
    after_src = after_image if after_image is not None else before_rgb
    after_rgb = after_src if after_src.mode == "RGB" else after_src.convert("RGB")

    before_path = save_dir / f"{stem}_before.png"
    after_path = save_dir / f"{stem}_after.png"
    meta_path = save_dir / f"{stem}_meta.json"

    before_rgb.save(before_path, format="PNG")
    after_rgb.save(after_path, format="PNG")

    filter_payload: dict[str, Any] | None = None
    if filter_settings is not None:
        norm = filter_settings.normalized()
        filter_payload = {
            "color_rules": [rule.to_dict() for rule in norm.color_rules],
        }

    meta_payload = {
        "saved_at": now.isoformat(timespec="milliseconds"),
        "source": tag,
        "before_file": before_path.name,
        "after_file": after_path.name,
        "before_size": [before_rgb.width, before_rgb.height],
        "after_size": [after_rgb.width, after_rgb.height],
        "ocr_text": ocr_text,
        "ocr_language": ocr_language,
        "used_fallback": bool(used_fallback),
        "image_filter": filter_payload,
    }
    meta_path.write_text(
        json.dumps(meta_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    total_bytes = sum(
        p.stat().st_size for p in (before_path, after_path, meta_path) if p.exists()
    )
    return SavedCaptureBundle(
        before_path=before_path,
        after_path=after_path,
        meta_path=meta_path,
        stem=stem,
        total_bytes=total_bytes,
    )


def _list_auto_bundles(save_dir: Path) -> list[tuple[float, str, list[Path], int]]:
    """Group auto-saved capture files by stem, sorted oldest-first."""
    if not save_dir.is_dir():
        return []

    groups: dict[str, list[Path]] = {}
    for entry in save_dir.iterdir():
        if not entry.is_file():
            continue
        name = entry.name
        stem_key: str | None = None
        for suffix in _AUTO_SUFFIXES:
            if name.endswith(suffix):
                stem_key = name[: -len(suffix)]
                break
        if stem_key is not None:
            groups.setdefault(stem_key, []).append(entry)

    bundles: list[tuple[float, str, list[Path], int]] = []
    for stem_key, files in groups.items():
        mtimes: list[float] = []
        size_sum = 0
        for f in files:
            try:
                st = f.stat()
            except OSError:
                continue
            mtimes.append(st.st_mtime)
            size_sum += st.st_size
        if mtimes:
            bundles.append((min(mtimes), stem_key, files, size_sum))

    bundles.sort(key=lambda item: (item[0], item[1]))
    return bundles


def get_auto_capture_stats(save_dir: Path) -> tuple[int, int]:
    """Return ``(bundle_count, total_bytes)`` of auto-saved captures in ``save_dir``."""
    bundles = _list_auto_bundles(save_dir)
    return len(bundles), sum(item[3] for item in bundles)


def prune_auto_captures(
    save_dir: Path,
    *,
    max_count: int = 50,
    max_mb: int = 100,
    max_bytes: int | None = None,
) -> tuple[int, int]:
    """Delete oldest auto-saved capture bundles exceeding count or disk-space caps.

    Manual saves (``*_manual_*``) and unrelated files in ``save_dir`` are never touched.
    Returns ``(removed_bundles, removed_bytes)``.
    """
    bundles = _list_auto_bundles(save_dir)
    if not bundles:
        return 0, 0

    count_limit = max(1, int(max_count))
    byte_limit = (
        max(1, int(max_bytes))
        if max_bytes is not None
        else max(1, int(max_mb)) * 1024 * 1024
    )

    total_bytes = sum(item[3] for item in bundles)
    removed_bundles = 0
    removed_bytes = 0

    idx = 0
    remaining = len(bundles)
    while idx < len(bundles) and (
        remaining > count_limit or (remaining > 1 and total_bytes > byte_limit)
    ):
        _, _, files, bundle_bytes = bundles[idx]
        for f in files:
            try:
                f.unlink(missing_ok=True)
            except OSError:
                pass
        total_bytes -= bundle_bytes
        removed_bytes += bundle_bytes
        removed_bundles += 1
        remaining -= 1
        idx += 1

    return removed_bundles, removed_bytes


def clear_auto_captures(save_dir: Path) -> tuple[int, int]:
    """Delete all auto-saved capture bundles in ``save_dir`` (keeps manual saves intact).

    Returns ``(removed_bundles, removed_bytes)``.
    """
    bundles = _list_auto_bundles(save_dir)
    removed_bundles = 0
    removed_bytes = 0
    for _, _, files, bundle_bytes in bundles:
        for f in files:
            try:
                f.unlink(missing_ok=True)
            except OSError:
                pass
        removed_bundles += 1
        removed_bytes += bundle_bytes
    return removed_bundles, removed_bytes
