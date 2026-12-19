"""Windows 11 native offline OCR wrapper using PyWinRT (Windows.Media.Ocr)."""

from __future__ import annotations

import io
import re
import sys
from dataclasses import dataclass
from typing import Any

import numpy as np
from PIL import Image, ImageFilter

# CJK Unified Ideographs, Hiragana, Katakana, CJK punctuation & fullwidth forms
_CJK_CHAR = (
    r"[\u3000-\u303f\u3040-\u309f\u30a0-\u30ff"
    r"\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]"
)
_CJK_GAP_RE = re.compile(rf"(?<={_CJK_CHAR})[ \t]+(?={_CJK_CHAR})")


@dataclass
class OcrLanguageInfo:
    """Represents an installed Windows OCR language pack."""

    tag: str
    display_name: str


@dataclass
class OcrResult:
    """Structured result returned by Windows.Media.Ocr."""

    text: str
    lines: list[str]
    language: str
    used_fallback: bool = False


def clean_cjk_spacing(text: str) -> str:
    """Remove spurious spaces Windows OCR inserts between adjacent CJK characters."""
    cleaned_lines = [_CJK_GAP_RE.sub("", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in cleaned_lines if line)


def _estimate_ink_bbox(image: Image.Image) -> tuple[int, int, int]:
    """Estimate (ink_width, ink_height, ink_pixels) for dark text on a white/bright canvas.

    Returns ``(0, 0, 0)`` if the image does not have a bright background or has negligible ink.
    """
    arr = np.asarray(image.convert("L"), dtype=np.uint8)
    if arr.size == 0 or float(np.median(arr)) < 180.0:
        return 0, 0, 0
    dark = arr < 180
    ink_px = int(np.count_nonzero(dark))
    if ink_px < 40:
        return 0, 0, 0
    ys, xs = np.where(dark)
    x0, x1 = int(np.percentile(xs, 1)), int(np.percentile(xs, 99))
    y0, y1 = int(np.percentile(ys, 1)), int(np.percentile(ys, 99))
    return max(1, x1 - x0 + 1), max(1, y1 - y0 + 1), ink_px


def _soften_binary_for_ocr(
    image: Image.Image,
    radius: float = 0.85,
    gamma: float = 1.8,
) -> Image.Image:
    """Restore gentle anti-aliased edges on hard-thresholded text for Windows OcrEngine."""
    r = radius if image.height >= 100 else max(0.4, radius * 0.55)
    blurred = (
        np.asarray(
            image.convert("L").filter(ImageFilter.GaussianBlur(radius=r)),
            dtype=np.float32,
        )
        / 255.0
    )
    curved = np.clip((blurred ** gamma) * 255.0, 0.0, 255.0).astype(np.uint8)
    return Image.fromarray(np.stack([curved] * 3, axis=-1), mode="RGB")


def _extract_word_coverage(result: Any) -> tuple[float, float] | None:
    """Return (covered_width, covered_height) of recognized word boxes, or None if unavailable."""
    raw_lines = list(getattr(result, "lines", ()) or ())
    if not raw_lines:
        return 0.0, 0.0
    xs0: list[float] = []
    xs1: list[float] = []
    ys0: list[float] = []
    ys1: list[float] = []
    saw_words_attr = False
    for line in raw_lines:
        words = getattr(line, "words", None)
        if words is None:
            continue
        saw_words_attr = True
        for word in words:
            rect = getattr(word, "bounding_rect", None)
            if rect is None:
                continue
            x = float(getattr(rect, "x", 0.0))
            y = float(getattr(rect, "y", 0.0))
            w = float(getattr(rect, "width", 0.0))
            h = float(getattr(rect, "height", 0.0))
            xs0.append(x)
            xs1.append(x + w)
            ys0.append(y)
            ys1.append(y + h)
    if not saw_words_attr:
        return None
    if not xs0:
        return 0.0, 0.0
    return max(0.0, max(xs1) - min(xs0)), max(0.0, max(ys1) - min(ys0))


def _format_ocr_lines(result: Any, clean_cjk_spaces: bool) -> tuple[str, list[str]]:
    raw_lines = [str(line.text) for line in result.lines]
    if clean_cjk_spaces:
        lines = [clean_cjk_spacing(line) for line in raw_lines]
        lines = [line for line in lines if line]
        full_text = "\n".join(lines)
    else:
        lines = raw_lines
        full_text = str(getattr(result, "text", "\n".join(lines)))
    return full_text, lines


def _import_winrt_ocr() -> dict[str, Any]:
    """Lazily import PyWinRT OCR modules so non-Windows platforms can import & test."""
    if sys.platform != "win32":
        raise RuntimeError("Windows 原生 OCR 僅支援在 Windows 10/11 上執行。")
    try:
        from winrt.windows.globalization import Language
        from winrt.windows.graphics.imaging import BitmapDecoder
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.storage.streams import (
            DataWriter,
            InMemoryRandomAccessStream,
        )
    except ImportError as exc:
        raise RuntimeError(
            "找不到 PyWinRT OCR 套件，請先執行 `pip install -e .` 安裝依賴。"
        ) from exc

    return {
        "Language": Language,
        "BitmapDecoder": BitmapDecoder,
        "OcrEngine": OcrEngine,
        "DataWriter": DataWriter,
        "InMemoryRandomAccessStream": InMemoryRandomAccessStream,
    }


def list_ocr_languages(winrt_modules: dict[str, Any] | None = None) -> list[OcrLanguageInfo]:
    """Return all Windows OCR recognizer languages installed on this machine."""
    mods = winrt_modules or _import_winrt_ocr()
    ocr_engine_cls = mods["OcrEngine"]
    languages: list[OcrLanguageInfo] = []
    for lang in ocr_engine_cls.available_recognizer_languages:
        tag = str(getattr(lang, "language_tag", ""))
        display = str(getattr(lang, "display_name", tag))
        if tag:
            languages.append(OcrLanguageInfo(tag=tag, display_name=display))
    return languages


async def ocr_pil_image_async(
    image: Image.Image,
    language: str | None = None,
    clean_cjk_spaces: bool = True,
    winrt_modules: dict[str, Any] | None = None,
) -> OcrResult:
    """Run Windows 11 native offline OCR on an in-memory PIL Image."""
    mods = winrt_modules or _import_winrt_ocr()
    language_cls = mods["Language"]
    bitmap_decoder_cls = mods["BitmapDecoder"]
    ocr_engine_cls = mods["OcrEngine"]
    data_writer_cls = mods["DataWriter"]
    mem_stream_cls = mods["InMemoryRandomAccessStream"]

    # Guard against Windows OCR max image dimension limit (typically 2600px)
    max_dim = int(getattr(ocr_engine_cls, "max_image_dimension", 2600) or 2600)
    work_img = image.convert("RGB")
    if max(work_img.width, work_img.height) > max_dim:
        scale = max_dim / float(max(work_img.width, work_img.height))
        new_size = (
            max(1, int(work_img.width * scale)),
            max(1, int(work_img.height * scale)),
        )
        work_img = work_img.resize(new_size, Image.Resampling.LANCZOS)

    # Create OCR engine
    selected_tag = (language or "").strip()
    if selected_tag:
        lang_obj = language_cls(selected_tag)
        if not ocr_engine_cls.is_language_supported(lang_obj):
            available = ", ".join(
                str(getattr(x, "language_tag", ""))
                for x in ocr_engine_cls.available_recognizer_languages
            )
            raise RuntimeError(
                f"Windows 尚未安裝 OCR 語言包 '{selected_tag}'。"
                f"目前可用語系: {available or '無'}。"
                "請在 Windows 設定 → 時間與語言 → 語言與地區 中安裝該語言包。"
            )
        engine = ocr_engine_cls.try_create_from_language(lang_obj)
    else:
        engine = ocr_engine_cls.try_create_from_user_profile_languages()

    if engine is None:
        raise RuntimeError(
            "無法初始化 Windows OCR 引擎。請確認 Windows 系統已安裝至少一個 OCR 語言包。"
        )

    async def _recognize_once(img: Image.Image) -> tuple[Any, str, list[str]]:
        png_buf = io.BytesIO()
        img.save(png_buf, format="PNG")
        png_bytes = png_buf.getvalue()

        stream = mem_stream_cls()
        writer = data_writer_cls(stream)
        writer.write_bytes(png_bytes)
        await writer.store_async()
        await writer.flush_async()
        writer.detach_stream()
        stream.seek(0)

        decoder = await bitmap_decoder_cls.create_async(stream)
        software_bitmap = await decoder.get_software_bitmap_async()
        raw_res = await engine.recognize_async(software_bitmap)
        text, fmt_lines = _format_ocr_lines(raw_res, clean_cjk_spaces)
        return raw_res, text, fmt_lines

    result, full_text, lines = await _recognize_once(work_img)
    used_fallback = False

    # Guard against Windows OcrEngine horizontal line-layout collapse on hard-binary
    # high-contrast images (e.g. reading a full dialogue line as "" or a single radical).
    ink_w, ink_h, ink_px = _estimate_ink_bbox(work_img)
    cov = _extract_word_coverage(result)
    w_ratio = (cov[0] / max(1, ink_w)) if (cov is not None and ink_w > 0) else 1.0
    h_ratio = (cov[1] / max(1, ink_h)) if (cov is not None and ink_h > 0) else 1.0
    needs_retry = ink_px >= 80 and (
        not full_text.strip()
        or (
            cov is not None
            and (
                (ink_w >= 120 and w_ratio < 0.40)
                or (ink_h >= 120 and h_ratio < 0.30 and w_ratio < 0.50)
            )
        )
    )

    if needs_retry:
        def _score(text_val: str, res_cov: tuple[float, float] | None, scale: float) -> tuple[float, int]:
            stripped = text_val.strip()
            if not stripped:
                return (0.0, 0)
            if res_cov is None or ink_w <= 0:
                return (1.0, len(stripped))
            norm_w = (res_cov[0] / scale) / max(1, ink_w)
            return (round(norm_w, 2), len(stripped))

        pass1_score = _score(full_text, cov, 1.0)
        best_score = pass1_score
        best_text = full_text
        best_lines = lines

        candidates: list[tuple[Image.Image, float]] = [
            (_soften_binary_for_ocr(work_img, radius=0.85, gamma=1.8), 1.0)
        ]
        if work_img.width > 1200:
            ds_scale = 1200.0 / float(work_img.width)
            ds_img = work_img.resize(
                (1200, max(1, int(work_img.height * ds_scale))),
                Image.Resampling.LANCZOS,
            )
            candidates.append((ds_img, ds_scale))

        for cand_img, cand_scale in candidates:
            cand_res, cand_text, cand_lines = await _recognize_once(cand_img)
            cand_cov = _extract_word_coverage(cand_res)
            cand_score = _score(cand_text, cand_cov, cand_scale)
            if cand_score > best_score:
                best_score = cand_score
                best_text = cand_text
                best_lines = cand_lines
                used_fallback = True

        full_text = best_text
        lines = best_lines

    engine_lang = getattr(engine, "recognizer_language", None)
    used_lang = (
        str(getattr(engine_lang, "language_tag", "")) if engine_lang else selected_tag
    )

    return OcrResult(
        text=full_text,
        lines=lines,
        language=used_lang,
        used_fallback=used_fallback,
    )
