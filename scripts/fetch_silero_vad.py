"""Download the Silero VAD ONNX model into assistant/assets."""

from __future__ import annotations

import urllib.request
from pathlib import Path

URL = "https://github.com/snakers4/silero-vad/raw/master/src/silero_vad/data/silero_vad.onnx"
DEST = Path(__file__).resolve().parents[1] / "assistant" / "assets" / "silero_vad.onnx"


def main() -> None:
    DEST.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {URL}")
    urllib.request.urlretrieve(URL, DEST)
    print(f"Saved {DEST} ({DEST.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
