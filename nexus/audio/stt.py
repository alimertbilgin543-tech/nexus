from __future__ import annotations

import json
import os
import sys
import threading
from typing import Any

try:
    import speech_recognition as sr
except ImportError:
    sr = None

from nexus.core.config import Config
from nexus.core.edition import VOICE_UNAVAILABLE, is_text_beta
from nexus.core.languages import LANGUAGES


class _CaptureStream:
    """İptal ve süre sınırında yarım bir kaydı tanımaya gönderme."""

    def __init__(self, source: Any, rate: int, cancel: threading.Event | None) -> None:
        self.source = source
        self.cancel = cancel
        self.remaining = rate * 120

    def read(self, size: int) -> bytes:
        if self.cancel is not None and self.cancel.is_set():
            raise InterruptedError
        if self.remaining < size:
            raise TimeoutError("Kayıt iki dakika sürdü. Eksik ses gönderilmedi.")
        self.remaining -= size
        data = self.source.read(size)
        if not data:
            raise InterruptedError
        return data


class STTService:
    """Microphone capture and optional local Vosk transcription."""
    def __init__(self, config: Config) -> None:
        self.config = config
        self._vosk_lock = threading.Lock()
        self._vosk_models: dict[str, Any] = {}

    def _recognize_vosk(self, audio: Any) -> str:
        try:
            from vosk import KaldiRecognizer, Model
        except ImportError as exc:
            raise RuntimeError('Vosk kurulu değil; "pip install SpeechRecognition[vosk]" kurun.') from exc
        model_path = os.environ.get("VOSK_MODEL_PATH", "").strip()
        package_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        resource_dir = getattr(sys, "_MEIPASS", package_root)
        model_path = model_path or os.path.join(resource_dir, "model")
        model_path = os.path.realpath(os.path.expanduser(os.path.expandvars(model_path)))
        if not os.path.isdir(model_path):
            raise FileNotFoundError(f"Vosk modeli bulunamadı: {model_path}")
        with self._vosk_lock:
            model = self._vosk_models.get(model_path)
            if model is None:
                model = Model(model_path)
                self._vosk_models[model_path] = model
        rate = 16_000
        decoder = KaldiRecognizer(model, rate)
        raw = audio.get_raw_data(convert_rate=rate, convert_width=2)
        segments: list[str] = []
        for start in range(0, len(raw), 8000):
            if decoder.AcceptWaveform(raw[start:start + 8000]):
                segments.append(json.loads(decoder.Result()).get("text", "").strip())
        segments.append(json.loads(decoder.FinalResult()).get("text", "").strip())
        return " ".join(filter(None, segments))

    def listen(
        self, *, hands_free: bool = False, cancel_event: threading.Event | None = None,
    ) -> str:
        if cancel_event is not None and cancel_event.is_set():
            return ""
        if is_text_beta() or sr is None:
            raise RuntimeError(VOICE_UNAVAILABLE)
        recognizer = sr.Recognizer()
        recognizer.operation_timeout = 15
        try:
            with sr.Microphone() as mic:
                source = mic.stream
                mic.stream = _CaptureStream(source, mic.SAMPLE_RATE, cancel_event)
                try:
                    recognizer.adjust_for_ambient_noise(mic, duration=0.3)
                    if hands_free:
                        # Konuşma sırasında artan eşik, sesi sessizlik sayabiliyor.
                        recognizer.dynamic_energy_threshold = False
                        recognizer.pause_threshold = self.config.HANDS_FREE_PAUSE
                        recognizer.non_speaking_duration = 0.7
                    audio = recognizer.listen(mic, timeout=6, phrase_time_limit=None)
                finally:
                    mic.stream = source
            if cancel_event is not None and cancel_event.is_set():
                return ""
            backend = self.config.SPEECH_BACKEND
            if backend in {"auto", "vosk"}:
                try:
                    return self._recognize_vosk(audio)
                except Exception as exc:
                    if backend == "vosk":
                        print(f"[MİKROFON/VOSK] {exc}", file=sys.stderr)
                        return ""
                    print(f"[MİKROFON] Yerel Vosk kullanılamadı, Google deneniyor: {exc}", file=sys.stderr)
            if cancel_event is not None and cancel_event.is_set():
                return ""
            return recognizer.recognize_google(audio, language=LANGUAGES[self.config.LANGUAGE].locale)
        except (sr.WaitTimeoutError, sr.UnknownValueError, InterruptedError):
            return ""
        except TimeoutError:
            raise
        except Exception as exc:
            print(f"[MİKROFON] {exc}", file=sys.stderr)
            return ""
