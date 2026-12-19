"""Unit tests for Before/After screenshot archiving and bounded auto-save cleanup."""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image

from win_ocr_tts.capture_archive import (
    clear_auto_captures,
    get_auto_capture_stats,
    prune_auto_captures,
    resolve_capture_save_dir,
    save_capture_pair,
)
from win_ocr_tts.config import ColorFilterRule, ImageFilterSettings


def _make_sample_image(seed: int, size: tuple[int, int] = (160, 80)) -> Image.Image:
    rng = np.random.default_rng(seed)
    arr = rng.integers(0, 256, size=(size[1], size[0], 3), dtype=np.uint8)
    return Image.fromarray(arr, mode="RGB")


def test_save_capture_pair_writes_lossless_pngs_metadata_and_unique_stems(
    tmp_path: Path,
) -> None:
    before = _make_sample_image(1, (80, 40))
    after = Image.new("RGB", (80, 40), (255, 255, 255))
    flt = ImageFilterSettings(
        color_rules=[ColorFilterRule.from_rgb((10, 20, 30), mode="rgb")]
    )
    ts = datetime(2026, 12, 19, 3, 45, 12, 123000)

    b1 = save_capture_pair(
        tmp_path,
        before,
        after,
        source="auto",
        ocr_text="辨識測試",
        ocr_language="zh-Hant-TW",
        used_fallback=True,
        filter_settings=flt,
        timestamp=ts,
    )
    # Same timestamp collision should still keep `_auto` suffix right before `_before.png`
    b2 = save_capture_pair(
        tmp_path,
        before,
        after,
        source="auto",
        ocr_text="第二次",
        timestamp=ts,
    )

    assert b1.before_path.name == "20261219_034512_123_auto_before.png"
    assert b1.after_path.name == "20261219_034512_123_auto_after.png"
    assert b1.meta_path.name == "20261219_034512_123_auto_meta.json"
    assert b2.before_path.name == "20261219_034512_123_01_auto_before.png"
    assert b1.total_bytes > 0

    assert np.array_equal(np.asarray(Image.open(b1.before_path)), np.asarray(before))
    assert np.array_equal(np.asarray(Image.open(b1.after_path)), np.asarray(after))

    meta = json.loads(b1.meta_path.read_text(encoding="utf-8"))
    assert meta["source"] == "auto"
    assert meta["ocr_text"] == "辨識測試"
    assert meta["ocr_language"] == "zh-Hant-TW"
    assert meta["used_fallback"] is True
    assert meta["before_size"] == [80, 40]
    assert meta["after_size"] == [80, 40]
    assert len(meta["image_filter"]["color_rules"]) == 1

    count, total_bytes = get_auto_capture_stats(tmp_path)
    assert count == 2
    assert total_bytes == b1.total_bytes + b2.total_bytes


def test_prune_auto_captures_by_count_and_bytes_preserves_manual(tmp_path: Path) -> None:
    manual = save_capture_pair(
        tmp_path,
        _make_sample_image(100, (120, 60)),
        _make_sample_image(101, (120, 60)),
        source="manual",
        ocr_text="手動保存不可刪",
    )

    autos = []
    base_time = 1_700_000_000.0
    for i in range(5):
        bundle = save_capture_pair(
            tmp_path,
            _make_sample_image(i * 2, (120, 60)),
            _make_sample_image(i * 2 + 1, (120, 60)),
            source="auto",
            ocr_text=f"auto-{i}",
            timestamp=datetime(2026, 12, 19, 3, 45, i),
        )
        # Ensure deterministic increasing mtime
        t = base_time + i * 10.0
        for p in (bundle.before_path, bundle.after_path, bundle.meta_path):
            os.utime(p, (t, t))
        autos.append(bundle)

    # 1. Prune by max_count=3 -> drops oldest 2 auto bundles, preserves manual
    removed, removed_bytes = prune_auto_captures(tmp_path, max_count=3, max_mb=100)
    assert removed == 2
    assert removed_bytes > 0
    assert not autos[0].before_path.exists()
    assert not autos[1].before_path.exists()
    assert autos[2].before_path.exists()
    assert autos[3].before_path.exists()
    assert autos[4].before_path.exists()
    assert manual.before_path.exists()

    # 2. Prune by tight max_bytes -> keeps only newest 1 auto bundle
    one_size = autos[4].total_bytes
    removed2, _ = prune_auto_captures(
        tmp_path, max_count=50, max_bytes=one_size + 100
    )
    assert removed2 == 2
    assert not autos[2].before_path.exists()
    assert not autos[3].before_path.exists()
    assert autos[4].before_path.exists()
    assert manual.before_path.exists()


def test_clear_auto_captures_preserves_manual_and_other_files(tmp_path: Path) -> None:
    unrelated = tmp_path / "notes.txt"
    unrelated.write_text("keep me", encoding="utf-8")

    manual = save_capture_pair(
        tmp_path,
        _make_sample_image(1, (40, 20)),
        _make_sample_image(2, (40, 20)),
        source="manual",
    )
    auto1 = save_capture_pair(
        tmp_path,
        _make_sample_image(3, (40, 20)),
        _make_sample_image(4, (40, 20)),
        source="auto",
        timestamp=datetime(2026, 12, 19, 4, 0, 1),
    )
    auto2 = save_capture_pair(
        tmp_path,
        _make_sample_image(5, (40, 20)),
        _make_sample_image(6, (40, 20)),
        source="auto",
        timestamp=datetime(2026, 12, 19, 4, 0, 2),
    )

    removed, freed = clear_auto_captures(tmp_path)
    assert removed == 2
    assert freed == auto1.total_bytes + auto2.total_bytes
    assert get_auto_capture_stats(tmp_path) == (0, 0)
    assert manual.before_path.exists()
    assert manual.after_path.exists()
    assert manual.meta_path.exists()
    assert unrelated.exists()


def test_resolve_capture_save_dir_uses_default_or_custom(tmp_path: Path) -> None:
    assert resolve_capture_save_dir("", config_dir=tmp_path) == tmp_path / "captures"
    custom = tmp_path / "my_debug_shots"
    assert resolve_capture_save_dir(str(custom), config_dir=tmp_path) == custom
