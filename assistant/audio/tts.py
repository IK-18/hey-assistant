"""Neural TTS (edge-tts) with Windows SAPI5 fallback and instant Stop/Quiet interrupt."""

from __future__ import annotations

import asyncio
import logging
import tempfile
import threading
import time
from pathlib import Path

from assistant.agent.safety import is_stop_interrupt
from assistant.windows_com import com_initialized

logger = logging.getLogger("hey_ik.audio.tts")


class SpeechPlayer:
    def __init__(
        self,
        voice: str = "en-NG-AbeoNeural",
        rate: str = "+0%",
        volume: str = "+0%",
        sapi_rate: int = 175,
        transcriber=None,
        recorder=None,
    ) -> None:
        self.voice = voice
        self.rate = rate
        self.volume = volume
        self.sapi_rate = sapi_rate
        self.transcriber = transcriber
        self.recorder = recorder
        self._stop = threading.Event()
        self._speaking = threading.Event()
        self._lock = threading.Lock()

    @property
    def is_speaking(self) -> bool:
        return self._speaking.is_set()

    def stop(self) -> None:
        self._stop.set()
        try:
            import pygame

            if pygame.mixer.get_init():
                pygame.mixer.music.stop()
        except Exception:
            pass
        try:
            import sounddevice as sd

            sd.stop()
        except Exception:
            pass

    def speak(self, text: str, allow_interrupt: bool = True) -> bool:
        """Speak text. Returns False if the user interrupted with Stop/Quiet."""
        cleaned = (text or "").strip()
        if not cleaned:
            return True
        with self._lock:
            self._stop.clear()
            self._speaking.set()
            interrupted = False
            watcher = None
            try:
                if allow_interrupt and self.recorder is not None and self.transcriber is not None:
                    watcher = threading.Thread(target=self._watch_for_interrupt, daemon=True)
                    watcher.start()
                played = self._speak_edge(cleaned)
                if not played and not self._stop.is_set():
                    self._speak_sapi(cleaned)
                interrupted = self._stop.is_set()
            finally:
                self._speaking.clear()
                self._stop.set()
                if watcher is not None:
                    watcher.join(timeout=0.2)
            return not interrupted

    def _watch_for_interrupt(self) -> None:
        while self._speaking.is_set() and not self._stop.is_set():
            try:
                wav = self.recorder.record(timeout_seconds=1.6)
                if not wav:
                    continue
                heard = self.transcriber.transcribe(wav)
                if is_stop_interrupt(heard):
                    logger.info("Speech interrupted by user.")
                    self.stop()
                    return
            except Exception as exc:
                logger.debug("Interrupt listener error: %s", exc)
                time.sleep(0.2)

    def _speak_edge(self, text: str) -> bool:
        try:
            import edge_tts
        except ImportError:
            logger.warning("edge-tts is not installed.")
            return False
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as handle:
                tmp_path = Path(handle.name)
            asyncio.run(self._save_edge(edge_tts, text, tmp_path))
            if self._stop.is_set():
                return True
            return self._play_mp3(tmp_path)
        except Exception as exc:
            logger.warning("edge-tts failed (%s); falling back to offline voice.", exc)
            return False
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except Exception:
                    pass

    async def _save_edge(self, edge_tts, text: str, path: Path) -> None:
        communicate = edge_tts.Communicate(text, self.voice, rate=self.rate, volume=self.volume)
        await communicate.save(str(path))

    def _play_mp3(self, path: Path) -> bool:
        try:
            import pygame

            if not pygame.mixer.get_init():
                pygame.mixer.init()
            pygame.mixer.music.load(str(path))
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy():
                if self._stop.is_set():
                    pygame.mixer.music.stop()
                    return True
                time.sleep(0.05)
            return True
        except Exception as exc:
            logger.debug("pygame playback failed: %s", exc)
        try:
            import soundfile as sf
            import sounddevice as sd

            # soundfile may not decode mp3 on every machine; try anyway.
            data, rate = sf.read(str(path), dtype="float32")
            sd.play(data, rate)
            while True:
                stream = sd.get_stream()
                if stream is None or not stream.active:
                    break
                if self._stop.is_set():
                    sd.stop()
                    break
                time.sleep(0.05)
            return True
        except Exception as exc:
            logger.debug("sounddevice mp3 playback failed: %s", exc)
            return False

    def _speak_sapi(self, text: str) -> None:
        try:
            import pyttsx3

            with com_initialized():
                self._speak_sapi_engine(pyttsx3, text)
        except Exception as exc:
            logger.error("Offline TTS failed: %s", exc)

    def _speak_sapi_engine(self, pyttsx3, text: str) -> None:
        engine = pyttsx3.init()
        engine.setProperty("rate", self.sapi_rate)
        engine.say(text)
        engine.startLoop(False)
        while True:
            if self._stop.is_set():
                engine.stop()
                break
            still = engine.iterate()
            if still is False:
                break
            time.sleep(0.05)
        try:
            engine.endLoop()
        except Exception:
            pass
