"""Generate tray icon and cue WAV files."""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assistant" / "assets"


def write_tone(path: Path, frequencies: list[tuple[float, float]], volume: float = 0.22) -> None:
    sample_rate = 22050
    frames = bytearray()
    for freq, duration in frequencies:
        count = int(sample_rate * duration)
        fade = int(sample_rate * 0.02)
        for i in range(count):
            envelope = 1.0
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


def write_icon(path: Path) -> None:
    image = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((8, 8, 248, 248), fill=(24, 72, 120, 255))
    draw.ellipse((28, 28, 228, 228), fill=(236, 242, 248, 255))
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", 92)
    except Exception:
        font = ImageFont.load_default()
    draw.text((128, 128), "IK", fill=(24, 72, 120, 255), font=font, anchor="mm")
    image.save(path, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (256, 256)])


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    write_tone(ASSETS / "chime.wav", [(523.25, 0.12), (659.25, 0.16)])
    write_tone(ASSETS / "tick.wav", [(880.0, 0.06)], volume=0.12)
    write_icon(ASSETS / "tray.ico")
    print(f"Wrote assets to {ASSETS}")


if __name__ == "__main__":
    main()
