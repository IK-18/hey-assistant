"""Hardcoded confirmation gate and privacy blocklist.

These checks live in Python, not in the LLM prompt. A tool marked
irreversible cannot run until the user speaks an explicit yes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

AFFIRMATIVE_EXACT = {
    "yes",
    "yes please",
    "yes send it",
    "yes go ahead",
    "send it",
    "go ahead",
    "please send it",
    "please go ahead",
    "yes do it",
    "do it",
    "confirm",
    "confirmed",
}

CANCEL_EXACT = {
    "no",
    "nope",
    "cancel",
    "stop",
    "quiet",
    "don't",
    "do not",
    "never mind",
    "nevermind",
    "abort",
}

IRREVERSIBLE_TOOLS = {
    "send_email",
    "send_whatsapp",
    "delete_file",
    "submit_form",
    "click_buy_pay_confirm",
}

PRIVACY_SENSITIVE_TOOLS = {
    "capture_screen",
    "get_screen_summary",
    "click_coordinates",
    "type_text",
    "dictate",
    "click_control",
    "submit_form",
}

DANGEROUS_CLICK_WORDS = (
    "buy",
    "pay",
    "purchase",
    "checkout",
    "confirm",
    "submit",
    "delete",
    "remove",
    "send",
    "place order",
    "transfer",
)

PASSWORD_FIELD_HINTS = (
    "password",
    "passwd",
    "pin",
    "passcode",
    "otp",
    "one-time",
)


def normalize_speech(text: str) -> str:
    cleaned = (text or "").strip().lower()
    cleaned = cleaned.replace("'", "")
    cleaned = re.sub(r"[^a-z0-9\s]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def is_explicit_confirmation(text: str) -> bool:
    """Accept only a clear spoken yes. Anything else cancels."""
    normalized = normalize_speech(text)
    if not normalized:
        return False
    if normalized in CANCEL_EXACT:
        return False
    if re.search(r"\b(no|nope|not|dont|do not|never|cancel|stop|wait)\b", normalized):
        return False
    if normalized in AFFIRMATIVE_EXACT:
        return True
    # Short phrases that still contain an explicit confirmation token.
    if len(normalized.split()) <= 6:
        if re.search(r"\bsend it\b", normalized):
            return True
        if re.search(r"\bgo ahead\b", normalized):
            return True
        if normalized.startswith("yes ") or normalized == "yes":
            return True
    return False


def is_stop_interrupt(text: str) -> bool:
    normalized = normalize_speech(text)
    if not normalized:
        return False
    return normalized in {"stop", "quiet", "please stop", "be quiet", "stop talking", "shut up"}


def click_requires_confirmation(target_name: str) -> bool:
    lowered = (target_name or "").lower()
    return any(word in lowered for word in DANGEROUS_CLICK_WORDS)


def tool_requires_confirmation(tool_name: str, arguments: dict[str, Any] | None = None) -> bool:
    arguments = arguments or {}
    if tool_name in IRREVERSIBLE_TOOLS:
        return True
    if tool_name in {"click_control", "click_coordinates"}:
        label = str(
            arguments.get("name")
            or arguments.get("label")
            or arguments.get("target")
            or arguments.get("description")
            or ""
        )
        return click_requires_confirmation(label)
    if tool_name == "keyboard_shortcut":
        keys = str(arguments.get("keys") or arguments.get("shortcut") or "").lower()
        if "delete" in keys or keys in {"enter", "return"} and arguments.get("submits"):
            return bool(arguments.get("irreversible"))
    return False


@dataclass
class PrivacyContext:
    window_title: str = ""
    url: str = ""
    process_name: str = ""
    focused_control_name: str = ""
    focused_control_type: str = ""
    is_password_field: bool = False
    extra_text: str = ""


@dataclass
class PrivacyDecision:
    blocked: bool
    reason: str = ""
    matched: str = ""


def _haystack(context: PrivacyContext) -> str:
    parts = [
        context.window_title,
        context.url,
        context.process_name,
        context.focused_control_name,
        context.focused_control_type,
        context.extra_text,
    ]
    return " ".join(part for part in parts if part).lower()


def evaluate_privacy(
    context: PrivacyContext,
    blocklist: Iterable[str] | None = None,
    pause_message: str = "This looks like a banking or password screen, so I'm pausing for your privacy.",
) -> PrivacyDecision:
    if context.is_password_field:
        return PrivacyDecision(True, pause_message, "password_field")

    focused = f"{context.focused_control_name} {context.focused_control_type}".lower()
    if any(hint in focused for hint in PASSWORD_FIELD_HINTS):
        return PrivacyDecision(True, pause_message, "password_field")
    if "password" in (context.focused_control_type or "").lower():
        return PrivacyDecision(True, pause_message, "password_field")

    haystack = _haystack(context)
    title = (context.window_title or "").lower()
    if "user account control" in title or title.strip() in {"uac", "windows security"}:
        return PrivacyDecision(True, pause_message, "uac")

    for item in blocklist or []:
        token = str(item).strip().lower()
        if token and token in haystack:
            return PrivacyDecision(True, pause_message, token)
    return PrivacyDecision(False)


def tool_is_privacy_sensitive(tool_name: str) -> bool:
    return tool_name in PRIVACY_SENSITIVE_TOOLS


@dataclass
class ConfirmationRequest:
    tool_name: str
    arguments: dict[str, Any]
    spoken_prompt: str


@dataclass
class GateResult:
    allowed: bool
    cancelled: bool = False
    privacy_blocked: bool = False
    message: str = ""
    confirmation_heard: str = ""


SpeakFn = Callable[[str], None]
ListenFn = Callable[[], str]


def build_confirmation_prompt(tool_name: str, arguments: dict[str, Any], preview: str = "") -> str:
    if preview:
        body = preview.strip()
    elif tool_name == "send_email":
        recipient = arguments.get("to") or arguments.get("recipient") or "the recipient"
        subject = arguments.get("subject") or "(no subject)"
        message = arguments.get("body") or arguments.get("message") or ""
        account = arguments.get("account") or arguments.get("account_name") or "your email"
        body = (
            f"I am about to send an email from {account} to {recipient}. "
            f"The subject is {subject}. The message says: {message}"
        )
    elif tool_name == "send_whatsapp":
        recipient = arguments.get("contact") or arguments.get("to") or "that chat"
        message = arguments.get("message") or arguments.get("body") or ""
        body = f"I am about to send a WhatsApp message to {recipient}. It says: {message}"
    elif tool_name == "delete_file":
        path = arguments.get("path") or arguments.get("name") or "that file"
        body = f"I am about to delete {path}. This cannot be undone."
    elif tool_name == "submit_form":
        body = "I am about to submit the form on screen."
    else:
        label = arguments.get("name") or arguments.get("label") or tool_name
        body = f"I am about to {label}."
    return f"{body} Should I go ahead? Say yes, send it, or go ahead. Anything else will cancel."


class SafetyGate:
    """Enforces privacy pauses and spoken confirmation in process."""

    def __init__(
        self,
        blocklist: Iterable[str] | None = None,
        pause_message: str = "This looks like a banking or password screen, so I'm pausing for your privacy.",
        context_provider: Callable[[], PrivacyContext] | None = None,
    ) -> None:
        self.blocklist = list(blocklist or [])
        self.pause_message = pause_message
        self.context_provider = context_provider or (lambda: PrivacyContext())

    def current_privacy(self) -> PrivacyDecision:
        return evaluate_privacy(self.context_provider(), self.blocklist, self.pause_message)

    def check_privacy_for_tool(self, tool_name: str) -> PrivacyDecision:
        if not tool_is_privacy_sensitive(tool_name):
            return PrivacyDecision(False)
        return self.current_privacy()

    def confirm(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        speak: SpeakFn,
        listen: ListenFn,
        preview: str = "",
    ) -> GateResult:
        prompt = build_confirmation_prompt(tool_name, arguments, preview=preview)
        speak(prompt)
        heard = listen() or ""
        if is_explicit_confirmation(heard):
            return GateResult(allowed=True, confirmation_heard=heard, message="Confirmed.")
        return GateResult(
            allowed=False,
            cancelled=True,
            confirmation_heard=heard,
            message="Okay, I cancelled that. Nothing was sent or changed.",
        )

    def authorize(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        speak: SpeakFn,
        listen: ListenFn,
        preview: str = "",
        force_confirmation: bool | None = None,
    ) -> GateResult:
        privacy = self.check_privacy_for_tool(tool_name)
        if privacy.blocked:
            speak(privacy.reason)
            return GateResult(
                allowed=False,
                privacy_blocked=True,
                message=privacy.reason,
            )

        needs = tool_requires_confirmation(tool_name, arguments) if force_confirmation is None else force_confirmation
        if needs:
            return self.confirm(tool_name, arguments, speak, listen, preview=preview)
        return GateResult(allowed=True, message="Allowed.")
