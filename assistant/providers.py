"""Shared helpers for OpenAI-compatible free and paid providers."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Iterable

import httpx

OPENROUTER_REFERER = "https://hey-ik.local"
OPENROUTER_TITLE = "Hey IK"

RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}


@dataclass
class ProviderEndpoint:
    name: str
    base_url: str
    api_key_env: str
    model: str
    extra_headers: dict[str, str] = field(default_factory=dict)

    def api_key(self) -> str:
        return (os.environ.get(self.api_key_env) or "").strip()

    def is_configured(self) -> bool:
        return bool(self.api_key() and self.base_url and self.model)

    @property
    def is_openrouter(self) -> bool:
        return "openrouter.ai" in (self.base_url or "").lower()


def parse_endpoint(item: dict[str, Any], default_name: str = "provider") -> ProviderEndpoint | None:
    if not isinstance(item, dict):
        return None
    model = str(item.get("model") or "").strip()
    base_url = str(item.get("base_url") or "").strip().rstrip("/")
    api_key_env = str(item.get("api_key_env") or "").strip()
    if not model or not base_url or not api_key_env:
        return None
    extra = item.get("extra_headers") or {}
    headers = {str(k): str(v) for k, v in extra.items()} if isinstance(extra, dict) else {}
    return ProviderEndpoint(
        name=str(item.get("name") or default_name),
        base_url=base_url,
        api_key_env=api_key_env,
        model=model,
        extra_headers=headers,
    )


def configured_endpoints(items: Iterable[dict[str, Any]] | None) -> list[ProviderEndpoint]:
    endpoints: list[ProviderEndpoint] = []
    for index, item in enumerate(items or []):
        endpoint = parse_endpoint(item, default_name=f"provider-{index + 1}")
        if endpoint is not None:
            endpoints.append(endpoint)
    return endpoints


def request_headers(endpoint: ProviderEndpoint) -> dict[str, str]:
    headers = {
        "Authorization": f"Bearer {endpoint.api_key()}",
    }
    if endpoint.is_openrouter:
        headers["HTTP-Referer"] = endpoint.extra_headers.get("HTTP-Referer", OPENROUTER_REFERER)
        headers["X-Title"] = endpoint.extra_headers.get("X-Title", OPENROUTER_TITLE)
        headers["X-OpenRouter-Title"] = endpoint.extra_headers.get("X-OpenRouter-Title", OPENROUTER_TITLE)
    headers.update(endpoint.extra_headers)
    return headers


def is_retryable_error(exc: BaseException) -> bool:
    if isinstance(exc, (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in RETRYABLE_STATUS or exc.response.status_code >= 500
    return False


def join_url(base_url: str, path: str) -> str:
    return f"{base_url.rstrip('/')}/{path.lstrip('/')}"
