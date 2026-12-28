import httpx

from assistant.agent.llm import FallbackLLMClient, OpenAICompatibleClient
from assistant.audio.stt import FallbackTranscriber, OpenAICompatibleTranscriber, build_transcriber
from assistant.config import Settings, load_settings
from assistant.providers import ProviderEndpoint, request_headers


def _response(status: int, payload: dict | None = None, url: str = "https://example.test") -> httpx.Response:
    request = httpx.Request("POST", url)
    return httpx.Response(status, json=payload or {}, request=request)


def _chat_ok(text: str = "Hello from fallback") -> dict:
    return {"choices": [{"message": {"role": "assistant", "content": text, "tool_calls": []}}]}


class RecordingPost:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def __call__(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        return self.handler(url, **kwargs)


def test_default_settings_use_free_groq_and_openrouter_chains(tmp_path):
    settings_file = tmp_path / "settings.yaml"
    env_file = tmp_path / ".env"
    settings_file.write_text("wake_word:\n  phrase: Hey IK\n", encoding="utf-8")
    env_file.write_text("", encoding="utf-8")
    settings = load_settings(settings_file=settings_file, env_file=env_file)
    assert settings.stt_provider == "groq"
    stt_models = [item["model"] for item in settings.get("stt", "chain")]
    assert stt_models == ["whisper-large-v3-turbo", "whisper-large-v3"]
    text_models = [item["model"] for item in settings.get("llm", "text_chain")]
    assert text_models == [
        "openai/gpt-oss-120b",
        "qwen/qwen3.8-27b",
        "z-ai/glm-5.3:free",
        "openrouter/free",
    ]
    vision_models = [item["model"] for item in settings.get("llm", "vision_chain")]
    assert vision_models[0] == "qwen/qwen3.8-27b"
    assert "nvidia/nemotron-3.5-super-vl:free" in vision_models
    assert settings.vision_max_width == 768


def test_stt_skips_unconfigured_providers(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "openai-key")
    settings = Settings()
    settings.raw["stt"]["provider"] = "openai"
    transcriber = build_transcriber(settings)
    # OpenAI is configured; Groq chain entries are skipped because GROQ_API_KEY is missing.
    assert isinstance(transcriber, OpenAICompatibleTranscriber)
    assert transcriber.endpoint.api_key_env == "OPENAI_API_KEY"


def test_stt_falls_back_from_turbo_to_v3_on_429(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    calls = []

    def handler(url, **kwargs):
        model = kwargs["data"]["model"]
        calls.append(model)
        if model == "whisper-large-v3-turbo":
            return _response(429, {"error": "rate limit"}, url=url)
        return _response(200, {"text": "check my yahoo mail"}, url=url)

    recorder = RecordingPost(handler)
    settings = Settings()
    transcriber = build_transcriber(settings, http_post=recorder)
    text = transcriber.transcribe(b"RIFF....wav")
    assert text == "check my yahoo mail"
    assert calls == ["whisper-large-v3-turbo", "whisper-large-v3"]
    assert all("api.groq.com/openai/v1/audio/transcriptions" in call["url"] for call in recorder.calls)
    assert recorder.calls[0]["data"]["prompt"].startswith("Nigerian English")


def test_text_chain_skips_missing_keys_and_falls_back_on_429(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    models = []

    def handler(url, **kwargs):
        model = kwargs["json"]["model"]
        models.append(model)
        if model == "z-ai/glm-5.3:free":
            return _response(429, {"error": "rate limited"}, url=url)
        return _response(200, _chat_ok("Opened Chrome."), url=url)

    client = FallbackLLMClient.from_settings(Settings(), http_post=RecordingPost(handler))
    result = client.complete([{"role": "user", "content": "Open Chrome"}])
    assert result["content"] == "Opened Chrome."
    assert models == ["z-ai/glm-5.3:free", "openrouter/free"]
    assert client.last_model == "openrouter/free"


def test_vision_chain_falls_back_on_server_error(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    models = []

    def handler(url, **kwargs):
        model = kwargs["json"]["model"]
        models.append(model)
        content = kwargs["json"]["messages"][-1]["content"]
        image_parts = [part for part in content if isinstance(part, dict) and part.get("type") == "image_url"]
        assert len(image_parts) == 1
        if model == "qwen/qwen3.8-27b":
            return _response(503, {"error": "unavailable"}, url=url)
        return _response(200, _chat_ok("You are looking at Chrome."), url=url)

    client = FallbackLLMClient.from_settings(Settings(), http_post=RecordingPost(handler))
    result = client.complete(
        [{"role": "user", "content": "What's on my screen?"}],
        image_data_url="data:image/jpeg;base64,abc",
    )
    assert "Chrome" in result["content"]
    assert models[0] == "qwen/qwen3.8-27b"
    assert models[1] == "nvidia/nemotron-3.5-super-vl:free"


def test_openrouter_headers_are_sent(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    endpoint = ProviderEndpoint(
        name="openrouter-free",
        base_url="https://openrouter.ai/api/v1",
        api_key_env="OPENROUTER_API_KEY",
        model="openrouter/free",
    )
    headers = request_headers(endpoint)
    assert headers["HTTP-Referer"]
    assert headers["X-Title"] == "Hey IK"

    captured = {}

    def handler(url, **kwargs):
        captured["headers"] = kwargs["headers"]
        captured["url"] = url
        return _response(200, _chat_ok("ok"), url=url)

    client = OpenAICompatibleClient(endpoint, http_post=RecordingPost(handler))
    client.complete([{"role": "user", "content": "hello"}])
    assert captured["url"].endswith("/chat/completions")
    assert captured["headers"]["HTTP-Referer"]
    assert captured["headers"]["X-Title"] == "Hey IK"
    assert captured["headers"]["Authorization"] == "Bearer or-key"


def test_optional_gemini_and_openai_entries_are_supported(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
    monkeypatch.setenv("OPENAI_API_KEY", "oai-key")
    settings = Settings()
    settings.raw["llm"]["text_chain"] = [
        {
            "name": "gemini-ai-studio",
            "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
            "api_key_env": "GEMINI_API_KEY",
            "model": "gemini-2.5-flash",
        },
        {
            "name": "openai",
            "base_url": "https://api.openai.com/v1",
            "api_key_env": "OPENAI_API_KEY",
            "model": "gpt-4o-mini",
        },
    ]
    urls = []

    def handler(url, **kwargs):
        urls.append(url)
        if "generativelanguage.googleapis.com" in url:
            raise httpx.TimeoutException("slow")
        return _response(200, _chat_ok("from openai"), url=url)

    client = FallbackLLMClient.from_settings(settings, http_post=RecordingPost(handler))
    result = client.complete([{"role": "user", "content": "hello"}])
    assert result["content"] == "from openai"
    assert any("generativelanguage.googleapis.com/v1beta/openai" in url for url in urls)
    assert any("api.openai.com/v1/chat/completions" in url for url in urls)


def test_fallback_transcriber_raises_when_every_model_fails(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")

    def handler(url, **kwargs):
        return _response(500, {"error": "nope"}, url=url)

    transcriber = build_transcriber(Settings(), http_post=RecordingPost(handler))
    assert isinstance(transcriber, FallbackTranscriber)
    try:
        transcriber.transcribe(b"RIFF")
        raised = False
    except Exception:
        raised = True
    assert raised
