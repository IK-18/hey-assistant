"""Install and user-data locations.

Binaries live in %LOCALAPPDATA%\\HeyIKAssistant.
Persistent config, secrets, wake-word models, and logs live in
%APPDATA%\\HeyIKAssistant so upgrades never wipe them.

On non-Windows machines (unit tests, CI) both roots fall back to a
local `.heyik-data` folder or HEYIK_DATA_DIR.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from assistant import APP_NAME

_PACKAGE_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _PACKAGE_DIR.parent


def is_windows() -> bool:
    return sys.platform.startswith("win")


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def package_dir() -> Path:
    return _PACKAGE_DIR


def repo_root() -> Path:
    return _REPO_ROOT


def assets_dir() -> Path:
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            bundled = Path(meipass) / "assistant" / "assets"
            if bundled.exists():
                return bundled
            alt = Path(meipass) / "assets"
            if alt.exists():
                return alt
        exe_dir = Path(sys.executable).resolve().parent
        for candidate in (exe_dir / "assets", exe_dir / "assistant" / "assets"):
            if candidate.exists():
                return candidate
    return _PACKAGE_DIR / "assets"


def _override_root() -> Path | None:
    raw = os.environ.get("HEYIK_DATA_DIR")
    if raw:
        return Path(raw)
    return None


def user_data_dir() -> Path:
    override = _override_root()
    if override is not None:
        return override
    if is_windows():
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / APP_NAME
    return Path.home() / ".heyik-data" / APP_NAME


def install_dir() -> Path:
    if is_frozen():
        return Path(sys.executable).resolve().parent
    if is_windows():
        local = os.environ.get("LOCALAPPDATA")
        if local:
            return Path(local) / APP_NAME
    return _REPO_ROOT


def logs_dir() -> Path:
    return user_data_dir() / "logs"


def models_dir() -> Path:
    return user_data_dir() / "models"


def settings_path() -> Path:
    return user_data_dir() / "settings.yaml"


def env_path() -> Path:
    return user_data_dir() / ".env"


def bundled_settings_example() -> Path:
    for candidate in (
        assets_dir() / "settings.example.yaml",
        _REPO_ROOT / "settings.example.yaml",
        install_dir() / "settings.example.yaml",
    ):
        if candidate.exists():
            return candidate
    return _REPO_ROOT / "settings.example.yaml"


def bundled_env_example() -> Path:
    for candidate in (
        assets_dir() / ".env.example",
        _REPO_ROOT / ".env.example",
        install_dir() / ".env.example",
    ):
        if candidate.exists():
            return candidate
    return _REPO_ROOT / ".env.example"


def ensure_user_dirs() -> Path:
    root = user_data_dir()
    root.mkdir(parents=True, exist_ok=True)
    logs_dir().mkdir(parents=True, exist_ok=True)
    models_dir().mkdir(parents=True, exist_ok=True)
    return root


def resolve_model_file(name: str) -> Path | None:
    """Find a wake-word or VAD model in user models, assets, or install dir."""
    if not name:
        return None
    candidates = [
        Path(name),
        models_dir() / name,
        user_data_dir() / name,
        assets_dir() / name,
        install_dir() / name,
        _REPO_ROOT / name,
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None
