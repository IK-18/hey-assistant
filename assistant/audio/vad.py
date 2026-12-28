"""Silero VAD (ONNX) with an energy fallback when the model is missing."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

from assistant.paths import resolve_model_file

logger = logging.getLogger("hey_ik.audio.vad")

VAD_SAMPLE_RATE = 16000
VAD_WINDOW_SAMPLES = 512
VAD_CONTEXT_SAMPLES = 64


class EnergyVad:
    def __init__(self, threshold: float = 0.015) -> None:
        self.threshold = threshold

    def reset(self) -> None:
        return None

    def speech_probability(self, chunk: np.ndarray) -> float:
        if chunk.size == 0:
            return 0.0
        audio = chunk.astype(np.float32)
        if np.max(np.abs(audio)) > 1.5:
            audio = audio / 32768.0
        rms = float(np.sqrt(np.mean(np.square(audio))))
        return 1.0 if rms >= self.threshold else 0.0


class SileroVad:
    """Direct ONNX Silero VAD. Prepends the required 64-sample context."""

    def __init__(self, model_path: Path, threshold: float = 0.5) -> None:
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        self.session = ort.InferenceSession(str(model_path), sess_options=opts, providers=["CPUExecutionProvider"])
        self.threshold = threshold
        self.reset()

    def reset(self) -> None:
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, VAD_CONTEXT_SAMPLES), dtype=np.float32)

    def speech_probability(self, chunk: np.ndarray) -> float:
        audio = chunk.astype(np.float32)
        if np.max(np.abs(audio)) > 1.5:
            audio = audio / 32768.0
        if audio.ndim == 1:
            audio = audio.reshape(1, -1)
        if audio.shape[1] < VAD_WINDOW_SAMPLES:
            pad = VAD_WINDOW_SAMPLES - audio.shape[1]
            audio = np.pad(audio, ((0, 0), (0, pad)))
        elif audio.shape[1] > VAD_WINDOW_SAMPLES:
            audio = audio[:, :VAD_WINDOW_SAMPLES]
        inputs = np.concatenate([self._context, audio], axis=1)
        outputs = self.session.run(
            None,
            {
                "input": inputs,
                "state": self._state,
                "sr": np.array(VAD_SAMPLE_RATE, dtype=np.int64),
            },
        )
        probability = float(np.array(outputs[0]).reshape(-1)[0])
        self._state = outputs[1]
        self._context = audio[:, -VAD_CONTEXT_SAMPLES:]
        return probability


def load_vad(threshold: float = 0.5, model_name: str = "silero_vad.onnx"):
    path = resolve_model_file(model_name)
    if path is not None:
        try:
            logger.info("Using Silero VAD model at %s", path)
            return SileroVad(path, threshold=threshold)
        except Exception as exc:
            logger.warning("Silero VAD failed to load (%s); using energy VAD.", exc)
    else:
        logger.info("Silero VAD model not found; using energy VAD.")
    return EnergyVad()
