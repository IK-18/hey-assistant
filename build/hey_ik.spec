# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: --onedir --windowed bundle for Windows 10/11 x64."""

from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
ASSETS = ROOT / "assistant" / "assets"

datas = [
    (str(ASSETS), "assistant/assets"),
    (str(ROOT / "settings.example.yaml"), "."),
    (str(ROOT / ".env.example"), "."),
]
binaries = []
hiddenimports = [
    "pystray",
    "pystray._win32",
    "PIL",
    "PIL.Image",
    "sounddevice",
    "soundfile",
    "edge_tts",
    "pyttsx3",
    "pyttsx3.drivers",
    "pyttsx3.drivers.sapi5",
    "uiautomation",
    "comtypes",
    "assistant.windows_com",
    "assistant.ui",
    "assistant.ui.status_overlay",
    "winsdk",
    "winsdk.windows.ui.notifications.management",
    "pynput",
    "pynput.keyboard",
    "pygame",
    "onnxruntime",
    "numpy",
    "yaml",
    "dotenv",
    "httpx",
    "pypdf",
    "docx",
    "mss",
    "pvporcupine",
    "openwakeword",
    "openwakeword.model",
    "win32com",
    "win32com.client",
    "pythoncom",
    "pywintypes",
]

for package in ("edge_tts", "pystray", "uiautomation", "openwakeword", "pvporcupine"):
    try:
        pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
        datas += pkg_datas
        binaries += pkg_binaries
        hiddenimports += pkg_hidden
    except Exception:
        hiddenimports += collect_submodules(package)

try:
    datas += collect_data_files("onnxruntime")
except Exception:
    pass

optional_es = ROOT / "vendor" / "es.exe"
if optional_es.exists():
    binaries.append((str(optional_es), "."))

a = Analysis(
    [str(ROOT / "assistant" / "__main__.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="HeyIKAssistant",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ASSETS / "tray.ico") if (ASSETS / "tray.ico").exists() else None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="HeyIKAssistant",
)
