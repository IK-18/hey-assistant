"""Tier 1 OS and app control for Windows 10/11."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from typing import Callable

from assistant.windows_com import uiautomation_ready

logger = logging.getLogger("hey_ik.tools.os_control")

VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT = 0xB0
VK_MEDIA_PREV = 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3
KEYEVENTF_KEYUP = 0x0002

APP_ALIASES = {
    "chrome": ["chrome", "google chrome", "browser"],
    "msedge": ["edge", "microsoft edge"],
    "notepad.exe": ["notepad"],
    "calc.exe": ["calculator", "calc"],
    "explorer.exe": ["file explorer", "explorer", "files"],
    "whatsapp:": ["whatsapp"],
    "outlook.exe": ["outlook", "mail"],
}


def _is_windows() -> bool:
    return sys.platform.startswith("win")


def _key_event(vk: int) -> None:
    if not _is_windows():
        logger.info("Volume/media key %s skipped (not Windows).", vk)
        return
    import ctypes

    ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
    ctypes.windll.user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)


def resolve_app(name: str, favorites: dict[str, str] | None = None) -> str:
    needle = (name or "").strip().lower()
    favorites = favorites or {}
    for key, path in favorites.items():
        if needle == key.lower() or needle in key.lower():
            return path
    for target, aliases in APP_ALIASES.items():
        if needle == target.lower() or needle in aliases or any(alias in needle for alias in aliases):
            return target
    return name


def open_app(name: str, favorites: dict[str, str] | None = None, launcher: Callable[[str], None] | None = None) -> str:
    target = resolve_app(name, favorites)
    if launcher is not None:
        launcher(target)
        return f"Opening {name}."
    try:
        if _is_windows():
            os.startfile(target)  # type: ignore[attr-defined]
        else:
            subprocess.Popen([target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return f"Opening {name}."
    except Exception:
        try:
            subprocess.Popen(target, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return f"Opening {name}."
        except Exception as exc:
            logger.warning("Could not open %s: %s", name, exc)
            return f"I could not open {name}."


def _window_action(action: str, title: str = "", actor: Callable | None = None) -> str:
    if actor is not None:
        return actor(action, title)
    if not _is_windows():
        return f"I would {action} the window {title}.".strip()
    try:
        with uiautomation_ready() as auto:
            if auto is None:
                return "I could not control that window."
            if action == "switch":
                window = auto.WindowControl(searchDepth=1, SubName=title) if title else auto.GetForegroundControl()
                if window and window.Exists(1, 0.2):
                    window.SetActive()
                    return f"Switched to {window.Name or title}."
                return f"I could not find a window called {title}."
            window = auto.GetForegroundControl()
            if window is None:
                return "I could not find the current window."
            if action == "close":
                window.GetWindowPattern().Close()
                return "I closed that window."
            if action == "minimize":
                window.Minimize()
                return "I minimized that window."
    except Exception as exc:
        logger.warning("Window action %s failed: %s", action, exc)
        return "I could not control that window."
    return "Done."


def switch_window(title: str, actor: Callable | None = None) -> str:
    return _window_action("switch", title, actor)


def close_window(title: str = "", actor: Callable | None = None) -> str:
    return _window_action("close", title, actor)


def scroll(direction: str = "down", actor: Callable | None = None) -> str:
    direction = (direction or "down").lower()
    if actor is not None:
        return actor(direction)
    if not _is_windows():
        return f"Scrolling {direction}."
    try:
        with uiautomation_ready() as auto:
            if auto is None:
                return "I could not scroll."
            if direction in {"down", "page down"}:
                auto.WheelDown(wheelTimes=4)
            elif direction in {"up", "page up"}:
                auto.WheelUp(wheelTimes=4)
            else:
                auto.WheelDown(wheelTimes=4)
            return f"Scrolled {direction}."
    except Exception as exc:
        logger.warning("Scroll failed: %s", exc)
        return "I could not scroll."


def set_volume(action: str, actor: Callable | None = None) -> str:
    action = (action or "").lower()
    if actor is not None:
        return actor(action)
    mapping = {
        "up": VK_VOLUME_UP,
        "louder": VK_VOLUME_UP,
        "down": VK_VOLUME_DOWN,
        "quieter": VK_VOLUME_DOWN,
        "mute": VK_VOLUME_MUTE,
        "unmute": VK_VOLUME_MUTE,
    }
    vk = mapping.get(action)
    if vk is None:
        return "Say volume up, volume down, or mute."
    steps = 4 if action in {"up", "louder", "down", "quieter"} else 1
    for _ in range(steps):
        _key_event(vk)
    if action == "mute":
        return "Muted."
    if action == "unmute":
        return "Sound is back on."
    return f"Volume {action}."


def media_control(action: str, actor: Callable | None = None) -> str:
    action = (action or "").lower()
    if actor is not None:
        return actor(action)
    mapping = {
        "play": VK_MEDIA_PLAY_PAUSE,
        "pause": VK_MEDIA_PLAY_PAUSE,
        "next": VK_MEDIA_NEXT,
        "previous": VK_MEDIA_PREV,
    }
    vk = mapping.get(action)
    if vk is None:
        return "Say play, pause, next, or previous."
    _key_event(vk)
    return f"Media {action}."


def send_shortcut(keys: str, actor: Callable | None = None) -> str:
    if actor is not None:
        return actor(keys)
    if not _is_windows():
        return f"Shortcut {keys}."
    try:
        with uiautomation_ready() as auto:
            if auto is None:
                return "I could not send that shortcut."
            auto.SendKeys(keys)
            return "Done."
    except Exception as exc:
        logger.warning("Shortcut failed: %s", exc)
        return "I could not send that shortcut."


def type_text(text: str, actor: Callable | None = None) -> str:
    if actor is not None:
        return actor(text)
    if not _is_windows():
        return "Typed the text."
    try:
        with uiautomation_ready() as auto:
            if auto is None:
                return "I could not type that."
            auto.SendKeys(text, waitTime=0.02)
            return "I typed that in."
    except Exception as exc:
        logger.warning("Typing failed: %s", exc)
        return "I could not type that."
