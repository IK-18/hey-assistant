"""Speech-to-text with a free Groq default and optional OpenAI / Deepgram."""

from __future__ import annotations

import logging
import os
from typing import Callable, Protocol

import httpx

from assistant.providers import (
    ProviderEndpoint,
    configured_endpoints,
    is_retryable_error,
    join_url,
    request_headers,
)

logger = logging.getLogger("hey_ik.audio.stt")

HttpPost = Callable[..., httpx.Response]


class SpeechToText(Protocol):
    def transcribe(self, wav_bytes: bytes) -> str: ...


class TranscriptionError(RuntimeError):
    pass


def _post(http_post: HttpPost | None, url: str, **kwargs) -> httpx.Response:
    if http_post is not None:
        return http_post(url, **kwargs)
    timeout = kwargs.pop("timeout", 45.0)
    with httpx.Client(timeout=timeout) as client:
        return client.post(url, **kwargs)


class OpenAICompatibleTranscriber:
    """Groq, OpenAI, or any OpenAI-compatible /audio/transcriptions endpoint."""

    def __init__(
        self,
        endpoint: ProviderEndpoint,
        language: str = "en",
        prompt: str = "",
        http_post: HttpPost | None = None,
    ) -> None:
        self.endpoint = endpoint
        self.language = language
        self.prompt = prompt
        self.http_post = http_post

    def transcribe(self, wav_bytes: bytes) -> str:
        if not wav_bytes:
            return ""
        if not self.endpoint.is_configured():
            raise TranscriptionError(f"{self.endpoint.api_key_env} is missing.")
        files = {"file": ("speech.wav", wav_bytes, "audio/wav")}
        data = {"model": self.endpoint.model, "language": self.language}
        if self.prompt:
            data["prompt"] = self.prompt
        headers = request_headers(self.endpoint)
        response = _post(
            self.http_post,
            join_url(self.endpoint.base_url, "/audio/transcriptions"),
            headers=headers,
            data=data,
            files=files,
        )
        response.raise_for_status()
        payload = response.json()
        text = str(payload.get("text") or "").strip()
        logger.info("STT (%s / %s) heard %d characters.", self.endpoint.name, self.endpoint.model, len(text))
        return text


class DeepgramTranscriber:
    def __init__(
        self,
        api_key: str,
        model: str = "nova-2",
        language: str = "en",
        prompt: str = "",
        http_post: HttpPost | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.language = language
        self.prompt = prompt
        self.http_post = http_post

    def transcribe(self, wav_bytes: bytes) -> str:
        if not wav_bytes:
            return ""
        if not self.api_key:
            raise TranscriptionError("DEEPGRAM_API_KEY is missing.")
        params = {
            "model": self.model,
            "language": self.language,
            "smart_format": "true",
            "punctuate": "true",
        }
        if self.prompt:
            params["keywords"] = "Hey IK:2,Stop:2,Quiet:2"
        headers = {
            "Authorization": f"Token {self.api_key}",
            "Content-Type": "audio/wav",
        }
        response = _post(
            self.http_post,
            "https://api.deepgram.com/v1/listen",
            headers=headers,
            params=params,
            content=wav_bytes,
        )
        response.raise_for_status()
        payload = response.json()
        try:
            text = payload["results"]["channels"][0]["alternatives"][0]["transcript"]
        except (KeyError, IndexError, TypeError):
            text = ""
        text = str(text or "").strip()
        logger.info("STT (Deepgram) heard %d characters.", len(text))
        return text


class FallbackTranscriber:
    """Walk a provider/model chain, skipping missing keys and retrying on 429/5xx."""

    def __init__(self, backends: list[SpeechToText], labels: list[str] | None = None) -> None:
        self.backends = backends
        self.labels = labels or [f"backend-{index}" for index in range(len(backends))]

    def transcribe(self, wav_bytes: bytes) -> str:
        if not wav_bytes:
            return ""
        if not self.backends:
            raise TranscriptionError("No speech-to-text provider is configured. Add GROQ_API_KEY to .env.")
        last_error: Exception | None = None
        for index, backend in enumerate(self.backends):
            label = self.labels[index]
            try:
                text = backend.transcribe(wav_bytes)
                if index > 0:
                    logger.info("STT fallback succeeded with %s.", label)
                return text
            except Exception as exc:
                last_error = exc
                retryable = is_retryable_error(exc) or isinstance(exc, TranscriptionError)
                logger.warning("STT %s failed (%s). Trying next model if available.", label, exc)
                if not retryable and index == len(self.backends) - 1:
                    break
                continue
        raise TranscriptionError(f"All speech-to-text providers failed: {last_error}")


class NullTranscriber:
    def transcribe(self, wav_bytes: bytes) -> str:
        return ""


def _openai_endpoint(model: str) -> ProviderEndpoint:
    return ProviderEndpoint(
        name="openai",
        base_url="https://api.openai.com/v1",
        api_key_env="OPENAI_API_KEY",
        model=model,
    )


def build_transcriber(settings, http_post: HttpPost | None = None) -> SpeechToText:
    prompt = settings.stt_prompt
    language = str(settings.get("stt", "language", default="en"))
    provider = settings.stt_provider
    backends: list[SpeechToText] = []
    labels: list[str] = []

    if provider == "deepgram":
        backends.append(
            DeepgramTranscriber(
                api_key=os.environ.get("DEEPGRAM_API_KEY", ""),
                model=str(settings.get("stt", "deepgram_model", default="nova-2")),
                language=language,
                prompt=prompt,
                http_post=http_post,
            )
        )
        labels.append("deepgram")
    elif provider == "openai":
        endpoint = _openai_endpoint(str(settings.get("stt", "openai_model", default="gpt-4o-mini-transcribe")))
        if endpoint.is_configured():
            backends.append(OpenAICompatibleTranscriber(endpoint, language=language, prompt=prompt, http_post=http_post))
            labels.append(f"openai/{endpoint.model}")
        else:
            logger.info("Skipping OpenAI STT because OPENAI_API_KEY is not set.")

    chain_items = settings.get("stt", "chain", default=[]) or []
    for endpoint in configured_endpoints(chain_items):
        if not endpoint.is_configured():
            logger.info("Skipping STT provider %s because %s is not set.", endpoint.name, endpoint.api_key_env)
            continue
        backends.append(OpenAICompatibleTranscriber(endpoint, language=language, prompt=prompt, http_post=http_post))
        labels.append(f"{endpoint.name}/{endpoint.model}")

    if not backends:
        logger.warning("No STT API key is configured.")
        return NullTranscriber()
    if len(backends) == 1:
        return backends[0]
    return FallbackTranscriber(backends, labels)
