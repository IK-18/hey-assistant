"""Microphone capture that stops when the speaker finishes (Silero VAD)."""

from __future__ import annotations

import io
import logging
import wave
from typing import Callable

import numpy as np

from assistant.audio.vad import VAD_WINDOW_SAMPLES, load_vad

logger = logging.getLogger("hey_ik.audio.recorder")


def pcm_to_wav_bytes(pcm: np.ndarray, sample_rate: int = 16000) -> bytes:
    audio = pcm.astype(np.int16) if pcm.dtype != np.int16 else pcm
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(audio.tobytes())
    return buffer.getvalue()


class SpeechRecorder:
    def __init__(
        self,
        sample_rate: int = 16000,
        max_seconds: float = 18,
        silence_ms: int = 900,
        vad_threshold: float = 0.5,
        vad=None,
        stream_factory: Callable | None = None,
    ) -> None:
        self.sample_rate = sample_rate
        self.max_seconds = max_seconds
        self.silence_ms = silence_ms
        self.vad_threshold = vad_threshold
        self.vad = vad or load_vad(threshold=vad_threshold)
        self.stream_factory = stream_factory

    def record(self, timeout_seconds: float | None = None) -> bytes:
        """Record one utterance and return WAV bytes. Empty bytes if nothing was said."""
        max_seconds = timeout_seconds or self.max_seconds
        window = VAD_WINDOW_SAMPLES if self.sample_rate == 16000 else 256
        silence_windows = max(1, int((self.silence_ms / 1000.0) * self.sample_rate / window))
        max_windows = max(1, int(max_seconds * self.sample_rate / window))
        preroll: list[np.ndarray] = []
        collected: list[np.ndarray] = []
        heard_speech = False
        silent_run = 0
        self.vad.reset()

        frames = self._iter_frames(window, max_windows)
        for chunk in frames:
            probability = self.vad.speech_probability(chunk)
            speaking = probability >= self.vad_threshold
            if not heard_speech:
                preroll.append(chunk)
                if len(preroll) > 8:
                    preroll.pop(0)
                if speaking:
                    heard_speech = True
                    collected.extend(preroll)
                    silent_run = 0
                continue
            collected.append(chunk)
            if speaking:
                silent_run = 0
            else:
                silent_run += 1
                if silent_run >= silence_windows:
                    break

        if not collected:
            logger.info("No speech captured.")
            return b""
        pcm = np.concatenate(collected).astype(np.int16)
        return pcm_to_wav_bytes(pcm, self.sample_rate)

    def _iter_frames(self, window: int, max_windows: int):
        if self.stream_factory is not None:
            yield from self.stream_factory(window, max_windows)
            return
        import sounddevice as sd

        with sd.InputStream(samplerate=self.sample_rate, channels=1, dtype="int16", blocksize=window) as stream:
            for _ in range(max_windows):
                data, overflowed = stream.read(window)
                if overflowed:
                    logger.debug("Audio input overflow.")
                yield np.asarray(data).reshape(-1)
