"""Custom 'Hey IK' wake word: Porcupine .ppn, openWakeWord, plus optional hotkey."""

from __future__ import annotations

import logging
import threading
from typing import Callable

import numpy as np

from assistant.paths import resolve_model_file

logger = logging.getLogger("hey_ik.audio.wake")


class WakeWordListener:
    def __init__(
        self,
        engine: str = "porcupine",
        phrase: str = "Hey IK",
        sensitivity: float = 0.55,
        porcupine_model: str = "hey_ik.ppn",
        openwakeword_model: str = "hey_ik.onnx",
        access_key: str = "",
        sample_rate: int = 16000,
        hotkey: str = "f9",
        hotkey_enabled: bool = True,
        on_wake: Callable[[str], None] | None = None,
    ) -> None:
        self.engine_name = (engine or "porcupine").lower()
        self.phrase = phrase
        self.sensitivity = sensitivity
        self.porcupine_model = porcupine_model
        self.openwakeword_model = openwakeword_model
        self.access_key = access_key
        self.sample_rate = sample_rate
        self.hotkey = hotkey
        self.hotkey_enabled = hotkey_enabled
        self.on_wake = on_wake
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._hotkey_listener = None
        self._porcupine = None
        self._oww = None
        self.active_engine = "none"

    def start(self) -> None:
        self._stop.clear()
        self._prepare_engine()
        if self.hotkey_enabled:
            self._start_hotkey()
        self._thread = threading.Thread(target=self._loop, name="hey-ik-wake", daemon=True)
        self._thread.start()
        logger.info("Wake listener started using %s (phrase %r).", self.active_engine, self.phrase)

    def stop(self) -> None:
        self._stop.set()
        if self._hotkey_listener is not None:
            try:
                self._hotkey_listener.stop()
            except Exception:
                pass
        if self._porcupine is not None:
            try:
                self._porcupine.delete()
            except Exception:
                pass
            self._porcupine = None

    def trigger(self, source: str = "manual") -> None:
        if self.on_wake:
            self.on_wake(source)

    def _prepare_engine(self) -> None:
        if self.engine_name == "porcupine" and self._try_porcupine():
            self.active_engine = "porcupine"
            return
        if self.engine_name in {"openwakeword", "porcupine"} and self._try_openwakeword():
            self.active_engine = "openwakeword"
            return
        if self.engine_name == "openwakeword" and self._try_porcupine():
            self.active_engine = "porcupine"
            return
        self.active_engine = "hotkey" if self.hotkey_enabled else "none"
        logger.warning(
            "No wake-word model loaded. Use the %s hotkey, or add a Hey IK model.",
            self.hotkey.upper(),
        )

    def _try_porcupine(self) -> bool:
        model = resolve_model_file(self.porcupine_model)
        if model is None or not self.access_key:
            return False
        try:
            import pvporcupine

            self._porcupine = pvporcupine.create(
                access_key=self.access_key,
                keyword_paths=[str(model)],
                sensitivities=[self.sensitivity],
            )
            return True
        except Exception as exc:
            logger.warning("Porcupine failed to start: %s", exc)
            self._porcupine = None
            return False

    def _try_openwakeword(self) -> bool:
        model = resolve_model_file(self.openwakeword_model)
        if model is None:
            return False
        try:
            from openwakeword.model import Model

            self._oww = Model(wakeword_models=[str(model)], inference_framework="onnx")
            return True
        except Exception as exc:
            logger.warning("openWakeWord failed to start: %s", exc)
            self._oww = None
            return False

    def _start_hotkey(self) -> None:
        try:
            from pynput import keyboard

            mapping = {
                "f9": keyboard.Key.f9,
                "f8": keyboard.Key.f8,
                "f10": keyboard.Key.f10,
                "pause": keyboard.Key.pause,
                "scroll_lock": keyboard.Key.scroll_lock,
            }
            target = mapping.get(self.hotkey, keyboard.Key.f9)

            def on_press(key):
                if key == target:
                    self.trigger("hotkey")

            self._hotkey_listener = keyboard.Listener(on_press=on_press)
            self._hotkey_listener.start()
        except Exception as exc:
            logger.warning("Hotkey listener unavailable: %s", exc)

    def _loop(self) -> None:
        if self.active_engine == "porcupine" and self._porcupine is not None:
            self._porcupine_loop()
        elif self.active_engine == "openwakeword" and self._oww is not None:
            self._openwakeword_loop()
        else:
            while not self._stop.is_set():
                self._stop.wait(0.25)

    def _porcupine_loop(self) -> None:
        import sounddevice as sd

        frame_length = self._porcupine.frame_length
        sample_rate = self._porcupine.sample_rate
        with sd.InputStream(samplerate=sample_rate, channels=1, dtype="int16", blocksize=frame_length) as stream:
            while not self._stop.is_set():
                data, _ = stream.read(frame_length)
                pcm = np.asarray(data).reshape(-1).tolist()
                try:
                    if self._porcupine.process(pcm) >= 0:
                        self.trigger("porcupine")
                except Exception as exc:
                    logger.debug("Porcupine process error: %s", exc)

    def _openwakeword_loop(self) -> None:
        import sounddevice as sd

        chunk = 1280
        threshold = max(0.2, min(0.9, self.sensitivity))
        with sd.InputStream(samplerate=16000, channels=1, dtype="int16", blocksize=chunk) as stream:
            while not self._stop.is_set():
                data, _ = stream.read(chunk)
                audio = np.asarray(data).reshape(-1)
                try:
                    prediction = self._oww.predict(audio)
                    if any(score >= threshold for score in prediction.values()):
                        self.trigger("openwakeword")
                except Exception as exc:
                    logger.debug("openWakeWord process error: %s", exc)
