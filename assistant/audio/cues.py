"""Soft chime and thinking tick. Generated locally so the app has no extra media deps."""

from __future__ import annotations

import logging
import math
import struct
import wave
from pathlib import Path

from assistant.paths import assets_dir

logger = logging.getLogger("hey_ik.audio.cues")


def _write_tone_wav(path: Path, frequencies: list[tuple[float, float]], sample_rate: int = 22050, volume: float = 0.22) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = bytearray()
    for freq, duration in frequencies:
        count = int(sample_rate * duration)
        for i in range(count):
            envelope = 1.0
            fade = int(sample_rate * 0.02)
            if i < fade:
                envelope = i / fade
            elif i > count - fade:
                envelope = max(0.0, (count - i) / fade)
            sample = volume * envelope * math.sin(2 * math.pi * freq * (i / sample_rate))
            frames.extend(struct.pack("<h", int(max(-1.0, min(1.0, sample)) * 32767)))
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(bytes(frames))


def ensure_cue_files() -> tuple[Path, Path]:
    assets = assets_dir()
    assets.mkdir(parents=True, exist_ok=True)
    chime = assets / "chime.wav"
    tick = assets / "tick.wav"
    if not chime.exists():
        _write_tone_wav(chime, [(523.25, 0.12), (659.25, 0.16)])
    if not tick.exists():
        _write_tone_wav(tick, [(880.0, 0.06)], volume=0.12)
    return chime, tick


def play_wav(path: Path) -> None:
    try:
        import sounddevice as sd
        import soundfile as sf

        data, rate = sf.read(str(path), dtype="float32")
        sd.play(data, rate)
        sd.wait()
        return
    except Exception as exc:
        logger.debug("sounddevice cue playback failed: %s", exc)
    try:
        import winsound

        winsound.PlaySound(str(path), winsound.SND_FILENAME)
    except Exception as exc:
        logger.debug("winsound cue playback failed: %s", exc)


def play_chime() -> None:
    chime, _ = ensure_cue_files()
    play_wav(chime)


def play_tick() -> None:
    _, tick = ensure_cue_files()
    play_wav(tick)
