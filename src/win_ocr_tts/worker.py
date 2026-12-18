"""Dedicated background asyncio thread for WinRT OCR, WinRT offline TTS, and Edge TTS.

Running all PyWinRT and aiohttp/edge-tts calls on a dedicated worker thread avoids
blocking the PySide6 GUI thread, prevents COM STA/MTA (RPC_E_CHANGED_MODE) conflicts
with Qt's main UI thread, and keeps HTTP/TLS connections warm for minimal TTFA.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PIL import Image

from .config import ImageFilterSettings, TtsSettings
from .edge_tts_engine import EdgeTtsPlayer
from .edge_voices import fetch_edge_voice_catalog
from .image_processing import PrecomputedImageArrays, process_image_precomputed
from .ocr import OcrLanguageInfo, OcrResult, list_ocr_languages, ocr_pil_image_async
from .tts import VoiceInfo, WinRTTtsPlayer, list_tts_voices


class WinRTWorker:
    """Manages a persistent background asyncio loop for OCR and dual-engine TTS tasks."""

    def __init__(
        self,
        ocr_modules: dict[str, Any] | None = None,
        tts_modules: dict[str, Any] | None = None,
        edge_playback_modules: dict[str, Any] | None = None,
        edge_tts_module: Any | None = None,
    ) -> None:
        self._ocr_modules = ocr_modules
        self._tts_modules = tts_modules
        self._edge_tts_module = edge_tts_module
        self._player = WinRTTtsPlayer(winrt_modules=tts_modules)
        self._edge_player = EdgeTtsPlayer(
            winrt_modules=edge_playback_modules,
            edge_tts_module=edge_tts_module,
        )
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._gen_lock = threading.Lock()
        self._generation = 0
        self._ocr_generation = 0
        self._filter_generation = 0
        self._cache_lock = threading.Lock()
        self._cached_raw_image: Image.Image | None = None
        self._cached_precomputed: PrecomputedImageArrays | None = None
        self._filter_executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="FilterWorker"
        )

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._ready.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="WinRTWorker", daemon=True
        )
        self._thread.start()
        self._ready.wait(timeout=5.0)

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._ready.set()
        loop.create_task(self._edge_player.warmup_async())
        try:
            loop.run_forever()
        finally:
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(
                    asyncio.gather(*pending, return_exceptions=True)
                )
            loop.close()

    def shutdown(self) -> None:
        self.stop_speaking()
        loop = self._loop
        if loop is not None and loop.is_running():
            try:
                fut = asyncio.run_coroutine_threadsafe(
                    self._edge_player.close_async(), loop
                )
                fut.result(timeout=2.0)
            except Exception:
                pass
            try:
                loop.call_soon_threadsafe(loop.stop)
            except RuntimeError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
        self._loop = None
        self._filter_executor.shutdown(wait=False)
        with self._cache_lock:
            self._cached_raw_image = None
            self._cached_precomputed = None

    def _next_generation(self) -> int:
        with self._gen_lock:
            self._generation += 1
            return self._generation

    def _is_current(self, gen: int) -> bool:
        with self._gen_lock:
            return gen == self._generation

    def _next_ocr_generation(self) -> int:
        with self._gen_lock:
            self._ocr_generation += 1
            return self._ocr_generation

    def _is_current_ocr(self, gen: int) -> bool:
        with self._gen_lock:
            return gen == self._ocr_generation

    def _next_filter_generation(self) -> int:
        with self._gen_lock:
            self._filter_generation += 1
            return self._filter_generation

    def _is_current_filter(self, gen: int) -> bool:
        with self._gen_lock:
            return gen == self._filter_generation

    def _get_or_build_precomputed(
        self, raw_image: Image.Image
    ) -> PrecomputedImageArrays:
        with self._cache_lock:
            if (
                self._cached_raw_image is raw_image
                and self._cached_precomputed is not None
            ):
                return self._cached_precomputed
        built = PrecomputedImageArrays(raw_image)
        with self._cache_lock:
            self._cached_raw_image = raw_image
            self._cached_precomputed = built
        return built

    def submit_filter_and_ocr(
        self,
        raw_image: Image.Image,
        filter_settings: ImageFilterSettings,
        ocr_language: str,
        clean_cjk_spaces: bool,
        *,
        run_ocr: bool = True,
        on_preview_done: Callable[[Image.Image], None] | None = None,
        on_ocr_done: Callable[[OcrResult], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        """Apply image filter off the GUI thread (using cached arrays) and optionally run silent OCR."""
        self._ensure_started()
        filter_snapshot = filter_settings.normalized()
        filter_gen = self._next_filter_generation()
        ocr_gen = self._next_ocr_generation() if run_ocr else None

        def _compute_filtered() -> Image.Image:
            pre = self._get_or_build_precomputed(raw_image)
            return process_image_precomputed(pre, filter_snapshot)

        async def _task() -> None:
            try:
                # Skip compute immediately if already superseded before starting
                if not self._is_current_filter(filter_gen) and (
                    ocr_gen is None or not self._is_current_ocr(ocr_gen)
                ):
                    return
                loop = asyncio.get_running_loop()
                processed = await loop.run_in_executor(
                    self._filter_executor, _compute_filtered
                )
                if self._is_current_filter(filter_gen) and on_preview_done is not None:
                    on_preview_done(processed)

                if run_ocr and ocr_gen is not None and self._is_current_ocr(ocr_gen):
                    result = await ocr_pil_image_async(
                        image=processed,
                        language=ocr_language or None,
                        clean_cjk_spaces=clean_cjk_spaces,
                        winrt_modules=self._ocr_modules,
                    )
                    if self._is_current_ocr(ocr_gen) and on_ocr_done is not None:
                        on_ocr_done(result)
            except Exception as exc:
                is_active = self._is_current_filter(filter_gen) or (
                    ocr_gen is not None and self._is_current_ocr(ocr_gen)
                )
                if on_error is not None and is_active:
                    on_error(str(exc))

        assert self._loop is not None
        asyncio.run_coroutine_threadsafe(_task(), self._loop)

    def _stop_all_players(self) -> None:
        self._player.stop()
        self._edge_player.stop()

    def stop_speaking(self) -> None:
        """Immediately stop any active speech and cancel pending speech generations."""
        self._next_generation()
        self._stop_all_players()

    def pause_speaking(self) -> bool:
        """Pause active speech playback across whichever engine is active."""
        return self._edge_player.pause() or self._player.pause()

    def resume_speaking(self) -> bool:
        """Resume paused speech playback across whichever engine is active."""
        return self._edge_player.resume() or self._player.resume()

    def toggle_pause_speaking(self) -> bool | None:
        """Toggle pause state. Returns True if now paused, False if resumed, None if idle."""
        if self._edge_player.is_paused or self._player.is_paused:
            if self.resume_speaking():
                return False
            return None
        if self._edge_player.is_speaking or self._player.is_speaking:
            if self.pause_speaking():
                return True
            return None
        return None

    async def _speak_with_settings_async(
        self,
        text: str,
        tts_settings: TtsSettings,
        on_status: Callable[[str], None] | None = None,
    ) -> None:
        cfg = tts_settings.normalized()
        if cfg.engine == "edge":
            await self._edge_player.speak_async(text, cfg, on_status=on_status)
        else:
            await self._player.speak_async(text, cfg)

    def query_capabilities(
        self,
        on_done: Callable[[list[OcrLanguageInfo], list[VoiceInfo]], None],
        on_error: Callable[[str], None],
    ) -> None:
        """Query installed Windows OCR languages and offline TTS voices on the worker thread."""
        self._ensure_started()

        async def _task() -> None:
            try:
                langs = list_ocr_languages(winrt_modules=self._ocr_modules)
                voices = list_tts_voices(winrt_modules=self._tts_modules)
                on_done(langs, voices)
            except Exception as exc:
                on_error(str(exc))

        assert self._loop is not None
        asyncio.run_coroutine_threadsafe(_task(), self._loop)

    def submit_ocr(
        self,
        image: Image.Image,
        ocr_language: str,
        clean_cjk_spaces: bool,
        tts_settings: TtsSettings,
        speak_after: bool,
        on_ocr_done: Callable[[OcrResult], None],
        on_tts_started: Callable[[str], None] | None = None,
        on_tts_finished: Callable[[], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        on_tts_status: Callable[[str], None] | None = None,
    ) -> None:
        """Run OCR on the given PIL image and optionally speak the result ASAP."""
        self._ensure_started()
        ocr_gen = self._next_ocr_generation()
        tts_gen: int | None = None
        if speak_after:
            tts_gen = self._next_generation()
            if tts_settings.interrupt_previous:
                self._stop_all_players()

        async def _task() -> None:
            try:
                result = await ocr_pil_image_async(
                    image=image,
                    language=ocr_language or None,
                    clean_cjk_spaces=clean_cjk_spaces,
                    winrt_modules=self._ocr_modules,
                )
                if not self._is_current_ocr(ocr_gen):
                    return
                on_ocr_done(result)

                if (
                    speak_after
                    and tts_gen is not None
                    and tts_settings.auto_speak
                    and result.text.strip()
                    and self._is_current(tts_gen)
                ):
                    if on_tts_started:
                        on_tts_started(result.text)
                    await self._speak_with_settings_async(
                        result.text, tts_settings, on_status=on_tts_status
                    )
                    if on_tts_finished and self._is_current(tts_gen):
                        on_tts_finished()
            except Exception as exc:
                is_active = (
                    self._is_current(tts_gen)
                    if tts_gen is not None
                    else self._is_current_ocr(ocr_gen)
                )
                if on_error and is_active:
                    on_error(str(exc))

        assert self._loop is not None
        asyncio.run_coroutine_threadsafe(_task(), self._loop)

    def submit_speak(
        self,
        text: str,
        tts_settings: TtsSettings,
        on_started: Callable[[str], None] | None = None,
        on_finished: Callable[[], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        on_status: Callable[[str], None] | None = None,
    ) -> None:
        """Speak text directly using the configured TTS engine (Edge TTS or WinRT)."""
        self._ensure_started()
        gen = self._next_generation()
        if tts_settings.interrupt_previous:
            self._stop_all_players()

        async def _task() -> None:
            try:
                content = (text or "").strip()
                if not content or not self._is_current(gen):
                    return
                if on_started:
                    on_started(content)
                await self._speak_with_settings_async(
                    content, tts_settings, on_status=on_status
                )
                if on_finished and self._is_current(gen):
                    on_finished()
            except Exception as exc:
                if on_error and self._is_current(gen):
                    on_error(str(exc))

        assert self._loop is not None
        asyncio.run_coroutine_threadsafe(_task(), self._loop)

    def submit_fetch_edge_catalog(
        self,
        on_done: Callable[[list[dict[str, str]]], None],
        on_error: Callable[[str], None],
    ) -> None:
        """Fetch all available Microsoft Edge Neural voices asynchronously."""
        self._ensure_started()

        async def _task() -> None:
            try:
                connector = self._edge_player.get_shared_connector()
                catalog = await fetch_edge_voice_catalog(
                    connector=connector,
                    edge_tts_module=self._edge_tts_module,
                )
                on_done(catalog)
            except Exception as exc:
                on_error(str(exc))

        assert self._loop is not None
        asyncio.run_coroutine_threadsafe(_task(), self._loop)

    def submit_preview_edge_voice(
        self,
        voice_id: str,
        locale: str,
        tts_settings: TtsSettings,
        on_started: Callable[[], None] | None = None,
        on_finished: Callable[[], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        """Preview a Microsoft Edge voice with a localized sample sentence."""
        self._ensure_started()
        gen = self._next_generation()
        self._stop_all_players()

        async def _task() -> None:
            try:
                if not self._is_current(gen):
                    return
                if on_started:
                    on_started()
                await self._edge_player.preview_voice_async(
                    voice_id=voice_id,
                    locale=locale,
                    settings=tts_settings,
                )
                if on_finished and self._is_current(gen):
                    on_finished()
            except Exception as exc:
                if on_error and self._is_current(gen):
                    on_error(str(exc))

        assert self._loop is not None
        asyncio.run_coroutine_threadsafe(_task(), self._loop)

    def submit_save_mp3(
        self,
        text: str,
        tts_settings: TtsSettings,
        output_path: Path,
        on_done: Callable[[Path], None],
        on_error: Callable[[str], None],
    ) -> None:
        """Synthesize text with Edge TTS (or write from cache) to an MP3 file."""
        self._ensure_started()

        async def _task() -> None:
            try:
                saved = await self._edge_player.synthesize_to_file_async(
                    text=text,
                    settings=tts_settings,
                    output_path=output_path,
                )
                on_done(saved)
            except Exception as exc:
                on_error(str(exc))

        assert self._loop is not None
        asyncio.run_coroutine_threadsafe(_task(), self._loop)

    def _ensure_started(self) -> None:
        if self._loop is None or self._thread is None or not self._thread.is_alive():
            self.start()
