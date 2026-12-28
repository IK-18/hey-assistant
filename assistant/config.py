"""Load settings.yaml and .env from the persistent user-data folder."""

from __future__ import annotations

import os
import shutil
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

from assistant.paths import (
    bundled_env_example,
    bundled_settings_example,
    ensure_user_dirs,
    env_path,
    repo_root,
    settings_path,
)

DEFAULT_SETTINGS: dict[str, Any] = {
    "wake_word": {
        "phrase": "Hey IK",
        "engine": "porcupine",
        "sensitivity": 0.55,
        "porcupine_model": "hey_ik.ppn",
        "openwakeword_model": "hey_ik.onnx",
        "hotkey": "f9",
        "hotkey_enabled": True,
    },
    "voice": {
        "tts_engine": "edge-tts",
        "edge_voice": "en-NG-AbeoNeural",
        "fallback": "pyttsx3",
        "rate": "+0%",
        "volume": "+0%",
        "speaking_rate_sapi": 175,
    },
    "stt": {
        "provider": "groq",
        "openai_model": "gpt-4o-mini-transcribe",
        "deepgram_model": "nova-2",
        "language": "en",
        "prompt_hint": (
            "Nigerian English. The speaker may say Hey IK, Stop, Quiet, "
            "yes, send it, or go ahead."
        ),
        "chain": [
            {
                "name": "groq-whisper-turbo",
                "base_url": "https://api.groq.com/openai/v1",
                "api_key_env": "GROQ_API_KEY",
                "model": "whisper-large-v3-turbo",
            },
            {
                "name": "groq-whisper-v3",
                "base_url": "https://api.groq.com/openai/v1",
                "api_key_env": "GROQ_API_KEY",
                "model": "whisper-large-v3",
            },
        ],
    },
    "llm": {
        "provider": "fallback",
        "model": "openai/gpt-oss-120b",
        "vision_model": "qwen/qwen3.8-27b",
        "max_tool_rounds": 6,
        "temperature": 0.3,
        "vision_max_width": 768,
        "text_chain": [
            {
                "name": "groq-gpt-oss-120b",
                "base_url": "https://api.groq.com/openai/v1",
                "api_key_env": "GROQ_API_KEY",
                "model": "openai/gpt-oss-120b",
            },
            {
                "name": "groq-qwen3.8-27b",
                "base_url": "https://api.groq.com/openai/v1",
                "api_key_env": "GROQ_API_KEY",
                "model": "qwen/qwen3.8-27b",
            },
            {
                "name": "openrouter-glm-5.3-free",
                "base_url": "https://openrouter.ai/api/v1",
                "api_key_env": "OPENROUTER_API_KEY",
                "model": "z-ai/glm-5.3:free",
            },
            {
                "name": "openrouter-free",
                "base_url": "https://openrouter.ai/api/v1",
                "api_key_env": "OPENROUTER_API_KEY",
                "model": "openrouter/free",
            },
        ],
        "vision_chain": [
            {
                "name": "groq-qwen3.8-27b-vision",
                "base_url": "https://api.groq.com/openai/v1",
                "api_key_env": "GROQ_API_KEY",
                "model": "qwen/qwen3.8-27b",
            },
            {
                "name": "openrouter-nemotron-vl-free",
                "base_url": "https://openrouter.ai/api/v1",
                "api_key_env": "OPENROUTER_API_KEY",
                "model": "nvidia/nemotron-3.5-super-vl:free",
            },
            {
                "name": "openrouter-gemma-4-free",
                "base_url": "https://openrouter.ai/api/v1",
                "api_key_env": "OPENROUTER_API_KEY",
                "model": "google/gemma-4-31b-it:free",
            },
            {
                "name": "openrouter-free-vision",
                "base_url": "https://openrouter.ai/api/v1",
                "api_key_env": "OPENROUTER_API_KEY",
                "model": "openrouter/free",
            },
        ],
    },
    "audio": {
        "sample_rate": 16000,
        "max_record_seconds": 18,
        "silence_ms": 900,
        "vad_threshold": 0.5,
        "thinking_cue_after_seconds": 1.5,
    },
    "email": {
        "accounts": [
            {
                "name": "Gmail",
                "preset": "gmail",
                "username_env": "GMAIL_ADDRESS",
                "password_env": "GMAIL_APP_PASSWORD",
            },
            {
                "name": "Yahoo",
                "preset": "yahoo",
                "username_env": "YAHOO_ADDRESS",
                "password_env": "YAHOO_APP_PASSWORD",
            },
        ]
    },
    "privacy": {
        "pause_message": (
            "This looks like a banking or password screen, so I'm pausing for your privacy."
        ),
        "blocklist": [
            "bank",
            "banking",
            "paypal",
            "password",
            "1password",
            "lastpass",
            "bitwarden",
            "keepass",
            "user account control",
            "windows security",
        ],
    },
    "files": {
        "everything_cli": "es.exe",
        "max_results": 12,
        "search_folders": ["Desktop", "Documents", "Downloads", "Pictures"],
    },
    "favorites": {"contacts": [], "apps": {}},
    "whatsapp": {"prefer_desktop": True, "web_url": "https://web.whatsapp.com"},
    "ui": {"status_overlay_enabled": True},
    "logging": {"level": "INFO", "max_bytes": 1048576, "backup_count": 5},
}


def _deep_merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    merged = deepcopy(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = deepcopy(value)
    return merged


def seed_user_config() -> None:
    """Copy example config into the user-data folder on first run."""
    ensure_user_dirs()
    dest_settings = settings_path()
    if not dest_settings.exists():
        example = bundled_settings_example()
        if example.exists():
            shutil.copyfile(example, dest_settings)
        else:
            dest_settings.write_text(yaml.safe_dump(DEFAULT_SETTINGS, sort_keys=False), encoding="utf-8")

    dest_env = env_path()
    if not dest_env.exists():
        example_env = bundled_env_example()
        if example_env.exists():
            shutil.copyfile(example_env, dest_env)
        else:
            dest_env.write_text("# Fill in API keys and email App Passwords.\n", encoding="utf-8")


def load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise ValueError(f"Settings file {path} must contain a mapping.")
    return data


@dataclass
class EmailAccountConfig:
    name: str
    preset: str = ""
    username_env: str = ""
    password_env: str = ""
    username: str = ""
    imap_host: str = ""
    imap_port: int = 993
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_starttls: bool = True
    smtp_ssl: bool = False
    from_name: str = ""

    def resolved_username(self) -> str:
        if self.username:
            return self.username
        if self.username_env:
            return os.environ.get(self.username_env, "")
        return ""

    def resolved_password(self) -> str:
        if self.password_env:
            return os.environ.get(self.password_env, "")
        return ""


@dataclass
class Settings:
    raw: dict[str, Any] = field(default_factory=lambda: deepcopy(DEFAULT_SETTINGS))

    def get(self, *keys: str, default: Any = None) -> Any:
        node: Any = self.raw
        for key in keys:
            if not isinstance(node, dict) or key not in node:
                return default
            node = node[key]
        return node

    @property
    def wake_phrase(self) -> str:
        return str(self.get("wake_word", "phrase", default="Hey IK"))

    @property
    def wake_engine(self) -> str:
        return str(self.get("wake_word", "engine", default="porcupine")).lower()

    @property
    def wake_sensitivity(self) -> float:
        return float(self.get("wake_word", "sensitivity", default=0.55))

    @property
    def hotkey(self) -> str:
        return str(self.get("wake_word", "hotkey", default="f9")).lower()

    @property
    def hotkey_enabled(self) -> bool:
        return bool(self.get("wake_word", "hotkey_enabled", default=True))

    @property
    def edge_voice(self) -> str:
        return str(self.get("voice", "edge_voice", default="en-NG-AbeoNeural"))

    @property
    def stt_provider(self) -> str:
        return str(self.get("stt", "provider", default="groq")).lower()

    @property
    def stt_prompt(self) -> str:
        return str(self.get("stt", "prompt_hint", default=""))

    @property
    def llm_provider(self) -> str:
        return str(self.get("llm", "provider", default="fallback")).lower()

    @property
    def llm_model(self) -> str:
        return str(self.get("llm", "model", default="openai/gpt-oss-120b"))

    @property
    def vision_model(self) -> str:
        return str(self.get("llm", "vision_model", default="qwen/qwen3.8-27b"))

    @property
    def vision_max_width(self) -> int:
        return int(self.get("llm", "vision_max_width", default=768) or 768)

    @property
    def privacy_blocklist(self) -> list[str]:
        items = self.get("privacy", "blocklist", default=[]) or []
        return [str(item).lower() for item in items]

    @property
    def status_overlay_enabled(self) -> bool:
        return bool(self.get("ui", "status_overlay_enabled", default=True))

    @property
    def privacy_pause_message(self) -> str:
        return str(
            self.get(
                "privacy",
                "pause_message",
                default="This looks like a banking or password screen, so I'm pausing for your privacy.",
            )
        )

    def email_accounts(self) -> list[EmailAccountConfig]:
        accounts: list[EmailAccountConfig] = []
        for item in self.get("email", "accounts", default=[]) or []:
            if not isinstance(item, dict) or not item.get("name"):
                continue
            accounts.append(
                EmailAccountConfig(
                    name=str(item["name"]),
                    preset=str(item.get("preset", "") or ""),
                    username_env=str(item.get("username_env", "") or ""),
                    password_env=str(item.get("password_env", "") or ""),
                    username=str(item.get("username", "") or ""),
                    imap_host=str(item.get("imap_host", "") or ""),
                    imap_port=int(item.get("imap_port", 993) or 993),
                    smtp_host=str(item.get("smtp_host", "") or ""),
                    smtp_port=int(item.get("smtp_port", 587) or 587),
                    smtp_starttls=bool(item.get("smtp_starttls", True)),
                    smtp_ssl=bool(item.get("smtp_ssl", False)),
                    from_name=str(item.get("from_name", "") or ""),
                )
            )
        return accounts


def load_settings(settings_file: Path | None = None, env_file: Path | None = None) -> Settings:
    """Load merged settings. Safe to call from tests with temp paths."""
    if settings_file is None and env_file is None:
        seed_user_config()
        settings_file = settings_path()
        env_file = env_path()
        # Development convenience: repo-root .env / settings.yaml win if present
        # and the user-data copies are still the unused examples.
        repo_env = repo_root() / ".env"
        repo_settings = repo_root() / "settings.yaml"
        if repo_env.exists():
            env_file = repo_env
        if repo_settings.exists():
            settings_file = repo_settings

    if env_file and Path(env_file).exists():
        load_dotenv(env_file, override=False)
    elif env_path().exists():
        load_dotenv(env_path(), override=False)

    overlay = load_yaml(Path(settings_file)) if settings_file else {}
    merged = _deep_merge(DEFAULT_SETTINGS, overlay)
    return Settings(raw=merged)
