"""Tiered desktop interaction: OS/API, then UI Automation, then vision clicks."""

from __future__ import annotations

import logging
from typing import Callable

from assistant.perception.screen import capture_screenshot
from assistant.perception.ui_tree import find_control_by_name, read_active_window
from assistant.tools.os_control import type_text
from assistant.windows_com import uiautomation_ready

logger = logging.getLogger("hey_ik.tools.desktop")


def click_control(name: str, actor: Callable | None = None) -> str:
    if actor is not None:
        return actor("click_control", name)
    snapshot = read_active_window()
    match = find_control_by_name(name, snapshot)
    if match is None:
        return f"I could not find a control called {name}."
    try:
        with uiautomation_ready() as auto:
            if auto is None:
                return f"I found {match.name} but could not click it."
            control = auto.Control(searchDepth=12, Name=match.name)
            if control.Exists(1, 0.2):
                control.Click()
                return f"Clicked {match.name}."
    except Exception as exc:
        logger.info("UI Automation click failed: %s", exc)
    return f"I found {match.name} but could not click it."


def click_coordinates(x: int, y: int, actor: Callable | None = None) -> str:
    if actor is not None:
        return actor("click_coordinates", x, y)
    try:
        with uiautomation_ready() as auto:
            if auto is None:
                return "I could not click that spot."
            auto.Click(int(x), int(y))
            return "Clicked that spot."
    except Exception as exc:
        logger.warning("Coordinate click failed: %s", exc)
        return "I could not click that spot."


def locate_and_click(
    description: str,
    vision_locator: Callable[[str, str], tuple[int, int] | None] | None = None,
    actor: Callable | None = None,
) -> str:
    """Tier 2 named control, then Tier 3 vision coordinates."""
    tier2 = click_control(description, actor=actor)
    if "Clicked" in tier2:
        return tier2
    if vision_locator is None:
        return tier2
    try:
        shot = capture_screenshot()
        point = vision_locator(description, shot.as_data_url())
    except Exception as exc:
        logger.info("Vision locate failed: %s", exc)
        point = None
    if not point:
        return f"I could not find {description} on screen."
    return click_coordinates(point[0], point[1], actor=actor)


def dictate_into_focus(text: str, actor: Callable | None = None) -> str:
    return type_text(text, actor=actor)
