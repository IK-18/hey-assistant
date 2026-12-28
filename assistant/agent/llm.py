"""OpenAI-compatible multimodal tool-calling client with automatic fallback."""

from __future__ import annotations

import json
import logging
from typing import Any, Callable

import httpx

from assistant.providers import (
    ProviderEndpoint,
    configured_endpoints,
    is_retryable_error,
    join_url,
    request_headers,
)

logger = logging.getLogger("hey_ik.agent.llm")

HttpPost = Callable[..., httpx.Response]


class LLMError(RuntimeError):
    pass


def normalize_messages_for_openai(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert the orchestrator's internal history into Chat Completions messages."""
    normalized: list[dict[str, Any]] = []
    pending_ids: list[str] = []
    for message in messages:
        role = message.get("role")
        if role == "assistant" and message.get("tool_calls"):
            tool_calls = []
            pending_ids = []
            for index, call in enumerate(message.get("tool_calls") or []):
                call_id = str(call.get("id") or f"call_{index}")
                pending_ids.append(call_id)
                arguments = call.get("arguments") or {}
                if not isinstance(arguments, str):
                    arguments = json.dumps(arguments)
                tool_calls.append(
                    {
                        "id": call_id,
                        "type": "function",
                        "function": {"name": call.get("name"), "arguments": arguments},
                    }
                )
            normalized.append(
                {
                    "role": "assistant",
                    "content": message.get("content") or "",
                    "tool_calls": tool_calls,
                }
            )
            continue
        if role == "tool":
            call_id = str(message.get("tool_call_id") or (pending_ids.pop(0) if pending_ids else "call_0"))
            normalized.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": str(message.get("content") or ""),
                }
            )
            continue
        content = message.get("content") or ""
        normalized.append({"role": role, "content": content})
    return normalized


def attach_openai_image(messages: list[dict[str, Any]], image_data_url: str) -> list[dict[str, Any]]:
    """Attach exactly one screenshot to the latest user message."""
    cloned = [dict(message) for message in messages]
    for index in range(len(cloned) - 1, -1, -1):
        if cloned[index].get("role") == "user":
            text = cloned[index].get("content") or ""
            cloned[index]["content"] = [
                {"type": "text", "text": text if isinstance(text, str) else str(text)},
                {"type": "image_url", "image_url": {"url": image_data_url}},
            ]
            break
    return cloned


def parse_chat_completion(data: dict[str, Any]) -> dict[str, Any]:
    choices = data.get("choices") or []
    if not choices:
        raise LLMError("Provider returned no choices.")
    choice = choices[0].get("message") or {}
    content = choice.get("content") or ""
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
            elif isinstance(item, str):
                parts.append(item)
        content = "".join(parts)
    tool_calls = []
    for call in choice.get("tool_calls") or []:
        function = call.get("function") or {}
        args = function.get("arguments") or "{}"
        if isinstance(args, dict):
            parsed = args
        else:
            try:
                parsed = json.loads(args)
            except json.JSONDecodeError:
                parsed = {}
        tool_calls.append({"id": call.get("id"), "name": function.get("name"), "arguments": parsed})
    return {"content": str(content or ""), "tool_calls": tool_calls, "raw": choice}


class OpenAICompatibleClient:
    def __init__(
        self,
        endpoint: ProviderEndpoint,
        temperature: float = 0.3,
        timeout: float = 60.0,
        http_post: HttpPost | None = None,
    ) -> None:
        self.endpoint = endpoint
        self.temperature = temperature
        self.timeout = timeout
        self.http_post = http_post

    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        image_data_url: str | None = None,
    ) -> dict[str, Any]:
        if not self.endpoint.is_configured():
            raise LLMError(f"{self.endpoint.api_key_env} is missing.")
        payload_messages = normalize_messages_for_openai(messages)
        if image_data_url:
            payload_messages = attach_openai_image(payload_messages, image_data_url)
        body: dict[str, Any] = {
            "model": self.endpoint.model,
            "messages": payload_messages,
            "temperature": self.temperature,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        headers = request_headers(self.endpoint)
        headers["Content-Type"] = "application/json"
        url = join_url(self.endpoint.base_url, "/chat/completions")
        if self.http_post is not None:
            response = self.http_post(url, headers=headers, json=body, timeout=self.timeout)
        else:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.post(url, headers=headers, json=body)
        response.raise_for_status()
        return parse_chat_completion(response.json())


class FallbackLLMClient:
    """Try text or vision chains in order, skipping missing keys and retrying on 429/5xx."""

    def __init__(
        self,
        text_endpoints: list[ProviderEndpoint],
        vision_endpoints: list[ProviderEndpoint],
        temperature: float = 0.3,
        timeout: float = 60.0,
        http_post: HttpPost | None = None,
    ) -> None:
        self.text_endpoints = text_endpoints
        self.vision_endpoints = vision_endpoints
        self.temperature = temperature
        self.timeout = timeout
        self.http_post = http_post
        self.last_provider: str = ""
        self.last_model: str = ""

    @classmethod
    def from_settings(cls, settings, http_post: HttpPost | None = None) -> "FallbackLLMClient":
        text = configured_endpoints(settings.get("llm", "text_chain", default=[]) or [])
        vision = configured_endpoints(settings.get("llm", "vision_chain", default=[]) or [])
        return cls(
            text_endpoints=text,
            vision_endpoints=vision,
            temperature=float(settings.get("llm", "temperature", default=0.3) or 0.3),
            http_post=http_post,
        )

    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        image_data_url: str | None = None,
    ) -> dict[str, Any]:
        chain = self.vision_endpoints if image_data_url else self.text_endpoints
        kind = "vision" if image_data_url else "text"
        last_error: Exception | None = None
        attempted = 0
        for endpoint in chain:
            if not endpoint.is_configured():
                logger.info(
                    "Skipping %s provider %s because %s is not set.",
                    kind,
                    endpoint.name,
                    endpoint.api_key_env,
                )
                continue
            attempted += 1
            client = OpenAICompatibleClient(
                endpoint,
                temperature=self.temperature,
                timeout=self.timeout,
                http_post=self.http_post,
            )
            try:
                result = client.complete(messages, tools=tools, image_data_url=image_data_url)
                self.last_provider = endpoint.name
                self.last_model = endpoint.model
                if attempted > 1:
                    logger.info("LLM %s fallback succeeded with %s / %s.", kind, endpoint.name, endpoint.model)
                else:
                    logger.info("LLM %s used %s / %s.", kind, endpoint.name, endpoint.model)
                return result
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "LLM %s provider %s / %s failed (%s). Trying next fallback.",
                    kind,
                    endpoint.name,
                    endpoint.model,
                    exc,
                )
                if not is_retryable_error(exc) and not isinstance(exc, LLMError):
                    # Still fall through: a 400 on one free model should not strand the user.
                    continue
                continue
        if attempted == 0:
            raise LLMError(
                "No language-model API key is configured. Add GROQ_API_KEY and OPENROUTER_API_KEY to .env."
            )
        raise LLMError(f"All {kind} language-model providers failed: {last_error}")


# Backwards-compatible alias used by older call sites.
LLMClient = FallbackLLMClient
