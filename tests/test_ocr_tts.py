"""Unit tests for mocked Windows.Media.Ocr, Windows.Media.SpeechSynthesis, and WinRTWorker."""

from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from tests.test_edge_tts import (
    make_mock_edge_playback_modules,
    make_mock_edge_tts_module,
)
from win_ocr_tts.config import TtsSettings
from win_ocr_tts.ocr import clean_cjk_spacing, list_ocr_languages, ocr_pil_image_async
from win_ocr_tts.tts import WinRTTtsPlayer, list_tts_voices, select_voice
from win_ocr_tts.worker import WinRTWorker


def _make_mock_ocr_modules(recognized_lines: list[str]) -> dict[str, Any]:
    class FakeLanguage:
        def __init__(self, tag: str, display_name: str | None = None) -> None:
            self.language_tag = tag
            self.display_name = display_name or tag

    class FakeStream:
        def __init__(self) -> None:
            self.data = bytearray()
            self.position = 0

        def seek(self, pos: int) -> None:
            self.position = pos

    class FakeDataWriter:
        def __init__(self, stream: FakeStream) -> None:
            self._stream = stream

        def write_bytes(self, data: bytes) -> None:
            self._stream.data.extend(data)

        async def store_async(self) -> int:
            return len(self._stream.data)

        async def flush_async(self) -> bool:
            return True

        def detach_stream(self) -> FakeStream:
            return self._stream

    class FakeBitmapDecoder:
        @classmethod
        async def create_async(cls, stream: FakeStream) -> FakeBitmapDecoder:
            assert len(stream.data) > 0
            assert stream.position == 0
            return cls()

        async def get_software_bitmap_async(self) -> object:
            return object()

    class FakeOcrEngine:
        max_image_dimension = 2600
        available_recognizer_languages = [
            FakeLanguage("zh-Hant-TW", "中文(繁體)"),
            FakeLanguage("en-US", "English (United States)"),
        ]

        def __init__(self, lang: FakeLanguage) -> None:
            self.recognizer_language = lang

        @classmethod
        def is_language_supported(cls, lang: FakeLanguage) -> bool:
            return any(
                x.language_tag == lang.language_tag
                for x in cls.available_recognizer_languages
            )

        @classmethod
        def try_create_from_language(cls, lang: FakeLanguage) -> FakeOcrEngine:
            return cls(lang)

        @classmethod
        def try_create_from_user_profile_languages(cls) -> FakeOcrEngine:
            return cls(cls.available_recognizer_languages[0])

        async def recognize_async(self, _bitmap: object) -> Any:
            lines = [SimpleNamespace(text=line) for line in recognized_lines]
            return SimpleNamespace(lines=lines, text="\n".join(recognized_lines))

    return {
        "Language": FakeLanguage,
        "BitmapDecoder": FakeBitmapDecoder,
        "OcrEngine": FakeOcrEngine,
        "DataWriter": FakeDataWriter,
        "InMemoryRandomAccessStream": FakeStream,
    }


def _make_mock_tts_modules(records: dict[str, Any]) -> dict[str, Any]:
    fake_voices = [
        SimpleNamespace(
            id="voice-zh-tw",
            display_name="Microsoft Hanhan",
            language="zh-TW",
            gender=1,
        ),
        SimpleNamespace(
            id="voice-en-us",
            display_name="Microsoft Zira",
            language="en-US",
            gender=1,
        ),
    ]

    class FakeStream:
        content_type = "audio/wav"

        def close(self) -> None:
            records["stream_closed"] = True

    class FakeSynth:
        all_voices = fake_voices

        def __init__(self) -> None:
            self.voice = fake_voices[0]
            self.options = SimpleNamespace(
                speaking_rate=1.0, audio_pitch=1.0, audio_volume=1.0
            )

        async def synthesize_text_to_stream_async(self, text: str) -> FakeStream:
            records["spoken_text"] = text
            records["voice_id"] = self.voice.id
            records["rate"] = self.options.speaking_rate
            records["pitch"] = self.options.audio_pitch
            records["volume"] = self.options.audio_volume
            return FakeStream()

    class FakeMediaSource:
        @staticmethod
        def create_from_stream(stream: FakeStream, content_type: str) -> Any:
            return SimpleNamespace(stream=stream, content_type=content_type)

    class FakeMediaPlayer:
        def __init__(self) -> None:
            self.audio_category = None
            self.volume = 1.0
            self.source = None
            self._ended_cb = None

        def add_media_ended(self, cb: Any) -> int:
            self._ended_cb = cb
            return 1

        def add_media_failed(self, _cb: Any) -> int:
            return 2

        def remove_media_ended(self, _token: int) -> None:
            self._ended_cb = None

        def remove_media_failed(self, _token: int) -> None:
            pass

        def play(self) -> None:
            records["played"] = True
            if self._ended_cb:
                self._ended_cb(self, None)

        def pause(self) -> None:
            records["paused"] = True

        def close(self) -> None:
            records["player_closed"] = True

    return {
        "SpeechSynthesizer": FakeSynth,
        "MediaSource": FakeMediaSource,
        "MediaPlayer": FakeMediaPlayer,
        "MediaPlayerAudioCategory": SimpleNamespace(SPEECH=1),
    }


def test_clean_cjk_spacing_preserves_english_and_fixes_chinese() -> None:
    assert clean_cjk_spacing("你 好 世 界 Hello World") == "你好世界 Hello World"
    assert clean_cjk_spacing("測 試 ， 完 成 ！\n第 二 行") == "測試，完成！\n第二行"


def test_ocr_languages_and_in_memory_recognition() -> None:
    mods = _make_mock_ocr_modules(["你 好 世 界", "Hello World"])
    langs = list_ocr_languages(winrt_modules=mods)
    assert [lang.tag for lang in langs] == ["zh-Hant-TW", "en-US"]

    img = Image.new("RGB", (64, 32), color=(255, 255, 255))
    result = asyncio.run(
        ocr_pil_image_async(img, language="zh-Hant-TW", winrt_modules=mods)
    )
    assert result.text == "你好世界\nHello World"
    assert result.language == "zh-Hant-TW"


def test_ocr_unsupported_language_raises() -> None:
    mods = _make_mock_ocr_modules(["test"])
    img = Image.new("RGB", (32, 32), color=(255, 255, 255))
    with pytest.raises(RuntimeError, match="尚未安裝 OCR 語言包"):
        asyncio.run(ocr_pil_image_async(img, language="ja-JP", winrt_modules=mods))


def test_tts_voices_selection_and_playback() -> None:
    records: dict[str, Any] = {}
    mods = _make_mock_tts_modules(records)

    voices = list_tts_voices(winrt_modules=mods)
    assert len(voices) == 2
    assert voices[0].display_name == "Microsoft Hanhan"

    matched = select_voice(mods["SpeechSynthesizer"].all_voices, "en-US")
    assert matched is not None and matched.id == "voice-en-us"

    player = WinRTTtsPlayer(winrt_modules=mods)
    settings = TtsSettings(voice_id="voice-en-us", rate=1.5, pitch=1.2, volume=0.7)
    asyncio.run(player.speak_async("Hello offline TTS", settings))

    assert records["spoken_text"] == "Hello offline TTS"
    assert records["voice_id"] == "voice-en-us"
    assert records["rate"] == 1.5
    assert records["pitch"] == 1.2
    assert records["volume"] == 0.7
    assert records["played"] is True
    assert records["player_closed"] is True
    assert records["stream_closed"] is True


def test_worker_end_to_end_ocr_and_speak() -> None:
    tts_records: dict[str, Any] = {}
    ocr_mods = _make_mock_ocr_modules(["截 圖 測 試"])
    tts_mods = _make_mock_tts_modules(tts_records)

    worker = WinRTWorker(ocr_modules=ocr_mods, tts_modules=tts_mods)
    worker.start()
    try:
        done = threading.Event()
        ocr_texts: list[str] = []
        errors: list[str] = []

        worker.submit_ocr(
            image=Image.new("RGB", (40, 20), color=(0, 0, 0)),
            ocr_language="zh-Hant-TW",
            clean_cjk_spaces=True,
            tts_settings=TtsSettings(
                engine="winrt", voice_id="voice-zh-tw", auto_speak=True
            ),
            speak_after=True,
            on_ocr_done=lambda res: ocr_texts.append(res.text),
            on_tts_finished=lambda: done.set(),
            on_error=lambda err: (errors.append(err), done.set()),
        )

        assert done.wait(timeout=5.0), "Worker task timed out"
        assert not errors
        assert ocr_texts == ["截圖測試"]
        assert tts_records["spoken_text"] == "截圖測試"
    finally:
        worker.shutdown()


def test_worker_end_to_end_ocr_and_edge_tts() -> None:
    edge_records: dict[str, Any] = {}
    edge_calls: list[dict[str, Any]] = []
    ocr_mods = _make_mock_ocr_modules(["邊 緣 語 音 測 試"])
    tts_mods = _make_mock_tts_modules({})
    edge_playback_mods = make_mock_edge_playback_modules(edge_records, auto_finish=True)
    edge_tts_mod = make_mock_edge_tts_module(edge_calls)

    worker = WinRTWorker(
        ocr_modules=ocr_mods,
        tts_modules=tts_mods,
        edge_playback_modules=edge_playback_mods,
        edge_tts_module=edge_tts_mod,
    )
    worker.start()
    try:
        done = threading.Event()
        ocr_texts: list[str] = []
        errors: list[str] = []

        worker.submit_ocr(
            image=Image.new("RGB", (40, 20), color=(0, 0, 0)),
            ocr_language="zh-Hant-TW",
            clean_cjk_spaces=True,
            tts_settings=TtsSettings(
                engine="edge",
                edge_voice_id="zh-CN-XiaoxiaoNeural",
                auto_speak=True,
            ),
            speak_after=True,
            on_ocr_done=lambda res: ocr_texts.append(res.text),
            on_tts_finished=lambda: done.set(),
            on_error=lambda err: (errors.append(err), done.set()),
        )

        assert done.wait(timeout=5.0), "Worker Edge TTS task timed out"
        assert not errors
        assert ocr_texts == ["邊緣語音測試"]
        assert len(edge_calls) == 1
        assert edge_calls[0]["text"] == "邊緣語音測試"
        assert edge_calls[0]["voice"] == "zh-CN-XiaoxiaoNeural"
        assert len(edge_records["played_chunks"]) == 1
    finally:
        worker.shutdown()


def _make_sequence_ocr_modules(
    responses: list[list[tuple[str, tuple[float, float, float, float]]]],
) -> tuple[dict[str, Any], list[int]]:
    """Create mock WinRT OCR modules returning sequential word-boxed responses."""
    calls: list[int] = []

    class FakeLanguage:
        def __init__(self, tag: str, display_name: str | None = None) -> None:
            self.language_tag = tag
            self.display_name = display_name or tag

    class FakeStream:
        def __init__(self) -> None:
            self.data = bytearray()
            self.position = 0

        def seek(self, pos: int) -> None:
            self.position = pos

    class FakeDataWriter:
        def __init__(self, stream: FakeStream) -> None:
            self._stream = stream

        def write_bytes(self, data: bytes) -> None:
            self._stream.data.extend(data)

        async def store_async(self) -> int:
            return len(self._stream.data)

        async def flush_async(self) -> bool:
            return True

        def detach_stream(self) -> FakeStream:
            return self._stream

    class FakeBitmapDecoder:
        @classmethod
        async def create_async(cls, stream: FakeStream) -> FakeBitmapDecoder:
            return cls()

        async def get_software_bitmap_async(self) -> object:
            return object()

    class FakeOcrEngine:
        max_image_dimension = 2600
        available_recognizer_languages = [FakeLanguage("zh-Hant-TW", "中文(繁體)")]

        def __init__(self, lang: FakeLanguage) -> None:
            self.recognizer_language = lang

        @classmethod
        def is_language_supported(cls, lang: FakeLanguage) -> bool:
            return True

        @classmethod
        def try_create_from_language(cls, lang: FakeLanguage) -> FakeOcrEngine:
            return cls(lang)

        @classmethod
        def try_create_from_user_profile_languages(cls) -> FakeOcrEngine:
            return cls(cls.available_recognizer_languages[0])

        async def recognize_async(self, _bitmap: object) -> Any:
            idx = len(calls)
            calls.append(idx)
            spec = responses[min(idx, len(responses) - 1)]
            if not spec:
                return SimpleNamespace(lines=[], text="")
            words = [
                SimpleNamespace(
                    text=txt,
                    bounding_rect=SimpleNamespace(x=r[0], y=r[1], width=r[2], height=r[3]),
                )
                for txt, r in spec
            ]
            line_text = " ".join(txt for txt, _ in spec)
            return SimpleNamespace(
                lines=[SimpleNamespace(text=line_text, words=words)],
                text=line_text,
            )

    return (
        {
            "Language": FakeLanguage,
            "BitmapDecoder": FakeBitmapDecoder,
            "OcrEngine": FakeOcrEngine,
            "DataWriter": FakeDataWriter,
            "InMemoryRandomAccessStream": FakeStream,
        },
        calls,
    )


def _make_wide_binary_text_strip() -> Image.Image:
    """Create a white-bg 1000x160 image with a wide dark ink band (x=100..900)."""
    import numpy as np

    arr = np.full((160, 1000, 3), 255, dtype=np.uint8)
    arr[45:95, 100:900] = 0
    return Image.fromarray(arr, mode="RGB")


def test_ocr_coverage_fallback_recovers_collapsed_result() -> None:
    img = _make_wide_binary_text_strip()
    mods, calls = _make_sequence_ocr_modules(
        [
            # Pass 1 collapses to vertical "力 又" (width 20 out of 800 = 2.5%)
            [("力", (400, 45, 20, 18)), ("又", (400, 65, 20, 18))],
            # Pass 2 (softened AA) recovers full horizontal line (width 800 = 100%)
            [("測", (100, 45, 40, 40)), ("試", (860, 45, 40, 40))],
        ]
    )
    res = asyncio.run(ocr_pil_image_async(img, language="zh-Hant-TW", winrt_modules=mods))
    assert len(calls) == 2
    assert res.text == "測試"
    assert res.used_fallback is True


def test_ocr_high_coverage_does_not_retry() -> None:
    img = _make_wide_binary_text_strip()
    mods, calls = _make_sequence_ocr_modules(
        [
            [("完", (100, 45, 40, 40)), ("整", (860, 45, 40, 40))],
        ]
    )
    res = asyncio.run(ocr_pil_image_async(img, language="zh-Hant-TW", winrt_modules=mods))
    assert len(calls) == 1
    assert res.text == "完整"
    assert res.used_fallback is False


def test_ocr_real_winrt_56px_binary_regression() -> None:
    import sys

    if sys.platform != "win32":
        pytest.skip("Windows-only WinRT OCR regression test")
    try:
        langs = list_ocr_languages()
    except Exception:
        pytest.skip("WinRT OCR unavailable")
    zh_tags = [l.tag for l in langs if l.tag.lower().startswith("zh-hant")]
    if not zh_tags:
        pytest.skip("No zh-Hant Windows OCR language pack installed")

    import numpy as np
    from PIL import ImageDraw, ImageFont

    try:
        font = ImageFont.truetype("msjh.ttc", 56)
    except OSError:
        pytest.skip("msjh.ttc not available")

    canvas = Image.new("RGB", (1200, 168), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    draw.text((40, 28), "測試文字：今天天氣真好！", fill=(0, 0, 0), font=font)
    gray = np.asarray(canvas.convert("L"))
    binary = np.where(gray < 140, 0, 255).astype(np.uint8)
    binary_img = Image.fromarray(np.stack([binary] * 3, axis=-1), mode="RGB")

    res = asyncio.run(ocr_pil_image_async(binary_img, language=zh_tags[0]))
    assert "測試文字" in res.text
    assert "今天天氣真好" in res.text
