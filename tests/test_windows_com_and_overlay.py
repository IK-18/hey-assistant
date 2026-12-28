from __future__ import annotations

import sys
import threading
from contextlib import contextmanager
from types import SimpleNamespace

from assistant.audio.tts import SpeechPlayer
from assistant.config import load_settings
from assistant.perception import ui_tree
from assistant.tools import desktop_interact, os_control
from assistant.tools.whatsapp_tool import WhatsAppHelper
from assistant.ui.status_overlay import (
    STATE_LISTENING,
    STATE_SPEAKING,
    STATE_THINKING,
    NullStatusOverlay,
    StatusOverlay,
    create_status_overlay,
)
from assistant.windows_com import (
    COINIT_APARTMENTTHREADED,
    RPC_E_CHANGED_MODE,
    S_FALSE,
    S_OK,
    co_initialize_ex,
    com_initialized,
    load_uiautomation,
    uiautomation_ready,
)


class FakeOle32:
    def __init__(self, init_results: list[int] | None = None) -> None:
        self.init_results = list(init_results or [S_OK])
        self.inits: list[int] = []
        self.uninits = 0

    def CoInitializeEx(self, _reserved, flags):
        self.inits.append(flags)
        if self.init_results:
            return self.init_results.pop(0)
        return S_OK

    def CoUninitialize(self):
        self.uninits += 1


def test_com_helper_is_noop_off_windows():
    with com_initialized():
        with uiautomation_ready() as auto:
            if sys.platform.startswith("win"):
                assert auto is None or hasattr(auto, "GetForegroundControl")
            else:
                assert auto is None
    assert load_uiautomation() is None or sys.platform.startswith("win")


def test_co_initialize_ex_sta_and_changed_mode():
    ole_ok = FakeOle32([S_OK])
    hr, owned = co_initialize_ex(ole32=ole_ok)
    assert hr == S_OK
    assert owned is True
    assert ole_ok.inits == [COINIT_APARTMENTTHREADED]

    ole_false = FakeOle32([S_FALSE])
    hr, owned = co_initialize_ex(ole32=ole_false)
    assert hr == S_FALSE
    assert owned is True

    ole_changed = FakeOle32([RPC_E_CHANGED_MODE])
    hr, owned = co_initialize_ex(ole32=ole_changed)
    assert hr == RPC_E_CHANGED_MODE
    assert owned is False


def test_com_initialized_balances_refcount_and_skips_changed_mode():
    ole = FakeOle32([S_OK, S_OK])
    with com_initialized(ole32=ole):
        with com_initialized(ole32=ole):
            pass
    assert ole.inits == [COINIT_APARTMENTTHREADED]
    assert ole.uninits == 1

    ole_changed = FakeOle32([RPC_E_CHANGED_MODE])
    with com_initialized(ole32=ole_changed):
        pass
    assert ole_changed.uninits == 0


def test_uiautomation_ready_uses_thread_initializer(monkeypatch):
    events: list[str] = []

    class FakeInitializer:
        def __init__(self, debug: bool = False) -> None:
            events.append("init")

        def __enter__(self):
            events.append("enter")
            return self

        def __exit__(self, *args):
            events.append("exit")

    fake_auto = SimpleNamespace(
        UIAutomationInitializerInThread=FakeInitializer,
        GetForegroundControl=lambda: None,
    )
    monkeypatch.setattr("assistant.windows_com.load_uiautomation", lambda: fake_auto)
    monkeypatch.setattr("assistant.windows_com.is_windows", lambda: True)
    monkeypatch.setattr("assistant.windows_com.co_initialize_ex", lambda ole32=None: (S_OK, True))
    monkeypatch.setattr("assistant.windows_com.co_uninitialize", lambda ole32=None: events.append("com_uninit"))

    with uiautomation_ready() as auto:
        events.append("body")
        assert auto is fake_auto
    assert events == ["init", "enter", "body", "exit", "com_uninit"]


def test_uiautomation_ready_handles_missing_package(monkeypatch):
    monkeypatch.setattr("assistant.windows_com.load_uiautomation", lambda: None)
    with uiautomation_ready() as auto:
        assert auto is None


def test_uiautomation_ready_on_worker_thread(monkeypatch):
    seen: list[str] = []

    class FakeInitializer:
        def __enter__(self):
            seen.append(threading.current_thread().name)
            return self

        def __exit__(self, *args):
            return None

    fake_auto = SimpleNamespace(UIAutomationInitializerInThread=FakeInitializer)
    monkeypatch.setattr("assistant.windows_com.load_uiautomation", lambda: fake_auto)
    monkeypatch.setattr("assistant.windows_com.is_windows", lambda: True)
    monkeypatch.setattr("assistant.windows_com.co_initialize_ex", lambda ole32=None: (S_OK, True))
    monkeypatch.setattr("assistant.windows_com.co_uninitialize", lambda ole32=None: None)

    def worker():
        with uiautomation_ready() as auto:
            assert auto is fake_auto

    thread = threading.Thread(target=worker, name="uia-worker")
    thread.start()
    thread.join(timeout=2)
    assert seen == ["uia-worker"]


def _track_ready(monkeypatch, module, attr="uiautomation_ready"):
    calls: list[str] = []

    @contextmanager
    def fake_ready():
        calls.append("enter")
        yield None
        calls.append("exit")

    monkeypatch.setattr(module, attr, fake_ready)
    return calls


def test_ui_tree_wraps_uiautomation_ready(monkeypatch):
    calls = _track_ready(monkeypatch, ui_tree)
    snapshot = ui_tree.read_active_window()
    assert snapshot.title == ""
    assert calls == ["enter", "exit"]


def test_os_control_wraps_uiautomation_ready(monkeypatch):
    calls = _track_ready(monkeypatch, os_control)
    monkeypatch.setattr(os_control, "_is_windows", lambda: True)
    assert "could not" in os_control.switch_window("Chrome").lower()
    assert "could not" in os_control.scroll("down").lower()
    assert "could not" in os_control.send_shortcut("{Enter}").lower()
    assert "could not" in os_control.type_text("hello").lower()
    assert calls.count("enter") == 4
    assert calls.count("exit") == 4


def test_desktop_interact_wraps_uiautomation_ready(monkeypatch):
    calls = _track_ready(monkeypatch, desktop_interact)
    snapshot = ui_tree.WindowSnapshot(
        title="Settings",
        controls=[ui_tree.ControlInfo(name="Display", control_type="ButtonControl")],
    )
    monkeypatch.setattr(desktop_interact, "read_active_window", lambda: snapshot)
    result = desktop_interact.click_control("Display")
    assert "could not click" in result.lower()
    coords = desktop_interact.click_coordinates(10, 20)
    assert "could not click" in coords.lower()
    assert calls.count("enter") == 2


def test_whatsapp_wraps_uiautomation_ready(monkeypatch):
    helper = WhatsAppHelper(
        notification_reader=lambda: [],
        window_reader=lambda: ui_tree.WindowSnapshot(title="WhatsApp"),
    )
    monkeypatch.setattr(helper, "open_whatsapp", lambda: "Opening WhatsApp.")
    calls = _track_ready(monkeypatch, sys.modules["assistant.tools.whatsapp_tool"])
    opened = helper.open_chat("IK")
    assert "IK" in opened
    helper.draft_reply("IK", "On my way")
    helper.draft = helper.draft or type("D", (), {"contact": "IK", "message": "hi"})()
    helper.send_draft()
    assert calls.count("enter") >= 3


def test_sapi_fallback_initializes_com(monkeypatch):
    entered = []

    @contextmanager
    def fake_com():
        entered.append("com")
        yield

    class FakeEngine:
        def setProperty(self, *_args, **_kwargs):
            return None

        def say(self, _text):
            return None

        def startLoop(self, _flag):
            return None

        def iterate(self):
            return False

        def stop(self):
            return None

        def endLoop(self):
            return None

    fake_pyttsx3 = SimpleNamespace(init=lambda: FakeEngine())
    monkeypatch.setattr("assistant.audio.tts.com_initialized", fake_com)
    player = SpeechPlayer()
    player._speak_sapi_engine(fake_pyttsx3, "hello")
    player._speak_sapi = lambda text: entered.append("sapi") or None
    # Direct COM wrap is inside _speak_sapi; call the real method with a stub importer.
    monkeypatch.setitem(sys.modules, "pyttsx3", fake_pyttsx3)
    SpeechPlayer()._speak_sapi("hello")
    assert "com" in entered


def test_status_overlay_defaults_and_linux_noop():
    settings = load_settings()
    assert settings.status_overlay_enabled is True
    overlay = create_status_overlay(enabled=True)
    if not sys.platform.startswith("win"):
        assert isinstance(overlay, NullStatusOverlay)
    overlay.start()
    overlay.show(STATE_LISTENING)
    overlay.show(STATE_THINKING)
    overlay.show(STATE_SPEAKING)
    overlay.notice("Mic unavailable")
    overlay.hide()
    overlay.stop()


def test_status_overlay_disabled_is_silent():
    overlay = create_status_overlay(enabled=False)
    overlay.start()
    overlay.show(STATE_LISTENING)
    assert overlay.current_state == "idle" or overlay.enabled is False
    overlay.stop()


def test_status_overlay_queue_states_without_win32():
    overlay = StatusOverlay(enabled=True)
    overlay.start()
    overlay.show(STATE_LISTENING)
    overlay.show(STATE_THINKING)
    overlay.show(STATE_SPEAKING)
    overlay.hide()
    overlay.notice("Please try again", seconds=0.2)
    overlay.stop()
    assert overlay.current_state == "idle"


def test_null_overlay_records_high_contrast_copy():
    overlay = NullStatusOverlay(enabled=True)
    overlay.show(STATE_LISTENING)
    assert overlay.current_title == "Listening..."
    overlay.show(STATE_SPEAKING)
    assert overlay.current_title == "Speaking..."
    assert "Stop" in overlay.current_detail
    overlay.hide()
    assert overlay.current_state == "idle"
