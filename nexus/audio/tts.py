from __future__ import annotations

import asyncio
import os
import queue
import re
import sys
import threading
import time
from collections.abc import Generator

try:
    import edge_tts
    import pygame
except ImportError:
    edge_tts = None
    pygame = None

from nexus.core.config import Config
from nexus.core.edition import VOICE_UNAVAILABLE, is_text_beta


class TTSService:
    """Edge-TTS synthesis and queued audio playback."""
    def __init__(self, config: Config) -> None:
        self.config = config
        os.makedirs(config.AUDIO_CACHE_DIR, exist_ok=True)
        self._speak_lock = threading.Lock()
        self.last_error: str | None = None

    def _ensure_pygame(self) -> None:
        if not pygame.mixer.get_init():
            pygame.mixer.init(frequency=self.config.SAMPLE_RATE)
    @staticmethod
    def _clean(text: str) -> str:
        text = re.sub(r"```.*?```", " Kod Bloğu ", text, flags=re.DOTALL)
        text = re.sub(r"[*#`_>|]", "", text)
        return text.strip()
    async def _synthesize(
        self, text: str, path: str, cancel_event: threading.Event | None = None,
    ) -> None:
        task = asyncio.create_task(edge_tts.Communicate(text, self.config.VOICE_TR).save(path))
        def unregister() -> None:
            return None

        add_callback = getattr(cancel_event, "add_callback", None)
        if callable(add_callback):
            loop = asyncio.get_running_loop()
            unregister = add_callback(lambda: loop.call_soon_threadsafe(task.cancel))
        try:
            await asyncio.wait_for(task, timeout=30)
        finally:
            unregister()

    def speak_stream(
        self, text_gen: Generator[str, None, None],
        cancel_event: threading.Event | None = None,
    ) -> bool:
        if is_text_beta() or pygame is None or edge_tts is None:
            self.last_error = VOICE_UNAVAILABLE
            return False
        lock_deadline = time.monotonic() + 15
        while not self._speak_lock.acquire(timeout=0.2):
            if cancel_event is not None and cancel_event.is_set():
                self.last_error = None
                return True
            if time.monotonic() >= lock_deadline:
                self.last_error = "Ses kuyruğu başka bir işlem tarafından kullanılıyor."
                return False
        try:
            if cancel_event is not None and cancel_event.is_set():
                self.last_error = None
                return True
            return self._speak_stream_locked(text_gen, cancel_event)
        finally:
            self._speak_lock.release()

    def _speak_stream_locked(
        self, text_gen: Generator[str, None, None],
        cancel_event: threading.Event | None = None,
    ) -> bool:
        self.last_error = None
        try:
            self._ensure_pygame()
        except Exception as exc:
            self.last_error = str(exc)
            print(f"[SES] Ses sistemi başlatılamadı: {exc}", file=sys.stderr)
            return False

        queue_size = max(1, min(int(self.config.AUDIO_QUEUE_MAX), 100))
        audio_q: queue.Queue[object] = queue.Queue(maxsize=queue_size)
        stop_marker = object()
        consumer_alive = threading.Event()
        consumer_alive.set()
        producer_done = threading.Event()

        def enqueue(item: object) -> bool:
            while consumer_alive.is_set():
                try:
                    audio_q.put(item, timeout=0.5)
                    return True
                except queue.Full:
                    continue
            return False

        def producer() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                tid = threading.get_ident()
                for idx, chunk in enumerate(text_gen):
                    if cancel_event is not None and cancel_event.is_set():
                        break
                    clean = self._clean(chunk)
                    if not clean:
                        continue
                    if not consumer_alive.is_set():
                        break
                    path = os.path.join(self.config.AUDIO_CACHE_DIR, f"tts_{tid}_{idx}.mp3")
                    try:
                        loop.run_until_complete(self._synthesize(clean, path, cancel_event))
                        if cancel_event is not None and cancel_event.is_set():
                            try:
                                os.remove(path)
                            except OSError:
                                pass
                            break
                        if not enqueue((path,)):
                            os.remove(path)
                            break
                    except asyncio.CancelledError:
                        if cancel_event is None or not cancel_event.is_set():
                            self.last_error = "Ses sentezleme işlemi beklenmedik şekilde iptal edildi."
                        try:
                            os.remove(path)
                        except OSError:
                            pass
                        break
                    except Exception as exc:
                        self.last_error = str(exc)
                        print(f"[SES] TTS hatası: {exc}", file=sys.stderr)
                        try:
                            os.remove(path)
                        except OSError as cleanup_error:
                            print(f"[SES] Geçici ses dosyası silinemedi: {cleanup_error}", file=sys.stderr)
                        break
            except Exception as exc:
                self.last_error = str(exc)
                print(f"[SES] Üretici hatası: {exc}", file=sys.stderr)
            finally:
                loop.close()
                enqueue(stop_marker)
                producer_done.set()

        thread = threading.Thread(target=producer, daemon=True)
        thread.start()

        try:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    break
                try:
                    item = audio_q.get(timeout=1)
                except queue.Empty:
                    if producer_done.is_set():
                        break
                    continue
                if item is stop_marker:
                    break
                (path,) = item
                try:
                    pygame.mixer.music.load(path)
                    pygame.mixer.music.play()
                    clock = pygame.time.Clock()
                    playback_started = time.monotonic()
                    while pygame.mixer.music.get_busy():
                        if cancel_event is not None and cancel_event.is_set():
                            pygame.mixer.music.stop()
                            break
                        if time.monotonic() - playback_started > 120:
                            pygame.mixer.music.stop()
                            self.last_error = "Ses parçası 120 saniyede tamamlanmadı."
                            break
                        clock.tick(20)
                    pygame.mixer.music.unload()
                except Exception as exc:
                    self.last_error = str(exc)
                    print(f"[SES] Çalma hatası: {exc}", file=sys.stderr)
                finally:
                    try:
                        os.remove(path)
                    except OSError as cleanup_error:
                        print(f"[SES] Geçici ses dosyası silinemedi: {cleanup_error}", file=sys.stderr)
        finally:
            consumer_alive.clear()
            try:
                pygame.mixer.music.stop()
            except Exception:
                pass
            while True:
                try:
                    queued = audio_q.get_nowait()
                except queue.Empty:
                    break
                if queued is not stop_marker:
                    (queued_path,) = queued
                    try:
                        os.remove(queued_path)
                    except OSError:
                        pass
            thread.join(timeout=35)
            if thread.is_alive() and self.last_error is None:
                self.last_error = "Ses üreticisi zamanında durdurulamadı."
        return self.last_error is None
