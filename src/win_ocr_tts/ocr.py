"""Windows 11 native offline OCR wrapper using PyWinRT (Windows.Media.Ocr)."""

from __future__ import annotations

import io
import re
import sys
from dataclasses import dataclass
from typing import Any

from PIL import Image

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


def clean_cjk_spacing(text: str) -> str:
    """Remove spurious spaces Windows OCR inserts between adjacent CJK characters."""
    cleaned_lines = [_CJK_GAP_RE.sub("", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in cleaned_lines if line)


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

    # Encode PIL image to PNG bytes entirely in memory
    png_buf = io.BytesIO()
    work_img.save(png_buf, format="PNG")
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
    result = await engine.recognize_async(software_bitmap)

    raw_lines = [str(line.text) for line in result.lines]
    if clean_cjk_spaces:
        lines = [clean_cjk_spacing(line) for line in raw_lines]
        lines = [line for line in lines if line]
        full_text = "\n".join(lines)
    else:
        lines = raw_lines
        full_text = str(getattr(result, "text", "\n".join(lines)))

    engine_lang = getattr(engine, "recognizer_language", None)
    used_lang = (
        str(getattr(engine_lang, "language_tag", "")) if engine_lang else selected_tag
    )

    return OcrResult(text=full_text, lines=lines, language=used_lang)
