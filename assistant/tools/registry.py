"""Tool catalog used by the orchestrator."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from assistant.agent.safety import tool_requires_confirmation
from assistant.perception.notifications import get_recent_notifications, summarize_notifications
from assistant.perception.screen import capture_screenshot
from assistant.perception.ui_tree import read_active_window
from assistant.tools import desktop_interact, files, os_control
from assistant.tools.email_tool import EmailClient, spoken_unread_summary
from assistant.tools.whatsapp_tool import WhatsAppHelper


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., str]
    requires_confirmation: bool = False

    def openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


def _object(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    return schema


class ToolRuntime:
    def __init__(self, settings, email_client: EmailClient | None = None, whatsapp: WhatsAppHelper | None = None) -> None:
        self.settings = settings
        self.email = email_client or EmailClient(settings.email_accounts())
        self.whatsapp = whatsapp or WhatsAppHelper(
            prefer_desktop=bool(settings.get("whatsapp", "prefer_desktop", default=True)),
            web_url=str(settings.get("whatsapp", "web_url", default="https://web.whatsapp.com")),
        )
        self.last_file_matches = []
        self.pending_file_query = ""

    def specs(self) -> list[ToolSpec]:
        return [
            ToolSpec("get_screen_summary", "Describe the active window and what is on screen.", _object({}), self.get_screen_summary),
            ToolSpec("get_notifications", "Read recent Windows notifications.", _object({}), self.get_notifications),
            ToolSpec("open_app", "Open an application by name.", _object({"name": {"type": "string"}}, ["name"]), self.open_app),
            ToolSpec("switch_window", "Switch to a window by title.", _object({"title": {"type": "string"}}, ["title"]), self.switch_window),
            ToolSpec("close_window", "Close the current or named window.", _object({"title": {"type": "string"}}), self.close_window),
            ToolSpec("scroll", "Scroll the current window up or down.", _object({"direction": {"type": "string"}}), self.scroll),
            ToolSpec("set_volume", "Change volume: up, down, mute, unmute.", _object({"action": {"type": "string"}}, ["action"]), self.set_volume),
            ToolSpec("keyboard_shortcut", "Send a keyboard shortcut such as Ctrl+C.", _object({"keys": {"type": "string"}}, ["keys"]), self.keyboard_shortcut),
            ToolSpec("search_files", "Search for a file by name.", _object({"query": {"type": "string"}}, ["query"]), self.search_files),
            ToolSpec("open_file", "Open a file by path or by choosing a previous search match.", _object({"path": {"type": "string"}, "choice": {"type": "string"}}), self.open_file),
            ToolSpec("read_document", "Read or summarize a PDF, Word, or text document.", _object({"path": {"type": "string"}, "mode": {"type": "string"}}, ["path"]), self.read_document),
            ToolSpec("check_email", "Check unread email across accounts or one named account.", _object({"account": {"type": "string"}}), self.check_email),
            ToolSpec("read_email", "Read one email by account and uid.", _object({"account": {"type": "string"}, "uid": {"type": "string"}}, ["account", "uid"]), self.read_email),
            ToolSpec("draft_email", "Draft an email without sending it.", _object({"to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"}, "account": {"type": "string"}}, ["to", "body"]), self.draft_email),
            ToolSpec("send_email", "Send the current email draft. Requires spoken confirmation.", _object({"account": {"type": "string"}}), self.send_email, True),
            ToolSpec("check_whatsapp", "Check unread WhatsApp messages.", _object({}), self.check_whatsapp),
            ToolSpec("open_whatsapp_chat", "Open a WhatsApp chat.", _object({"contact": {"type": "string"}}, ["contact"]), self.open_whatsapp_chat),
            ToolSpec("draft_whatsapp", "Draft a WhatsApp reply without sending.", _object({"contact": {"type": "string"}, "message": {"type": "string"}}, ["contact", "message"]), self.draft_whatsapp),
            ToolSpec("send_whatsapp", "Send the current WhatsApp draft. Requires spoken confirmation.", _object({}), self.send_whatsapp, True),
            ToolSpec("click_control", "Click a named on-screen control.", _object({"name": {"type": "string"}}, ["name"]), self.click_control),
            ToolSpec("click_coordinates", "Click screen coordinates as a last resort.", _object({"x": {"type": "integer"}, "y": {"type": "integer"}, "label": {"type": "string"}}, ["x", "y"]), self.click_coordinates),
            ToolSpec("type_text", "Type text into the focused field.", _object({"text": {"type": "string"}}, ["text"]), self.type_text),
            ToolSpec("delete_file", "Delete a file. Requires spoken confirmation.", _object({"path": {"type": "string"}}, ["path"]), self.delete_file, True),
            ToolSpec("submit_form", "Submit the form on screen. Requires spoken confirmation.", _object({}), self.submit_form, True),
        ]

    def schemas(self) -> list[dict[str, Any]]:
        return [spec.openai_schema() for spec in self.specs()]

    def get(self, name: str) -> ToolSpec | None:
        for spec in self.specs():
            if spec.name == name:
                return spec
        return None

    def needs_confirmation(self, name: str, arguments: dict[str, Any]) -> bool:
        spec = self.get(name)
        if spec and spec.requires_confirmation:
            return True
        return tool_requires_confirmation(name, arguments)

    def run(self, name: str, arguments: dict[str, Any] | None = None) -> str:
        spec = self.get(name)
        if spec is None:
            return f"Unknown tool {name}."
        return spec.handler(**(arguments or {}))

    def get_screen_summary(self) -> str:
        window = read_active_window()
        notes = summarize_notifications(get_recent_notifications())
        try:
            capture_screenshot()
            shot_note = "I also captured the screen."
        except Exception:
            shot_note = ""
        return " ".join(part for part in (window.spoken_summary(), notes, shot_note) if part)

    def get_notifications(self) -> str:
        return summarize_notifications(get_recent_notifications())

    def open_app(self, name: str) -> str:
        favorites = self.settings.get("favorites", "apps", default={}) or {}
        return os_control.open_app(name, favorites=favorites)

    def switch_window(self, title: str) -> str:
        return os_control.switch_window(title)

    def close_window(self, title: str = "") -> str:
        return os_control.close_window(title)

    def scroll(self, direction: str = "down") -> str:
        return os_control.scroll(direction)

    def set_volume(self, action: str) -> str:
        return os_control.set_volume(action)

    def keyboard_shortcut(self, keys: str) -> str:
        return os_control.send_shortcut(keys)

    def search_files(self, query: str) -> str:
        matches = files.search_files(query, settings=self.settings)
        self.last_file_matches = matches
        self.pending_file_query = query
        outcome = files.disambiguate(matches)
        outcome.query = query
        return outcome.message

    def open_file(self, path: str = "", choice: str = "") -> str:
        if path:
            return files.open_file(path)
        if choice and self.last_file_matches:
            outcome = files.find_and_open(self.pending_file_query or choice, settings=self.settings, choice=choice)
            return outcome.message
        if len(self.last_file_matches) == 1:
            return files.open_file(self.last_file_matches[0].path)
        return "Tell me which file to open."

    def read_document(self, path: str, mode: str = "summary") -> str:
        return files.read_aloud_or_summarize(path, mode=mode)

    def check_email(self, account: str = "") -> str:
        items = self.email.check_unread(account_name=account or None)
        return spoken_unread_summary(items)

    def read_email(self, account: str, uid: str) -> str:
        return self.email.read_email(account, uid)

    def draft_email(self, to: str, body: str, subject: str = "", account: str = "") -> str:
        draft = self.email.draft(to=to, subject=subject or "(no subject)", body=body, account_name=account or None)
        return (
            f"Draft ready from {draft.account} to {draft.to}. "
            f"Subject: {draft.subject}. Message: {draft.body}"
        )

    def send_email(self, account: str = "") -> str:
        return self.email.send_draft(account_name=account or None)

    def check_whatsapp(self) -> str:
        return self.whatsapp.check_unread()

    def open_whatsapp_chat(self, contact: str) -> str:
        return self.whatsapp.open_chat(contact)

    def draft_whatsapp(self, contact: str, message: str) -> str:
        draft = self.whatsapp.draft_reply(contact, message)
        return f"WhatsApp draft to {draft.contact}: {draft.message}"

    def send_whatsapp(self) -> str:
        return self.whatsapp.send_draft()

    def click_control(self, name: str) -> str:
        return desktop_interact.click_control(name)

    def click_coordinates(self, x: int, y: int, label: str = "") -> str:
        return desktop_interact.click_coordinates(int(x), int(y))

    def type_text(self, text: str) -> str:
        return desktop_interact.dictate_into_focus(text)

    def delete_file(self, path: str) -> str:
        return files.delete_file(path)

    def submit_form(self) -> str:
        return os_control.send_shortcut("{Enter}")
