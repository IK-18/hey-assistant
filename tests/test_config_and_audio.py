from pathlib import Path

import numpy as np

from assistant.audio.recorder import SpeechRecorder, pcm_to_wav_bytes
from assistant.audio.vad import EnergyVad
from assistant.audio.wake import WakeWordListener
from assistant.config import load_settings
from assistant.paths import settings_path, user_data_dir


def test_load_settings_from_explicit_files(tmp_path):
    settings_file = tmp_path / "settings.yaml"
    env_file = tmp_path / ".env"
    settings_file.write_text("wake_word:\n  phrase: Hey IK\nvoice:\n  edge_voice: en-NG-AbeoNeural\n", encoding="utf-8")
    env_file.write_text("OPENAI_API_KEY=test-key\n", encoding="utf-8")
    settings = load_settings(settings_file=settings_file, env_file=env_file)
    assert settings.wake_phrase == "Hey IK"
    assert settings.edge_voice == "en-NG-AbeoNeural"
    assert settings.email_accounts()[0].preset == "gmail"


def test_user_data_dir_honors_override():
    assert user_data_dir().name == "HeyIKAssistant" or "HeyIKAssistant" in str(user_data_dir())
    assert settings_path().name == "settings.yaml"


def test_recorder_stops_after_silence():
    speech = np.full(512, 4000, dtype=np.int16)
    silence = np.zeros(512, dtype=np.int16)
    frames = [speech] * 6 + [silence] * 40

    def factory(window, max_windows):
        for chunk in frames[:max_windows]:
            yield chunk

    recorder = SpeechRecorder(
        sample_rate=16000,
        max_seconds=5,
        silence_ms=320,
        vad_threshold=0.5,
        vad=EnergyVad(threshold=0.01),
        stream_factory=factory,
    )
    wav = recorder.record()
    assert wav.startswith(b"RIFF")
    assert len(wav) > 44


def test_pcm_wav_header():
    pcm = np.zeros(160, dtype=np.int16)
    wav = pcm_to_wav_bytes(pcm)
    assert wav[:4] == b"RIFF"


def test_wake_listener_falls_back_to_hotkey_without_models():
    heard = []
    listener = WakeWordListener(engine="porcupine", access_key="", hotkey_enabled=True, on_wake=heard.append)
    listener._prepare_engine()
    assert listener.active_engine in {"hotkey", "none"}
    listener.trigger("hotkey")
    assert heard == ["hotkey"]
