"""Unit tests for Edge TTS streaming chunker, voice management, caching, pause/resume, and MP3 export."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from win_ocr_tts.config import DEFAULT_EDGE_VOICE_ID, TtsSettings
from win_ocr_tts.edge_tts_engine import (
    FIRST_CHUNK_MAX_CHARS,
    EdgeTtsPlayer,
    pitch_to_edge_str,
    rate_to_edge_str,
    split_text_for_streaming,
)
from win_ocr_tts.edge_voices import (
    DEFAULT_EDGE_VOICES,
    LOCAL_EDGE_VOICES_FILE,
    add_local_edge_voice,
    fetch_edge_voice_catalog,
    filter_edge_catalog,
    load_edge_voices,
    preview_sample_for_locale,
    remove_local_edge_voice,
)
from win_ocr_tts.streaming_audio import (
    LeadingSilenceTrimmer,
    StreamingMp3Decoder,
    is_native_streaming_available,
    trim_leading_silence,
)


def make_mock_edge_playback_modules(
    records: dict[str, Any], *, auto_finish: bool = True
) -> dict[str, Any]:
    """Create mock WinRT MediaPlayer / InMemoryRandomAccessStream modules for Edge TTS tests."""
    records.setdefault("played_chunks", [])
    records.setdefault("closed_streams", 0)
    records.setdefault("paused_count", 0)
    records.setdefault("resumed_count", 0)

    class FakeStream:
        def __init__(self) -> None:
            self.data = bytearray()
            self.position = 0
            self.closed = False

        def seek(self, pos: int) -> None:
            self.position = pos

        def close(self) -> None:
            if not self.closed:
                self.closed = True
                records["closed_streams"] += 1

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

    class FakeMediaSource:
        @staticmethod
        def create_from_stream(stream: FakeStream, content_type: str) -> Any:
            assert content_type == "audio/mpeg"
            assert stream.position == 0
            return SimpleNamespace(stream=stream, content_type=content_type)

    class FakeMediaPlayer:
        def __init__(self) -> None:
            self.audio_category = None
            self.volume = 1.0
            self._source: Any = None
            self._ended_cb: Any = None
            self._failed_cb: Any = None
            self._was_paused = False
            records["player_instance"] = self

        @property
        def source(self) -> Any:
            return self._source

        @source.setter
        def source(self, value: Any) -> None:
            self._source = value
            self._was_paused = False

        def add_media_ended(self, cb: Any) -> int:
            self._ended_cb = cb
            return 1

        def add_media_failed(self, cb: Any) -> int:
            self._failed_cb = cb
            return 2

        def remove_media_ended(self, _token: int) -> None:
            self._ended_cb = None

        def remove_media_failed(self, _token: int) -> None:
            self._failed_cb = None

        def play(self) -> None:
            if self._was_paused:
                self._was_paused = False
                records["resumed_count"] += 1
                return
            if self.source is not None:
                records["played_chunks"].append(bytes(self.source.stream.data))
                records["last_volume"] = self.volume
            if auto_finish and self._ended_cb is not None:
                self._ended_cb(self, None)

        def finish_current(self) -> None:
            if self._ended_cb is not None:
                self._ended_cb(self, None)

        def pause(self) -> None:
            self._was_paused = True
            records["paused_count"] += 1

        def close(self) -> None:
            records["player_closed"] = True

    return {
        "MediaSource": FakeMediaSource,
        "MediaPlayer": FakeMediaPlayer,
        "MediaPlayerAudioCategory": SimpleNamespace(SPEECH=1),
        "DataWriter": FakeDataWriter,
        "InMemoryRandomAccessStream": FakeStream,
    }


def make_mock_edge_tts_module(
    calls: list[dict[str, Any]],
    *,
    fail_with: Exception | None = None,
    catalog: list[dict[str, str]] | None = None,
) -> Any:
    class FakeCommunicate:
        def __init__(
            self,
            text: str,
            voice: str,
            rate: str = "+0%",
            pitch: str = "+0Hz",
            connector: Any = None,
        ) -> None:
            self._text = text
            self._voice = voice
            self._rate = rate
            self._pitch = pitch
            self._connector = connector

        async def stream(self):
            calls.append(
                {
                    "text": self._text,
                    "voice": self._voice,
                    "rate": self._rate,
                    "pitch": self._pitch,
                }
            )
            if fail_with is not None:
                raise fail_with
            yield {"type": "audio", "data": f"MP3[{self._text}]".encode("utf-8")}
            yield {"type": "WordBoundary", "data": b""}

    async def fake_list_voices(connector: Any = None) -> list[dict[str, str]]:
        if catalog is not None:
            return catalog
        return [
            {
                "ShortName": "zh-CN-XiaoxiaoNeural",
                "FriendlyName": "Microsoft Xiaoxiao Online (Natural)",
                "Locale": "zh-CN",
                "Gender": "Female",
                "Status": "GA",
            },
            {
                "ShortName": "en-US-GuyNeural",
                "FriendlyName": "Microsoft Guy Online (Natural)",
                "Locale": "en-US",
                "Gender": "Male",
                "Status": "GA",
            },
            {
                "ShortName": "xx-Deprecated",
                "FriendlyName": "Old Voice",
                "Locale": "en-US",
                "Gender": "Male",
                "Status": "Deprecated",
            },
        ]

    return SimpleNamespace(Communicate=FakeCommunicate, list_voices=fake_list_voices)


def test_rate_and_pitch_edge_formatting() -> None:
    assert rate_to_edge_str(0.5) == "-50%"
    assert rate_to_edge_str(1.0) == "+0%"
    assert rate_to_edge_str(1.5) == "+50%"
    assert rate_to_edge_str(3.0) == "+200%"
    assert rate_to_edge_str(5.0) == "+200%"

    assert pitch_to_edge_str(0.5) == "-25Hz"
    assert pitch_to_edge_str(1.0) == "+0Hz"
    assert pitch_to_edge_str(2.0) == "+50Hz"


def test_split_text_for_streaming_short_first_chunk_and_mixed_text() -> None:
    assert split_text_for_streaming("   ... ！？ ") == []
    assert split_text_for_streaming("你好世界。") == ["你好世界。"]

    long_text = (
        "你好！我是微軟語音助手，這是一段比較長的測試段落，用來驗證首句會快速切分並在極短時間內開始發聲。"
        "第二句會依照自然句讀合併成適當長度，確保語調流暢不中斷。Hello world! This is an English sentence."
    )
    chunks = split_text_for_streaming(long_text)
    assert len(chunks) >= 2
    assert len(chunks[0]) <= FIRST_CHUNK_MAX_CHARS
    assert "Hello world!" in "".join(chunks)


def test_edge_voices_load_add_remove_and_filter(tmp_path: Path) -> None:
    voices, warn = load_edge_voices(tmp_path)
    assert warn is None
    assert len(voices) == len(DEFAULT_EDGE_VOICES)
    assert voices[0].id == DEFAULT_EDGE_VOICE_ID

    after_add = add_local_edge_voice(tmp_path, "Custom Voice", "fr-FR-DeniseNeural")
    assert any(v.id == "fr-FR-DeniseNeural" and v.source == "local" for v in after_add)
    assert (tmp_path / LOCAL_EDGE_VOICES_FILE).exists()

    # Duplicate add is a no-op
    after_dup = add_local_edge_voice(tmp_path, "Duplicate", "fr-FR-DeniseNeural")
    assert len(after_dup) == len(after_add)

    # Disambiguate colliding labels
    (tmp_path / LOCAL_EDGE_VOICES_FILE).write_text(
        json.dumps(
            [
                {"label": "SameLabel", "id": "de-DE-KatjaNeural"},
                {"label": "SameLabel", "id": "es-ES-ElviraNeural"},
            ]
        ),
        encoding="utf-8",
    )
    merged, warn2 = load_edge_voices(tmp_path)
    assert warn2 is None
    labels = [v.label for v in merged if v.source == "local"]
    assert labels == [
        "SameLabel (de-DE-KatjaNeural)",
        "SameLabel (es-ES-ElviraNeural)",
    ]

    after_rm = remove_local_edge_voice(tmp_path, "de-DE-KatjaNeural")
    assert not any(v.id == "de-DE-KatjaNeural" for v in after_rm)

    # Corrupt local file falls back gracefully with a warning
    (tmp_path / LOCAL_EDGE_VOICES_FILE).write_text("{bad json", encoding="utf-8")
    fallback, warn3 = load_edge_voices(tmp_path)
    assert warn3 is not None
    assert len(fallback) == len(DEFAULT_EDGE_VOICES)


def test_fetch_and_filter_edge_catalog_and_samples() -> None:
    mock_mod = make_mock_edge_tts_module([])
    catalog = asyncio.run(fetch_edge_voice_catalog(edge_tts_module=mock_mod))
    assert [c["id"] for c in catalog] == ["en-US-GuyNeural", "zh-CN-XiaoxiaoNeural"]

    assert len(filter_edge_catalog(catalog, locale="en-US")) == 1
    assert len(filter_edge_catalog(catalog, query="xiaoxiao")) == 1
    assert len(filter_edge_catalog(catalog, locale="全部")) == 2

    assert "試聽" in preview_sample_for_locale("zh-TW")
    assert "preview" in preview_sample_for_locale("en-US").lower()
    assert len(preview_sample_for_locale("xx-YY")) > 0


def test_edge_player_streaming_prefetch_and_cache_hit() -> None:
    records: dict[str, Any] = {}
    calls: list[dict[str, Any]] = []
    playback_mods = make_mock_edge_playback_modules(records, auto_finish=True)
    edge_mod = make_mock_edge_tts_module(calls)

    player = EdgeTtsPlayer(winrt_modules=playback_mods, edge_tts_module=edge_mod)
    settings = TtsSettings(
        engine="edge",
        edge_voice_id="zh-CN-XiaoxiaoNeural",
        rate=1.25,
        pitch=1.2,
        volume=0.85,
    )
    paragraph = (
        "第一段測試文字超過十二個字，應該很快切出並立即播放。"
        "第二段文字緊接在後，並且在第一段播放時就已經預先抓好了！"
    )
    statuses: list[str] = []

    async def _run() -> None:
        await player.speak_async(paragraph, settings, on_status=statuses.append)
        first_call_count = len(calls)
        assert first_call_count >= 2
        assert calls[0]["voice"] == "zh-CN-XiaoxiaoNeural"
        assert calls[0]["rate"] == "+25%"
        assert calls[0]["pitch"] == "+10Hz"
        assert records["last_volume"] == pytest.approx(0.85)
        assert len(records["played_chunks"]) == first_call_count
        assert any("正在連線" in s for s in statuses)

        # Second call with identical text/settings must hit memory cache (0 network calls)
        await player.speak_async(paragraph, settings)
        assert len(calls) == first_call_count
        assert len(records["played_chunks"]) == first_call_count * 2
        await player.close_async()

    asyncio.run(_run())
    assert records["closed_streams"] == len(records["played_chunks"])


def test_edge_player_pause_resume_and_stop() -> None:
    records: dict[str, Any] = {}
    calls: list[dict[str, Any]] = []
    playback_mods = make_mock_edge_playback_modules(records, auto_finish=False)
    edge_mod = make_mock_edge_tts_module(calls)

    player = EdgeTtsPlayer(winrt_modules=playback_mods, edge_tts_module=edge_mod)
    settings = TtsSettings(engine="edge", edge_voice_id="zh-CN-XiaoxiaoNeural")

    async def _run() -> None:
        speak_task = asyncio.create_task(
            player.speak_async("測試暫停與繼續播放功能，這是一段較長的文字。", settings)
        )
        # Wait until playback begins
        for _ in range(50):
            if records["played_chunks"]:
                break
            await asyncio.sleep(0.01)

        assert player.is_speaking is True
        assert player.pause() is True
        assert player.is_paused is True
        assert records["paused_count"] == 1

        assert player.resume() is True
        assert player.is_paused is False
        assert records["resumed_count"] == 1

        player.stop()
        await asyncio.wait_for(speak_task, timeout=2.0)
        assert player.is_speaking is False
        assert player.is_paused is False
        await player.close_async()

    asyncio.run(_run())


def test_edge_player_save_mp3_and_error_reporting(tmp_path: Path) -> None:
    records: dict[str, Any] = {}
    calls: list[dict[str, Any]] = []
    playback_mods = make_mock_edge_playback_modules(records, auto_finish=True)
    edge_mod = make_mock_edge_tts_module(calls)

    player = EdgeTtsPlayer(winrt_modules=playback_mods, edge_tts_module=edge_mod)
    settings = TtsSettings(engine="edge", edge_voice_id="zh-CN-XiaoxiaoNeural")
    out1 = tmp_path / "out1.mp3"
    out2 = tmp_path / "out2.mp3"

    async def _run() -> None:
        await player.synthesize_to_file_async("匯出測試文字。", settings, out1)
        assert out1.exists()
        assert out1.read_bytes() == b"MP3[\xe5\x8c\xaf\xe5\x87\xba\xe6\xb8\xac\xe8\xa9\xa6\xe6\x96\x87\xe5\xad\x97\xe3\x80\x82]"
        assert len(calls) == 1

        # Second export of identical text reuses cache with 0 network calls
        await player.synthesize_to_file_async("匯出測試文字。", settings, out2)
        assert out2.read_bytes() == out1.read_bytes()
        assert len(calls) == 1
        await player.close_async()

    asyncio.run(_run())

    # Network error must propagate cleanly (no silent fallback)
    failing_player = EdgeTtsPlayer(
        winrt_modules=make_mock_edge_playback_modules({}),
        edge_tts_module=make_mock_edge_tts_module(
            [], fail_with=OSError("no internet")
        ),
    )

    async def _run_fail() -> None:
        with pytest.raises(RuntimeError, match="Microsoft Edge TTS 合成失敗"):
            await failing_player.speak_async("離線錯誤測試", settings)
        await failing_player.close_async()

    asyncio.run(_run_fail())


def test_trim_leading_silence_and_cross_frame_trimmer() -> None:
    # 100ms of pure digital silence (2400 samples) followed by loud signal
    silent = np.zeros(2400, dtype=np.int16)
    loud = np.full(1200, 12000, dtype=np.int16)
    combined = np.concatenate([silent, loud]).tobytes()

    trimmed = trim_leading_silence(combined, threshold=64, max_trim_ms=250)
    assert len(trimmed) == loud.nbytes
    assert np.frombuffer(trimmed, dtype=np.int16)[0] == 12000

    # Respects max_trim_ms cap even if entire buffer is silent
    very_silent = np.zeros(12000, dtype=np.int16).tobytes()  # 500ms
    capped = trim_leading_silence(very_silent, threshold=64, max_trim_ms=100)  # cap 2400 samples
    assert len(capped) == (12000 - 2400) * 2

    # Multi-frame trimmer drops initial silent frame then passes subsequent frames untouched
    trimmer = LeadingSilenceTrimmer(threshold=64, max_trim_ms=250)
    assert trimmer.process(np.zeros(1000, dtype=np.int16).tobytes()) == b""
    frame2 = np.concatenate([np.zeros(500, dtype=np.int16), loud]).tobytes()
    out2 = trimmer.process(frame2)
    assert len(out2) == loud.nbytes
    # After speech starts, subsequent silence is preserved verbatim
    pause_gap = np.zeros(500, dtype=np.int16).tobytes()
    assert trimmer.process(pause_gap) == pause_gap


def test_native_streaming_decoder_init_on_windows() -> None:
    if sys.platform == "win32" and is_native_streaming_available():
        dec = StreamingMp3Decoder()
        try:
            assert dec.decode(b"", flush=False) == b""
            assert dec.decode(b"", flush=True) == b""
        finally:
            dec.close()


def test_edge_player_true_frame_by_frame_streaming_starts_before_turn_end() -> None:
    """Verify first PCM audio is written immediately on Frame #1 BEFORE later frames arrive."""
    events: list[str] = []
    frame2_gate = asyncio.Event()
    stream_calls = 0

    class FakeWavePlayer:
        def __init__(self) -> None:
            self.opened = False
            self.volume = 1.0
            self.written_pcm: list[bytes] = []
            self.paused = False
            self.stopped_count = 0
            self.closed = False

        def ensure_open(self) -> None:
            self.opened = True

        def set_volume(self, vol: float) -> None:
            self.volume = vol

        def write_pcm(self, pcm: bytes) -> None:
            self.written_pcm.append(pcm)
            events.append(f"write:{len(self.written_pcm)}")

        async def drain_async(self, _cancel_event: Any = None) -> None:
            events.append("drain")

        def pause(self) -> bool:
            self.paused = True
            return True

        def resume(self) -> bool:
            self.paused = False
            return True

        def stop(self) -> None:
            self.stopped_count += 1
            self.paused = False

        def close(self) -> None:
            self.closed = True

    class FakeMp3Decoder:
        def decode(self, mp3_chunk: bytes, flush: bool = False) -> bytes:
            if not mp3_chunk:
                return b""
            # Return non-silent 16-bit PCM samples proportional to frame
            return np.full(128, 5000, dtype=np.int16).tobytes()

        def close(self) -> None:
            pass

    async def fake_stream_turn(
        text: str,
        voice: str,
        rate: str,
        pitch: str,
        cancel_event: asyncio.Event | None,
    ):
        nonlocal stream_calls
        stream_calls += 1
        events.append("yield_frame_1")
        yield b"MP3_FRAME_1"
        # Wait until test confirms Frame #1 was ALREADY played before yielding Frame #2!
        await frame2_gate.wait()
        events.append("yield_frame_2")
        yield b"MP3_FRAME_2"

    fake_wave = FakeWavePlayer()
    player = EdgeTtsPlayer(
        pcm_player=fake_wave,
        mp3_decoder_factory=FakeMp3Decoder,
        stream_turn_fn=fake_stream_turn,
    )
    settings = TtsSettings(
        engine="edge",
        edge_voice_id="zh-CN-XiaoxiaoNeural",
        volume=0.75,
    )

    async def _run() -> None:
        task = asyncio.create_task(player.speak_async("即時逐包邊收邊播測試。", settings))
        for _ in range(50):
            if "write:1" in events:
                break
            await asyncio.sleep(0.01)

        # Frame #1 MUST be written to WaveOut BEFORE Frame #2 is even yielded!
        assert "write:1" in events
        assert "yield_frame_2" not in events
        assert player.pause() is True
        assert player.is_paused is True
        assert player.resume() is True
        assert player.is_paused is False

        frame2_gate.set()
        await asyncio.wait_for(task, timeout=2.0)

        assert fake_wave.volume == pytest.approx(0.75)
        assert len(fake_wave.written_pcm) == 2
        assert stream_calls == 1

        # Second call hits memory cache (0 stream_turn calls!)
        await player.speak_async("即時逐包邊收邊播測試。", settings)
        assert stream_calls == 1
        assert len(fake_wave.written_pcm) == 3

        # Cached raw MP3 equals concatenation of streamed frames
        assert player.get_cached_mp3_bytes("即時逐包邊收邊播測試。", settings) == (
            b"MP3_FRAME_1MP3_FRAME_2"
        )
        await player.close_async()
        assert fake_wave.closed is True

    asyncio.run(_run())
