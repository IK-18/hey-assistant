"""Multimodal tool-calling loop with a hardcoded safety gate."""

from __future__ import annotations

import json
import logging
from typing import Any, Callable

from assistant.agent.fallback import handle_fallback
from assistant.agent.llm import FallbackLLMClient, LLMError
from assistant.agent.prompts import SYSTEM_PROMPT, build_user_preamble
from assistant.agent.safety import SafetyGate, is_stop_interrupt
from assistant.perception.notifications import get_recent_notifications, summarize_notifications
from assistant.perception.screen import capture_vision_screenshot
from assistant.perception.ui_tree import read_active_window
from assistant.tools.registry import ToolRuntime

logger = logging.getLogger("hey_ik.agent.orchestrator")

SpeakFn = Callable[[str], None]
ListenFn = Callable[[], str]


class Orchestrator:
    def __init__(
        self,
        settings,
        runtime: ToolRuntime | None = None,
        llm: Any | None = None,
        safety: SafetyGate | None = None,
        window_reader=None,
        notification_reader=None,
        screenshotter=None,
    ) -> None:
        self.settings = settings
        self.runtime = runtime or ToolRuntime(settings)
        self.llm = llm or FallbackLLMClient.from_settings(settings)
        self.window_reader = window_reader or read_active_window
        self.notification_reader = notification_reader or get_recent_notifications
        self.screenshotter = screenshotter or (
            lambda: capture_vision_screenshot(max_width=getattr(settings, "vision_max_width", 768))
        )
        self.safety = safety or SafetyGate(
            blocklist=settings.privacy_blocklist,
            pause_message=settings.privacy_pause_message,
            context_provider=lambda: self.window_reader().privacy_context(),
        )
        self.history: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]

    def handle(self, transcript: str, speak: SpeakFn, listen: ListenFn) -> str:
        text = (transcript or "").strip()
        if not text:
            reply = "I did not catch that. Please say it again."
            speak(reply)
            return reply
        if is_stop_interrupt(text):
            reply = "Okay."
            speak(reply)
            return reply

        window = self.window_reader()
        privacy = self.safety.current_privacy()
        notes = [] if privacy.blocked else self.notification_reader()
        image_data_url = None
        wants_screen = any(
            phrase in text.lower()
            for phrase in ("screen", "looking at", "this page", "what am i", "read this")
        )
        if wants_screen and not privacy.blocked:
            try:
                shot = self.screenshotter()
                mime = "image/jpeg" if shot.png_bytes[:2] == b"\xff\xd8" else "image/png"
                image_data_url = shot.as_data_url(mime)
            except Exception as exc:
                logger.info("Screenshot skipped: %s", exc)

        preamble = build_user_preamble(
            text,
            window_title="" if privacy.blocked else window.title,
            ui_summary="" if privacy.blocked else window.spoken_summary(),
            notifications_summary="" if privacy.blocked else summarize_notifications(notes),
            privacy_blocked=privacy.blocked,
        )
        self.history.append({"role": "user", "content": preamble})

        try:
            reply = self._run_llm_loop(speak, listen, image_data_url)
        except (LLMError, Exception) as exc:
            logger.warning("LLM loop failed (%s); trying local fallback.", exc)
            fallback = handle_fallback(text, self.runtime)
            reply = fallback or "I could not reach the language service. Please try again in a moment."

        self.history.append({"role": "assistant", "content": reply})
        speak(reply)
        return reply

    def _run_llm_loop(self, speak: SpeakFn, listen: ListenFn, image_data_url: str | None) -> str:
        max_rounds = int(self.settings.get("llm", "max_tool_rounds", default=6) or 6)
        tools = self.runtime.schemas()
        last_text = ""
        for round_index in range(max_rounds):
            result = self.llm.complete(self.history, tools=tools, image_data_url=image_data_url if round_index == 0 else None)
            tool_calls = result.get("tool_calls") or []
            last_text = (result.get("content") or "").strip()
            if not tool_calls:
                return last_text or "Okay."
            self.history.append(
                {
                    "role": "assistant",
                    "content": last_text,
                    "tool_calls": tool_calls,
                }
            )
            for call in tool_calls:
                name = call.get("name") or ""
                arguments = call.get("arguments") or {}
                tool_result = self._execute_tool(name, arguments, speak, listen)
                self.history.append(
                    {
                        "role": "tool",
                        "name": name,
                        "content": tool_result,
                    }
                )
        return last_text or "I finished that task."

    def _execute_tool(self, name: str, arguments: dict[str, Any], speak: SpeakFn, listen: ListenFn) -> str:
        preview = self._preview_for(name, arguments)
        gate = self.safety.authorize(
            name,
            arguments,
            speak=speak,
            listen=listen,
            preview=preview,
            force_confirmation=self.runtime.needs_confirmation(name, arguments),
        )
        if not gate.allowed:
            return gate.message
        try:
            result = self.runtime.run(name, arguments)
        except Exception as exc:
            logger.exception("Tool %s failed", name)
            result = f"That action failed: {exc}"
        logger.info("Tool %s -> %s", name, result[:200] if isinstance(result, str) else result)
        return result if isinstance(result, str) else json.dumps(result)

    def _preview_for(self, name: str, arguments: dict[str, Any]) -> str:
        if name == "send_email":
            draft = None
            account = arguments.get("account")
            if account and account in self.runtime.email.drafts:
                draft = self.runtime.email.drafts[account]
            elif self.runtime.email.drafts:
                draft = next(iter(self.runtime.email.drafts.values()))
            if draft:
                return (
                    f"I am about to send an email from {draft.account} to {draft.to}. "
                    f"The subject is {draft.subject}. The message says: {draft.body}"
                )
        if name == "send_whatsapp" and self.runtime.whatsapp.draft:
            draft = self.runtime.whatsapp.draft
            return f"I am about to send a WhatsApp message to {draft.contact}. It says: {draft.message}"
        return ""
