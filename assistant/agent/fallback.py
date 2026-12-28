"""Local command fallback when the LLM is unavailable."""

from __future__ import annotations

import re

from assistant.tools.registry import ToolRuntime


def handle_fallback(transcript: str, runtime: ToolRuntime) -> str | None:
    text = (transcript or "").strip()
    lowered = text.lower()
    if not lowered:
        return "I did not catch that. Please say it again."

    if any(phrase in lowered for phrase in ("what's on my screen", "whats on my screen", "what is on my screen", "read this page", "read the screen")):
        return runtime.get_screen_summary()
    if "notification" in lowered:
        return runtime.get_notifications()
    if "whatsapp" in lowered and any(word in lowered for word in ("check", "unread", "message", "any")):
        return runtime.check_whatsapp()
    if any(phrase in lowered for phrase in ("check my email", "check my emails", "any email", "unread email")):
        account = ""
        if "yahoo" in lowered:
            account = "Yahoo"
        elif "gmail" in lowered:
            account = "Gmail"
        return runtime.check_email(account=account)
    if lowered.startswith("open "):
        target = text[5:].strip()
        if any(target.lower().endswith(ext) for ext in (".pdf", ".docx", ".txt", ".doc")):
            return runtime.search_files(target)
        return runtime.open_app(target)
    file_match = re.search(r"(?:find|search for|where is)\s+(?:the\s+)?(?:file\s+)?(.+)", lowered)
    if file_match:
        return runtime.search_files(file_match.group(1))
    read_match = re.search(r"(?:read|summarize)\s+(?:the\s+)?(.+)", lowered)
    if read_match and any(ext in lowered for ext in (".pdf", ".docx", ".txt", "document", "pdf", "bill")):
        query = read_match.group(1)
        search = runtime.search_files(query)
        if runtime.last_file_matches and len(runtime.last_file_matches) == 1:
            mode = "full" if "read" in lowered and "summar" not in lowered else "summary"
            return runtime.read_document(str(runtime.last_file_matches[0].path), mode=mode)
        return search
    if "scroll down" in lowered:
        return runtime.scroll("down")
    if "scroll up" in lowered:
        return runtime.scroll("up")
    if "volume up" in lowered or "louder" in lowered:
        return runtime.set_volume("up")
    if "volume down" in lowered or "quieter" in lowered:
        return runtime.set_volume("down")
    if "mute" in lowered:
        return runtime.set_volume("mute")
    return None
