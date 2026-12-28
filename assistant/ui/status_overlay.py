"""Large, high-contrast status banner for listening / thinking / speaking.

The tray icon runs on the main thread and voice sessions run on workers, so
the overlay owns a dedicated UI thread and a ``queue.Queue``. On Windows it
is a topmost Win32 popup with ``WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW`` so it
never steals keyboard focus. On Linux and headless CI it is a no-op.
"""

from __future__ import annotations

import logging
import queue
import sys
import threading
import time
from typing import Any

from assistant.windows_com import com_initialized

logger = logging.getLogger("hey_ik.ui.status_overlay")

STATE_IDLE = "idle"
STATE_LISTENING = "listening"
STATE_THINKING = "thinking"
STATE_SPEAKING = "speaking"
STATE_ERROR = "error"

STATE_COPY = {
    STATE_LISTENING: ("Listening...", ""),
    STATE_THINKING: ("Thinking...", ""),
    STATE_SPEAKING: ("Speaking...", 'Say "Stop" to interrupt'),
    STATE_ERROR: ("Something went wrong.", ""),
}

# High-contrast accents on a near-black banner.
STATE_ACCENT = {
    STATE_LISTENING: (34, 197, 94),
    STATE_THINKING: (245, 158, 11),
    STATE_SPEAKING: (56, 189, 248),
    STATE_ERROR: (248, 113, 113),
}

NOTICE_SECONDS = 3.0


class StatusOverlay:
    """Thread-safe overlay controller. Subclasses implement the actual window."""

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self._queue: queue.Queue[tuple[Any, ...]] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._setup_error: BaseException | None = None
        self._started = False
        self.current_state = STATE_IDLE
        self.current_title = ""
        self.current_detail = ""

    def start(self) -> None:
        if not self.enabled or self._started:
            return
        self._stop.clear()
        self._ready = threading.Event()
        self._setup_error: BaseException | None = None
        self._started = True
        self._thread = threading.Thread(target=self._run, name="hey-ik-overlay", daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout=3.0):
            self.stop()
            raise TimeoutError("Status overlay UI thread did not start.")
        if self._setup_error is not None:
            error = self._setup_error
            self.stop()
            raise error

    def show(self, state: str, title: str = "", detail: str = "") -> None:
        if not self.enabled:
            return
        default_title, default_detail = STATE_COPY.get(state, (state, ""))
        self._queue.put(("show", state, title or default_title, detail if detail else default_detail))

    def notice(self, message: str, seconds: float = NOTICE_SECONDS) -> None:
        if not self.enabled:
            return
        self._queue.put(("notice", message, float(seconds)))

    def hide(self) -> None:
        if not self.enabled:
            return
        self._queue.put(("hide",))

    def stop(self) -> None:
        self._stop.set()
        self._queue.put(("stop",))
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._thread = None
        self._started = False
        self.current_state = STATE_IDLE
        self.current_title = ""
        self.current_detail = ""

    def _run(self) -> None:
        try:
            self._ui_setup()
            ready = getattr(self, "_ready", None)
            if ready is not None:
                ready.set()
            notice_deadline = 0.0
            while not self._stop.is_set():
                timeout = 0.05
                if notice_deadline:
                    timeout = max(0.01, min(0.05, notice_deadline - time.time()))
                try:
                    command = self._queue.get(timeout=timeout)
                except queue.Empty:
                    command = None
                if notice_deadline and time.time() >= notice_deadline:
                    notice_deadline = 0.0
                    self._apply_hide()
                if command is None:
                    self._ui_pump()
                    continue
                kind = command[0]
                if kind == "stop":
                    break
                if kind == "hide":
                    notice_deadline = 0.0
                    self._apply_hide()
                elif kind == "show":
                    notice_deadline = 0.0
                    _kind, state, title, detail = command
                    self._apply_show(str(state), str(title), str(detail))
                elif kind == "notice":
                    _kind, message, seconds = command
                    self._apply_show(STATE_ERROR, str(message), "")
                    notice_deadline = time.time() + max(0.2, float(seconds))
                self._ui_pump()
        except Exception as exc:
            self._setup_error = exc
            ready = getattr(self, "_ready", None)
            if ready is not None:
                ready.set()
            logger.exception("Status overlay UI thread failed")
        finally:
            try:
                self._ui_teardown()
            except Exception:
                logger.debug("Status overlay teardown failed", exc_info=True)

    def _apply_show(self, state: str, title: str, detail: str) -> None:
        self.current_state = state
        self.current_title = title
        self.current_detail = detail
        self._ui_show(state, title, detail)

    def _apply_hide(self) -> None:
        self.current_state = STATE_IDLE
        self.current_title = ""
        self.current_detail = ""
        self._ui_hide()

    def _ui_setup(self) -> None:
        return None

    def _ui_pump(self) -> None:
        return None

    def _ui_show(self, state: str, title: str, detail: str) -> None:
        return None

    def _ui_hide(self) -> None:
        return None

    def _ui_teardown(self) -> None:
        return None


class NullStatusOverlay(StatusOverlay):
    """No-op overlay used when disabled, on non-Windows, or if Win32 setup fails."""

    def start(self) -> None:
        self._started = True

    def show(self, state: str, title: str = "", detail: str = "") -> None:
        if not self.enabled:
            return
        default_title, default_detail = STATE_COPY.get(state, (state, ""))
        self._apply_show(state, title or default_title, detail if detail else default_detail)

    def notice(self, message: str, seconds: float = NOTICE_SECONDS) -> None:
        if not self.enabled:
            return
        self._apply_show(STATE_ERROR, message, "")

    def hide(self) -> None:
        if not self.enabled:
            return
        self._apply_hide()

    def stop(self) -> None:
        self._started = False
        self.current_state = STATE_IDLE
        self.current_title = ""
        self.current_detail = ""


def create_status_overlay(enabled: bool = True) -> StatusOverlay:
    if not enabled:
        return NullStatusOverlay(enabled=False)
    if not sys.platform.startswith("win"):
        return NullStatusOverlay(enabled=True)
    try:
        overlay = Win32StatusOverlay(enabled=True)
        overlay.start()
        return overlay
    except Exception as exc:
        logger.warning("Status overlay unavailable (%s); continuing without it.", exc)
        return NullStatusOverlay(enabled=False)


class Win32StatusOverlay(StatusOverlay):
    """Top-center Win32 pill that stays visible without taking focus."""

    def __init__(self, enabled: bool = True) -> None:
        super().__init__(enabled=enabled)
        self._hwnd = None
        self._wndproc = None
        self._class_atom = 0
        self._class_name = f"HeyIKStatusOverlay_{id(self)}"
        self._font_title = None
        self._font_detail = None
        self._bg_brush = None
        self._accent_brush = None
        self._visible = False
        self._paint_state = STATE_IDLE
        self._paint_title = ""
        self._paint_detail = ""
        self._width = 720
        self._height = 96

    def _run(self) -> None:
        with com_initialized():
            super()._run()

    def _ui_setup(self) -> None:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        kernel32 = ctypes.windll.kernel32
        self._configure_win32(ctypes, wintypes, user32, gdi32, kernel32)

        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass

        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

        overlay = self

        def _wndproc(hwnd, msg, wparam, lparam):
            WM_PAINT = 0x000F
            WM_MOUSEACTIVATE = 0x0021
            MA_NOACTIVATE = 3
            WM_NCHITTEST = 0x0084
            HTTRANSPARENT = -1
            if msg == WM_MOUSEACTIVATE:
                return MA_NOACTIVATE
            if msg == WM_NCHITTEST:
                return HTTRANSPARENT
            if msg == WM_PAINT:
                overlay._paint(hwnd)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc = WNDPROC(_wndproc)

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [
                ("style", wintypes.UINT),
                ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HCURSOR),
                ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR),
            ]

        hinstance = kernel32.GetModuleHandleW(None)
        wndclass = WNDCLASSW()
        wndclass.style = 0
        wndclass.lpfnWndProc = self._wndproc
        wndclass.cbClsExtra = 0
        wndclass.cbWndExtra = 0
        wndclass.hInstance = hinstance
        wndclass.hIcon = None
        wndclass.hCursor = None
        wndclass.hbrBackground = None
        wndclass.lpszMenuName = None
        wndclass.lpszClassName = self._class_name
        atom = user32.RegisterClassW(ctypes.byref(wndclass))
        if not atom:
            raise OSError("RegisterClassW failed for the status overlay.")
        self._class_atom = atom

        WS_POPUP = 0x80000000
        WS_EX_TOPMOST = 0x00000008
        WS_EX_TOOLWINDOW = 0x00000080
        WS_EX_NOACTIVATE = 0x08000000
        WS_EX_LAYERED = 0x00080000
        ex_style = WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_LAYERED
        hwnd = user32.CreateWindowExW(
            ex_style,
            self._class_name,
            "Hey IK",
            WS_POPUP,
            0,
            0,
            self._width,
            self._height,
            None,
            None,
            hinstance,
            None,
        )
        if not hwnd:
            raise OSError("CreateWindowExW failed for the status overlay.")
        self._hwnd = hwnd

        LWA_ALPHA = 0x2
        user32.SetLayeredWindowAttributes(hwnd, 0, 245, LWA_ALPHA)

        dpi = 96
        try:
            dpi = int(user32.GetDpiForSystem()) or 96
        except Exception:
            dpi = 96
        title_px = -int(round(26 * dpi / 72.0))
        detail_px = -int(round(16 * dpi / 72.0))
        FW_BOLD = 700
        FW_SEMIBOLD = 600
        DEFAULT_CHARSET = 1
        self._font_title = gdi32.CreateFontW(
            title_px, 0, 0, 0, FW_BOLD, 0, 0, 0, DEFAULT_CHARSET, 0, 0, 5, 0, "Segoe UI"
        )
        self._font_detail = gdi32.CreateFontW(
            detail_px, 0, 0, 0, FW_SEMIBOLD, 0, 0, 0, DEFAULT_CHARSET, 0, 0, 5, 0, "Segoe UI"
        )
        self._bg_brush = gdi32.CreateSolidBrush(0x000E0C0C)
        self._accent_brush = gdi32.CreateSolidBrush(0x005EC522)
        self._place_window()

    def _configure_win32(self, ctypes, wintypes, user32, gdi32, kernel32) -> None:
        LRESULT = ctypes.c_ssize_t
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = LRESULT
        user32.RegisterClassW.restype = wintypes.ATOM
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.DWORD,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.HWND,
            wintypes.HMENU,
            wintypes.HINSTANCE,
            wintypes.LPVOID,
        ]
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.DestroyWindow.argtypes = [wintypes.HWND]
        user32.InvalidateRect.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.BOOL]
        user32.UpdateWindow.argtypes = [wintypes.HWND]
        kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE
        gdi32.CreateSolidBrush.restype = wintypes.HBRUSH
        gdi32.CreateFontW.restype = wintypes.HFONT
        gdi32.CreateRoundRectRgn.restype = wintypes.HRGN
        gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]

    def _place_window(self) -> None:
        if not self._hwnd:
            return
        import ctypes

        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        SM_CXSCREEN = 0
        screen_w = int(user32.GetSystemMetrics(SM_CXSCREEN) or 1280)
        width = min(self._width, max(480, screen_w - 80))
        height = 118 if self._paint_detail else 92
        x = max(0, (screen_w - width) // 2)
        y = 28
        HWND_TOPMOST = -1
        SWP_NOACTIVATE = 0x0010
        SWP_SHOWWINDOW = 0x0040
        flags = SWP_NOACTIVATE | (SWP_SHOWWINDOW if self._visible else 0)
        user32.SetWindowPos(self._hwnd, HWND_TOPMOST, x, y, width, height, flags)
        region = gdi32.CreateRoundRectRgn(0, 0, width + 1, height + 1, 28, 28)
        if region:
            user32.SetWindowRgn(self._hwnd, region, True)
        self._width = width
        self._height = height

    def _ui_pump(self) -> None:
        if not self._hwnd:
            return
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        msg = wintypes.MSG()
        PM_REMOVE = 0x0001
        while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _ui_show(self, state: str, title: str, detail: str) -> None:
        self._paint_state = state
        self._paint_title = title
        self._paint_detail = detail
        self._visible = True
        if not self._hwnd:
            return
        import ctypes

        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        accent = STATE_ACCENT.get(state, (255, 255, 255))
        color = accent[0] | (accent[1] << 8) | (accent[2] << 16)
        if self._accent_brush:
            gdi32.DeleteObject(self._accent_brush)
        self._accent_brush = gdi32.CreateSolidBrush(color)
        self._place_window()
        SW_SHOWNOACTIVATE = 4
        user32.ShowWindow(self._hwnd, SW_SHOWNOACTIVATE)
        user32.InvalidateRect(self._hwnd, None, True)
        user32.UpdateWindow(self._hwnd)

    def _ui_hide(self) -> None:
        self._visible = False
        self._paint_state = STATE_IDLE
        if not self._hwnd:
            return
        import ctypes

        SW_HIDE = 0
        ctypes.windll.user32.ShowWindow(self._hwnd, SW_HIDE)

    def _paint(self, hwnd) -> None:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32

        class PAINTSTRUCT(ctypes.Structure):
            _fields_ = [
                ("hdc", wintypes.HDC),
                ("fErase", wintypes.BOOL),
                ("rcPaint", wintypes.RECT),
                ("fRestore", wintypes.BOOL),
                ("fIncUpdate", wintypes.BOOL),
                ("rgbReserved", ctypes.c_byte * 32),
            ]

        ps = PAINTSTRUCT()
        hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
        try:
            rect = wintypes.RECT()
            user32.GetClientRect(hwnd, ctypes.byref(rect))
            user32.FillRect(hdc, ctypes.byref(rect), self._bg_brush)
            accent_rect = wintypes.RECT(0, 0, 14, rect.bottom)
            user32.FillRect(hdc, ctypes.byref(accent_rect), self._accent_brush)
            gdi32.SetBkMode(hdc, 1)  # TRANSPARENT
            gdi32.SetTextColor(hdc, 0x00FFFFFF)
            DT_LEFT = 0x0000
            DT_VCENTER = 0x0004
            DT_SINGLELINE = 0x0020
            DT_NOPREFIX = 0x0800
            title_rect = wintypes.RECT(36, 10 if self._paint_detail else 0, rect.right - 20, 62 if self._paint_detail else rect.bottom)
            old = gdi32.SelectObject(hdc, self._font_title)
            user32.DrawTextW(
                hdc,
                self._paint_title,
                -1,
                ctypes.byref(title_rect),
                DT_LEFT | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX,
            )
            if self._paint_detail:
                gdi32.SetTextColor(hdc, 0x00E8E8E8)
                gdi32.SelectObject(hdc, self._font_detail)
                detail_rect = wintypes.RECT(36, 62, rect.right - 20, rect.bottom - 10)
                user32.DrawTextW(
                    hdc,
                    self._paint_detail,
                    -1,
                    ctypes.byref(detail_rect),
                    DT_LEFT | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX,
                )
            if old:
                gdi32.SelectObject(hdc, old)
        finally:
            user32.EndPaint(hwnd, ctypes.byref(ps))

    def _ui_teardown(self) -> None:
        import ctypes

        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        if self._hwnd:
            user32.DestroyWindow(self._hwnd)
            self._hwnd = None
        if self._class_atom:
            try:
                user32.UnregisterClassW(self._class_name, ctypes.windll.kernel32.GetModuleHandleW(None))
            except Exception:
                pass
            self._class_atom = 0
        for handle_name in ("_font_title", "_font_detail", "_bg_brush", "_accent_brush"):
            handle = getattr(self, handle_name)
            if handle:
                gdi32.DeleteObject(handle)
                setattr(self, handle_name, None)
