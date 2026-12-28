"""Windows UI Automation reader for the active window and interactive controls."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable

from assistant.agent.safety import PrivacyContext
from assistant.windows_com import uiautomation_ready

logger = logging.getLogger("hey_ik.perception.ui_tree")


@dataclass
class ControlInfo:
    name: str
    control_type: str
    automation_id: str = ""
    value: str = ""
    is_password: bool = False
    is_enabled: bool = True


@dataclass
class WindowSnapshot:
    title: str = ""
    process_name: str = ""
    url: str = ""
    focused_name: str = ""
    focused_type: str = ""
    focused_is_password: bool = False
    controls: list[ControlInfo] = field(default_factory=list)
    visible_text: str = ""

    def privacy_context(self) -> PrivacyContext:
        return PrivacyContext(
            window_title=self.title,
            url=self.url,
            process_name=self.process_name,
            focused_control_name=self.focused_name,
            focused_control_type=self.focused_type,
            is_password_field=self.focused_is_password,
            extra_text=self.visible_text[:500],
        )

    def spoken_summary(self, limit: int = 12) -> str:
        names = []
        for control in self.controls:
            if control.is_password:
                continue
            label = control.name or control.value
            if label and label not in names:
                names.append(label)
            if len(names) >= limit:
                break
        bits = []
        if self.title:
            bits.append(f"The active window is {self.title}.")
        if names:
            bits.append("I can see: " + ", ".join(names) + ".")
        elif self.visible_text:
            bits.append(self.visible_text[:280])
        return " ".join(bits).strip()


def _safe_name(control: Any) -> str:
    try:
        return str(control.Name or "")
    except Exception:
        return ""


def _control_type(control: Any) -> str:
    try:
        return str(control.ControlTypeName or "")
    except Exception:
        return ""


def _is_password(control: Any) -> bool:
    try:
        if bool(getattr(control, "IsPassword", False)):
            return True
    except Exception:
        pass
    name = _safe_name(control).lower()
    ctype = _control_type(control).lower()
    return "password" in name or "password" in ctype


def read_active_window(walker: Callable[[], WindowSnapshot] | None = None, max_controls: int = 40) -> WindowSnapshot:
    if walker is not None:
        return walker()
    try:
        with uiautomation_ready() as auto:
            if auto is None:
                return WindowSnapshot(title="", visible_text="")
            window = auto.GetForegroundControl()
            if window is None:
                return WindowSnapshot()
            title = _safe_name(window)
            process_name = ""
            try:
                process_name = str(window.ProcessId)
            except Exception:
                process_name = ""

            focused_name = ""
            focused_type = ""
            focused_is_password = False
            try:
                focused = auto.GetFocusedControl()
                if focused is not None:
                    focused_name = _safe_name(focused)
                    focused_type = _control_type(focused)
                    focused_is_password = _is_password(focused)
            except Exception:
                pass

            controls: list[ControlInfo] = []
            texts: list[str] = []
            try:
                for control, _depth in auto.WalkControl(window, maxDepth=6):
                    if len(controls) >= max_controls:
                        break
                    name = _safe_name(control)
                    ctype = _control_type(control)
                    password = _is_password(control)
                    value = ""
                    if not password:
                        try:
                            value = str(control.GetValuePattern().Value or "")
                        except Exception:
                            value = ""
                    if name or value:
                        controls.append(
                            ControlInfo(
                                name=name,
                                control_type=ctype,
                                value="" if password else value,
                                is_password=password,
                            )
                        )
                        if not password:
                            texts.append(name or value)
            except Exception as exc:
                logger.debug("UI walk failed: %s", exc)

            url = ""
            lowered = title.lower()
            if "chrome" in lowered or "edge" in lowered or "firefox" in lowered:
                url = title

            return WindowSnapshot(
                title=title,
                process_name=process_name,
                url=url,
                focused_name=focused_name,
                focused_type=focused_type,
                focused_is_password=focused_is_password,
                controls=controls,
                visible_text=" ".join(texts)[:1500],
            )
    except Exception as exc:
        logger.warning("UI Automation read failed: %s", exc)
        return WindowSnapshot()


def find_control_by_name(name: str, snapshot: WindowSnapshot | None = None) -> ControlInfo | None:
    needle = (name or "").strip().lower()
    if not needle:
        return None
    snap = snapshot or read_active_window()
    for control in snap.controls:
        if needle in (control.name or "").lower():
            return control
    return None
