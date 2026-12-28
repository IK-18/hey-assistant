"""WhatsApp Desktop helper for Windows 10 Store app and WhatsApp Web."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable

from assistant.perception.notifications import AppNotification, get_recent_notifications
from assistant.perception.ui_tree import WindowSnapshot, read_active_window
from assistant.tools.os_control import open_app
from assistant.windows_com import uiautomation_ready

logger = logging.getLogger("hey_ik.tools.whatsapp")


@dataclass
class WhatsAppDraft:
    contact: str
    message: str


class WhatsAppHelper:
    def __init__(
        self,
        prefer_desktop: bool = True,
        web_url: str = "https://web.whatsapp.com",
        notification_reader: Callable | None = None,
        window_reader: Callable[[], WindowSnapshot] | None = None,
        ui_actor: Callable | None = None,
        vision_click: Callable | None = None,
    ) -> None:
        self.prefer_desktop = prefer_desktop
        self.web_url = web_url
        self.notification_reader = notification_reader or get_recent_notifications
        self.window_reader = window_reader or read_active_window
        self.ui_actor = ui_actor
        self.vision_click = vision_click
        self.draft: WhatsAppDraft | None = None

    def unread_from_notifications(self) -> list[AppNotification]:
        items = self.notification_reader()
        return [item for item in items if "whatsapp" in (item.app or "").lower() or "whatsapp" in (item.title or "").lower()]

    def check_unread(self) -> str:
        notes = self.unread_from_notifications()
        window = self.window_reader()
        window_bits = []
        if "whatsapp" in (window.title or "").lower():
            for control in window.controls:
                label = control.name or control.value
                if label and "unread" in label.lower():
                    window_bits.append(label)
        if not notes and not window_bits:
            return "I do not see any unread WhatsApp messages."
        parts = []
        if notes:
            parts.append(f"You have {len(notes)} WhatsApp notification{'s' if len(notes) != 1 else ''}.")
            parts.extend(item.spoken() for item in notes[:5])
        if window_bits:
            parts.append("In the WhatsApp window I can see: " + "; ".join(window_bits[:5]))
        return " ".join(parts)

    def open_whatsapp(self) -> str:
        if self.ui_actor is not None:
            return self.ui_actor("open_app", "whatsapp")
        if self.prefer_desktop:
            result = open_app("whatsapp")
            if "could not" not in result.lower():
                return "Opening WhatsApp."
        return open_app(self.web_url)

    def open_chat(self, contact: str) -> str:
        self.open_whatsapp()
        if self.ui_actor is not None:
            return self.ui_actor("open_chat", contact)
        try:
            with uiautomation_ready() as auto:
                if auto is None:
                    raise RuntimeError("UI Automation is unavailable.")
                search = auto.EditControl(searchDepth=12, Name="Search input textbox")
                if not search.Exists(1, 0.2):
                    search = auto.EditControl(searchDepth=12, SubName="Search")
                if search.Exists(1, 0.2):
                    search.Click()
                    search.SendKeys("{Ctrl}a" + contact)
                    auto.SendKeys("{Enter}")
                    return f"Opening the chat with {contact}."
        except Exception as exc:
            logger.info("WhatsApp UI Automation chat open failed: %s", exc)
        if self.vision_click is not None:
            self.vision_click(contact)
            return f"Trying to open the chat with {contact}."
        return f"I opened WhatsApp. Please look for {contact} if the chat did not open."

    def draft_reply(self, contact: str, message: str) -> WhatsAppDraft:
        self.draft = WhatsAppDraft(contact=contact, message=message)
        self.open_chat(contact)
        if self.ui_actor is not None:
            self.ui_actor("type", message)
            return self.draft
        try:
            with uiautomation_ready() as auto:
                if auto is None:
                    raise RuntimeError("UI Automation is unavailable.")
                box = auto.EditControl(searchDepth=14, SubName="Type a message")
                if not box.Exists(1, 0.2):
                    box = auto.EditControl(searchDepth=14, Name="Type a message")
                if box.Exists(1, 0.2):
                    box.Click()
                    box.SendKeys(message)
        except Exception as exc:
            logger.info("WhatsApp compose box not found via UI Automation: %s", exc)
            if self.vision_click is not None:
                self.vision_click("compose")
                try:
                    with uiautomation_ready() as auto:
                        if auto is not None:
                            auto.SendKeys(message)
                except Exception:
                    pass
        return self.draft

    def send_draft(self) -> str:
        if self.draft is None:
            return "There is no WhatsApp draft waiting to send."
        contact = self.draft.contact
        if self.ui_actor is not None:
            self.ui_actor("send", contact)
            self.draft = None
            return f"Sent the WhatsApp message to {contact}."
        try:
            with uiautomation_ready() as auto:
                if auto is None:
                    raise RuntimeError("UI Automation is unavailable.")
                auto.SendKeys("{Enter}")
        except Exception as exc:
            logger.warning("WhatsApp send failed: %s", exc)
            return "I could not send the WhatsApp message."
        self.draft = None
        return f"Sent the WhatsApp message to {contact}."
