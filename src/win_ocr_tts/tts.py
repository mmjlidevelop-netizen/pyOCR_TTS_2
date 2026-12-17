"""Windows 11 native offline TTS wrapper using PyWinRT (Windows.Media.SpeechSynthesis)."""

from __future__ import annotations

import asyncio
import sys
import threading
from dataclasses import dataclass
from typing import Any

from .config import TtsSettings


@dataclass
class VoiceInfo:
    """Represents an installed Windows OneCore offline TTS voice."""

    id: str
    display_name: str
    language: str
    gender: str

    def format_label(self) -> str:
        return f"{self.display_name} ({self.language}, {self.gender})"


def _import_winrt_tts() -> dict[str, Any]:
    """Lazily import PyWinRT TTS and playback modules."""
    if sys.platform != "win32":
        raise RuntimeError("Windows 原生 TTS 僅支援在 Windows 10/11 上執行。")
    try:
        from winrt.windows.media.core import MediaSource
        from winrt.windows.media.playback import (
            MediaPlayer,
            MediaPlayerAudioCategory,
        )
        from winrt.windows.media.speechsynthesis import SpeechSynthesizer
    except ImportError as exc:
        raise RuntimeError(
            "找不到 PyWinRT TTS 套件，請先執行 `pip install -e .` 安裝依賴。"
        ) from exc

    return {
        "MediaSource": MediaSource,
        "MediaPlayer": MediaPlayer,
        "MediaPlayerAudioCategory": MediaPlayerAudioCategory,
        "SpeechSynthesizer": SpeechSynthesizer,
    }


def _format_gender(gender_val: Any) -> str:
    text = str(gender_val).lower()
    if "female" in text or gender_val == 1:
        return "女聲"
    if "male" in text or gender_val == 0:
        return "男聲"
    return str(gender_val)


def list_tts_voices(winrt_modules: dict[str, Any] | None = None) -> list[VoiceInfo]:
    """List all installed Windows offline OneCore TTS voices."""
    mods = winrt_modules or _import_winrt_tts()
    synth_cls = mods["SpeechSynthesizer"]
    voices: list[VoiceInfo] = []
    for v in synth_cls.all_voices:
        voices.append(
            VoiceInfo(
                id=str(getattr(v, "id", "")),
                display_name=str(getattr(v, "display_name", "")),
                language=str(getattr(v, "language", "")),
                gender=_format_gender(getattr(v, "gender", "")),
            )
        )
    return voices


def select_voice(all_voices: Any, voice_id: str) -> Any | None:
    """Match a voice by exact ID, display name substring, or language prefix."""
    query = (voice_id or "").strip()
    if not query:
        return None
    query_lower = query.lower()
    for v in all_voices:
        if str(getattr(v, "id", "")) == query:
            return v
    for v in all_voices:
        if query_lower in str(getattr(v, "display_name", "")).lower():
            return v
    for v in all_voices:
        if str(getattr(v, "language", "")).lower().startswith(query_lower):
            return v
    return None


class WinRTTtsPlayer:
    """Thread-safe interruptible Windows 11 native offline TTS player."""

    def __init__(self, winrt_modules: dict[str, Any] | None = None) -> None:
        self._winrt_modules = winrt_modules
        self._lock = threading.Lock()
        self._active_player: Any = None
        self._active_event: asyncio.Event | None = None
        self._active_loop: asyncio.AbstractEventLoop | None = None
        self._stopped_flag = False
        self._speaking = False
        self._paused = False

    @property
    def is_speaking(self) -> bool:
        with self._lock:
            return self._speaking

    @property
    def is_paused(self) -> bool:
        with self._lock:
            return self._speaking and self._paused

    def pause(self) -> bool:
        """Pause active speech playback (safe to call from any thread)."""
        with self._lock:
            if not self._speaking or self._paused or self._active_player is None:
                return False
            player = self._active_player
            self._paused = True
        try:
            player.pause()
            return True
        except Exception:
            return False

    def resume(self) -> bool:
        """Resume paused speech playback (safe to call from any thread)."""
        with self._lock:
            if not self._speaking or not self._paused or self._active_player is None:
                return False
            player = self._active_player
            self._paused = False
        try:
            player.play()
            return True
        except Exception:
            return False

    def stop(self) -> None:
        """Immediately stop any active speech playback (safe to call from any thread)."""
        with self._lock:
            self._stopped_flag = True
            self._speaking = False
            self._paused = False
            player = self._active_player
            event = self._active_event
            loop = self._active_loop

        if player is not None:
            try:
                player.pause()
                player.source = None
            except Exception:
                pass

        if event is not None and loop is not None:
            try:
                loop.call_soon_threadsafe(event.set)
            except RuntimeError:
                pass

    async def speak_async(self, text: str, settings: TtsSettings) -> None:
        """Synthesize and play text using Windows.Media.SpeechSynthesis."""
        content = (text or "").strip()
        if not content:
            return

        cfg = settings.normalized()
        if cfg.interrupt_previous:
            self.stop()

        mods = self._winrt_modules or _import_winrt_tts()
        synth_cls = mods["SpeechSynthesizer"]
        media_source_cls = mods["MediaSource"]
        media_player_cls = mods["MediaPlayer"]
        audio_category_enum = mods["MediaPlayerAudioCategory"]

        synth = synth_cls()
        matched_voice = select_voice(synth_cls.all_voices, cfg.voice_id)
        if matched_voice is not None:
            synth.voice = matched_voice

        options = getattr(synth, "options", None)
        if options is not None:
            if hasattr(options, "speaking_rate"):
                options.speaking_rate = cfg.rate
            if hasattr(options, "audio_pitch"):
                options.audio_pitch = cfg.pitch
            if hasattr(options, "audio_volume"):
                options.audio_volume = cfg.volume

        stream = await synth.synthesize_text_to_stream_async(content)

        loop = asyncio.get_running_loop()
        done_event = asyncio.Event()
        failure_error: list[str] = []

        def _on_ended(_sender: Any, _args: Any) -> None:
            try:
                loop.call_soon_threadsafe(done_event.set)
            except RuntimeError:
                pass

        def _on_failed(_sender: Any, args: Any) -> None:
            msg = str(getattr(args, "error_message", "音訊播放失敗"))
            failure_error.append(msg)
            try:
                loop.call_soon_threadsafe(done_event.set)
            except RuntimeError:
                pass

        player = media_player_cls()
        if hasattr(player, "audio_category"):
            player.audio_category = audio_category_enum.SPEECH
        if hasattr(player, "volume"):
            player.volume = cfg.volume

        source = media_source_cls.create_from_stream(stream, stream.content_type)
        ended_token = player.add_media_ended(_on_ended)
        failed_token = (
            player.add_media_failed(_on_failed)
            if hasattr(player, "add_media_failed")
            else None
        )
        player.source = source

        with self._lock:
            self._stopped_flag = False
            self._speaking = True
            self._paused = False
            self._active_player = player
            self._active_event = done_event
            self._active_loop = loop

        try:
            player.play()
            await done_event.wait()
            if failure_error and not self._stopped_flag:
                raise RuntimeError(f"語音播放失敗: {failure_error[0]}")
        finally:
            with self._lock:
                if self._active_player is player:
                    self._active_player = None
                    self._active_event = None
                    self._active_loop = None
                    self._speaking = False
                    self._paused = False
            try:
                if hasattr(player, "remove_media_ended"):
                    player.remove_media_ended(ended_token)
                if failed_token is not None and hasattr(player, "remove_media_failed"):
                    player.remove_media_failed(failed_token)
                player.source = None
                if hasattr(player, "close"):
                    player.close()
            except Exception:
                pass
            try:
                if hasattr(stream, "close"):
                    stream.close()
            except Exception:
                pass
