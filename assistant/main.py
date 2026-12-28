"""Tray app, startup, and the main Hey IK event loop."""

from __future__ import annotations

import logging
import os
import sys
import threading
import time

from assistant.agent.orchestrator import Orchestrator
from assistant.audio.cues import ensure_cue_files, play_chime, play_tick
from assistant.audio.recorder import SpeechRecorder
from assistant.audio.stt import build_transcriber
from assistant.audio.tts import SpeechPlayer
from assistant.audio.wake import WakeWordListener
from assistant.config import load_settings
from assistant.logging_setup import setup_logging
from assistant.paths import assets_dir, ensure_user_dirs, is_windows, logs_dir, user_data_dir
from assistant.ui.status_overlay import STATE_LISTENING, STATE_SPEAKING, STATE_THINKING, create_status_overlay
from assistant.windows_com import com_initialized

logger = logging.getLogger("hey_ik.main")


class AssistantApp:
    def __init__(self) -> None:
        ensure_user_dirs()
        self.settings = load_settings()
        log_cfg = self.settings.get("logging", default={}) or {}
        setup_logging(
            level=str(log_cfg.get("level", "INFO")),
            max_bytes=int(log_cfg.get("max_bytes", 1_048_576)),
            backup_count=int(log_cfg.get("backup_count", 5)),
        )
        ensure_cue_files()
        audio = self.settings.get("audio", default={}) or {}
        self.recorder = SpeechRecorder(
            sample_rate=int(audio.get("sample_rate", 16000)),
            max_seconds=float(audio.get("max_record_seconds", 18)),
            silence_ms=int(audio.get("silence_ms", 900)),
            vad_threshold=float(audio.get("vad_threshold", 0.5)),
        )
        self.transcriber = build_transcriber(self.settings)
        voice = self.settings.get("voice", default={}) or {}
        self.player = SpeechPlayer(
            voice=self.settings.edge_voice,
            rate=str(voice.get("rate", "+0%")),
            volume=str(voice.get("volume", "+0%")),
            sapi_rate=int(voice.get("speaking_rate_sapi", 175)),
            transcriber=self.transcriber,
            recorder=self.recorder,
        )
        self.orchestrator = Orchestrator(self.settings)
        self.overlay = create_status_overlay(enabled=self.settings.status_overlay_enabled)
        self._busy = threading.Lock()
        self._stop = threading.Event()
        self._in_session = False
        self.wake: WakeWordListener | None = None
        self.icon = None

    def speak(self, text: str) -> None:
        self.overlay.show(STATE_SPEAKING)
        try:
            self.player.speak(text, allow_interrupt=True)
        finally:
            if not self._in_session:
                self.overlay.hide()

    def listen_once(self) -> str:
        self.overlay.show(STATE_LISTENING)
        wav = self.recorder.record()
        if not wav:
            return ""
        try:
            self.overlay.show(STATE_THINKING)
            return self.transcriber.transcribe(wav)
        except Exception as exc:
            logger.warning("STT failed: %s", exc)
            self.speak("I could not understand the microphone just now.")
            return ""

    def on_wake(self, source: str = "wake") -> None:
        if self.player.is_speaking:
            self.player.stop()
        if not self._busy.acquire(blocking=False):
            return
        worker = threading.Thread(target=self._session, args=(source,), daemon=True)
        worker.start()

    def _session(self, source: str) -> None:
        started = time.time()
        cue_timer = threading.Timer(
            float(self.settings.get("audio", "thinking_cue_after_seconds", default=1.5) or 1.5),
            play_tick,
        )
        self._in_session = True
        errored = False
        try:
            with com_initialized():
                self.overlay.show(STATE_LISTENING)
                play_chime()
                cue_timer.start()
                transcript = self.listen_once()
                cue_timer.cancel()
                if not transcript:
                    self.speak("I did not hear anything.")
                    return
                logger.info("Heard (%s): %s", source, transcript)
                self.overlay.show(STATE_THINKING)
                self.orchestrator.handle(transcript, speak=self.speak, listen=self.listen_once)
        except Exception:
            errored = True
            logger.exception("Session failed")
            try:
                self.speak("Something went wrong. Please try again.")
            except Exception:
                pass
            self.overlay.notice("Something went wrong. Please try again.")
        finally:
            cue_timer.cancel()
            self._in_session = False
            if not errored:
                self.overlay.hide()
            self._busy.release()
            logger.info("Session finished in %.1fs", time.time() - started)

    def start_wake(self) -> None:
        self.wake = WakeWordListener(
            engine=self.settings.wake_engine,
            phrase=self.settings.wake_phrase,
            sensitivity=self.settings.wake_sensitivity,
            porcupine_model=str(self.settings.get("wake_word", "porcupine_model", default="hey_ik.ppn")),
            openwakeword_model=str(self.settings.get("wake_word", "openwakeword_model", default="hey_ik.onnx")),
            access_key=os.environ.get("PICOVOICE_ACCESS_KEY", ""),
            sample_rate=int(self.settings.get("audio", "sample_rate", default=16000) or 16000),
            hotkey=self.settings.hotkey,
            hotkey_enabled=self.settings.hotkey_enabled,
            on_wake=self.on_wake,
        )
        self.wake.start()

    def open_config_folder(self) -> None:
        folder = user_data_dir()
        folder.mkdir(parents=True, exist_ok=True)
        if is_windows():
            os.startfile(str(folder))  # type: ignore[attr-defined]
        else:
            logger.info("Config folder: %s", folder)

    def open_logs(self) -> None:
        folder = logs_dir()
        folder.mkdir(parents=True, exist_ok=True)
        if is_windows():
            os.startfile(str(folder))  # type: ignore[attr-defined]

    def stop(self) -> None:
        self._stop.set()
        if self.wake:
            self.wake.stop()
        self.player.stop()
        self.overlay.stop()
        if self.icon is not None:
            self.icon.stop()

    def run_tray(self) -> None:
        import pystray
        from PIL import Image

        icon_path = assets_dir() / "tray.ico"
        if icon_path.exists():
            image = Image.open(icon_path)
        else:
            image = Image.new("RGB", (64, 64), color=(28, 78, 128))

        menu = pystray.Menu(
            pystray.MenuItem("Listen now", lambda: self.on_wake("tray")),
            pystray.MenuItem("Stop speaking", lambda: self.player.stop()),
            pystray.MenuItem("Open settings folder", lambda: self.open_config_folder()),
            pystray.MenuItem("Open logs", lambda: self.open_logs()),
            pystray.MenuItem("Quit", lambda: self.stop()),
        )
        self.icon = pystray.Icon("HeyIK", image, "Hey IK", menu)
        self.overlay.start()
        self.start_wake()
        self.speak("Hey IK is ready. Say Hey IK when you need me.")
        self.icon.run()


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--self-test" in argv:
        return self_test()
    app = AssistantApp()
    try:
        app.run_tray()
    except KeyboardInterrupt:
        app.stop()
    return 0


def self_test() -> int:
    """Import-and-config smoke test used by CI."""
    ensure_user_dirs()
    settings = load_settings()
    ensure_cue_files()
    assert settings.wake_phrase
    from assistant.agent.safety import SafetyGate, is_explicit_confirmation
    from assistant.perception.notifications import parse_toast_xml
    from assistant.tools.documents import read_document
    from assistant.tools.email_tool import PRESETS
    from assistant.ui.status_overlay import create_status_overlay
    from assistant.windows_com import com_initialized, uiautomation_ready

    assert is_explicit_confirmation("yes")
    assert "gmail" in PRESETS
    title, body = parse_toast_xml("<toast><visual><binding><text>Hi</text><text>There</text></binding></visual></toast>")
    assert title == "Hi" and body == "There"
    gate = SafetyGate()
    assert gate.pause_message
    assert settings.stt_provider == "groq"
    assert settings.get("stt", "chain")[0]["model"] == "whisper-large-v3-turbo"
    assert settings.get("llm", "text_chain")[0]["model"] == "openai/gpt-oss-120b"
    assert settings.get("llm", "vision_chain")[0]["model"] == "qwen/qwen3.8-27b"
    assert settings.status_overlay_enabled is True
    overlay = create_status_overlay(enabled=False)
    overlay.start()
    overlay.show("listening")
    overlay.hide()
    overlay.stop()
    with com_initialized():
        with uiautomation_ready() as auto:
            _ = auto
    _ = read_document
    print("Hey IK self-test passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
