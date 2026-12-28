"""COM and UIAutomation initialization for Windows worker threads.

Voice sessions run on background threads. UIAutomationCore.dll and SAPI5
both require COM on the calling thread *before* the first COM/UIA call.
Importing ``uiautomation`` does not initialize COM; the first control
lookup does, and fails with ``CoInitialize has not been called`` when the
thread never entered an STA.
"""

from __future__ import annotations

import logging
import sys
import threading
from contextlib import contextmanager
from typing import Any, Iterator

logger = logging.getLogger("hey_ik.windows_com")

# https://learn.microsoft.com/windows/win32/api/combaseapi/nf-combaseapi-coinitializeex
COINIT_APARTMENTTHREADED = 0x2
S_OK = 0
S_FALSE = 1
# HRESULT 0x80010106 — COM already initialized with a different apartment model.
RPC_E_CHANGED_MODE = -2147417850

_tls = threading.local()


def is_windows() -> bool:
    return sys.platform.startswith("win")


def _state() -> threading.local:
    if not hasattr(_tls, "com_depth"):
        _tls.com_depth = 0
        _tls.com_owned = False
        _tls.uia_depth = 0
        _tls.uia_initializer = None
    return _tls


def _hresult(value: Any) -> int:
    hr = int(value)
    if hr > 0x7FFFFFFF:
        hr -= 0x100000000
    return hr


def co_initialize_ex(ole32: Any | None = None) -> tuple[int, bool]:
    """Initialize COM as STA on this thread.

    Returns ``(hresult, should_uninitialize)``. ``S_OK`` and ``S_FALSE`` both
    require a matching ``CoUninitialize``. ``RPC_E_CHANGED_MODE`` means COM is
    already live with another model, so this helper leaves it alone.
    """
    if ole32 is None:
        import ctypes

        ole32 = ctypes.windll.ole32
        ole32.CoInitializeEx.restype = ctypes.c_long
    hr = _hresult(ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED))
    if hr in (S_OK, S_FALSE):
        return hr, True
    if hr == RPC_E_CHANGED_MODE:
        logger.debug("COM already initialized with a different apartment model.")
        return hr, False
    logger.debug("CoInitializeEx returned HRESULT %s", hr)
    return hr, False


def co_uninitialize(ole32: Any | None = None) -> None:
    if ole32 is None:
        import ctypes

        ole32 = ctypes.windll.ole32
    try:
        ole32.CoUninitialize()
    except Exception as exc:
        logger.debug("CoUninitialize failed: %s", exc)


@contextmanager
def com_initialized(ole32: Any | None = None) -> Iterator[None]:
    """Ensure COM is initialized on the current thread for the duration of the block.

    Nested calls on the same thread share one initialization. No-op on non-Windows.
    """
    if not is_windows() and ole32 is None:
        yield
        return

    state = _state()
    entered = False
    if state.com_depth == 0:
        try:
            _hr, owned = co_initialize_ex(ole32=ole32)
            state.com_owned = owned
        except Exception as exc:
            logger.debug("COM initialization skipped: %s", exc)
            state.com_owned = False
        entered = True
    state.com_depth += 1
    try:
        yield
    finally:
        state.com_depth -= 1
        if entered and state.com_depth == 0 and state.com_owned:
            try:
                co_uninitialize(ole32=ole32)
            except Exception as exc:
                logger.debug("COM uninitialize skipped: %s", exc)
            state.com_owned = False


def load_uiautomation() -> Any | None:
    """Import uiautomation after COM is ready. Returns None if unavailable.

    The import stays lazy: the package is Windows-only, and COM must be
    initialized on this thread before UIAutomationCore.dll is loaded.
    """
    try:
        import uiautomation as auto
    except Exception as exc:
        logger.debug("uiautomation is unavailable: %s", exc)
        return None
    return auto


def _enter_uia_initializer(auto: Any) -> Any | None:
    initializer_cls = getattr(auto, "UIAutomationInitializerInThread", None)
    if initializer_cls is None:
        initialize = getattr(auto, "InitializeUIAutomationInCurrentThread", None)
        if callable(initialize):
            initialize()
        return None
    initializer = initializer_cls()
    enter = getattr(initializer, "__enter__", None)
    if callable(enter):
        enter()
    return initializer


def _exit_uia_initializer(auto: Any, initializer: Any | None) -> None:
    if initializer is not None:
        exit_ = getattr(initializer, "__exit__", None)
        if callable(exit_):
            exit_(None, None, None)
            return
        uninit = getattr(initializer, "Uninitialize", None)
        if callable(uninit):
            uninit()
            return
    uninitialize = getattr(auto, "UninitializeUIAutomationInCurrentThread", None)
    if callable(uninitialize):
        try:
            uninitialize()
        except Exception as exc:
            logger.debug("UninitializeUIAutomationInCurrentThread failed: %s", exc)


@contextmanager
def uiautomation_ready() -> Iterator[Any | None]:
    """Initialize COM, import uiautomation, and enter UIAutomationInitializerInThread.

    Yields the ``uiautomation`` module, or ``None`` when it cannot be loaded
    (Linux CI, missing package). Safe to nest on the same thread.
    """
    with com_initialized():
        auto = load_uiautomation()
        if auto is None:
            yield None
            return

        state = _state()
        entered = False
        if state.uia_depth == 0:
            try:
                state.uia_initializer = _enter_uia_initializer(auto)
            except Exception as exc:
                logger.debug("UIAutomation thread initializer failed: %s", exc)
                state.uia_initializer = None
            entered = True
        state.uia_depth += 1
        try:
            yield auto
        finally:
            state.uia_depth -= 1
            if entered and state.uia_depth == 0:
                try:
                    _exit_uia_initializer(auto, state.uia_initializer)
                except Exception as exc:
                    logger.debug("UIAutomation thread uninitialize failed: %s", exc)
                state.uia_initializer = None
