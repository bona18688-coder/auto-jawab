"""Zero-popup Win32 WH_MOUSE_LL hook + keyboard monitor and screen capture."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import queue
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable

from PIL import Image, ImageGrab


@dataclass(frozen=True)
class MouseTriggerOption:
    """Selectable mouse trigger key (or modifier+click)."""

    key: str
    label: str
    vk_codes: tuple[int, ...]


MOUSE_TRIGGER_OPTIONS: dict[str, MouseTriggerOption] = {
    "middle": MouseTriggerOption("middle", "Middle-Click (Klik Scroll)", (0x04,)),
    "mouse4": MouseTriggerOption("mouse4", "Mouse4 (Tombol Samping 1)", (0x05,)),
    "mouse5": MouseTriggerOption("mouse5", "Mouse5 (Tombol Samping 2)", (0x06,)),
    "right": MouseTriggerOption("right", "Right-Click (Klik Kanan)", (0x02,)),
    "alt_left": MouseTriggerOption("alt_left", "Alt + Klik Kiri (Laptop/Touchpad)", (0x12, 0x01)),
}

VK_CONTROL = 0x11
VK_MENU = 0x12
VK_Q = 0x51
VK_W = 0x57
VK_F8 = 0x77
VK_F9 = 0x78
VK_F10 = 0x79

WH_MOUSE_LL = 14
HC_ACTION = 0
LLMHF_INJECTED = 0x01

WM_QUIT = 0x0012
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C

GA_ROOT = 2

if sys.platform == "win32":
    ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32
    _HOOK_PROC_TYPE = ctypes.WINFUNCTYPE(
        ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM
    )
    _USER32 = ctypes.WinDLL("user32", use_last_error=True)
    _KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        _DWMAPI = ctypes.WinDLL("dwmapi", use_last_error=True)
    except OSError:
        _DWMAPI = None

    _USER32.GetSystemMetrics.argtypes = [ctypes.c_int]
    _USER32.GetSystemMetrics.restype = ctypes.c_int
    _USER32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    _USER32.GetCursorPos.restype = wintypes.BOOL
    _USER32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _USER32.GetAsyncKeyState.restype = ctypes.c_short
    _USER32.WindowFromPoint.argtypes = [wintypes.POINT]
    _USER32.WindowFromPoint.restype = wintypes.HWND
    _USER32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    _USER32.GetAncestor.restype = wintypes.HWND
    _USER32.GetForegroundWindow.argtypes = []
    _USER32.GetForegroundWindow.restype = wintypes.HWND
    _USER32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _USER32.GetWindowRect.restype = wintypes.BOOL
    _USER32.SetWindowsHookExW.argtypes = [
        ctypes.c_int,
        _HOOK_PROC_TYPE,
        wintypes.HINSTANCE,
        wintypes.DWORD,
    ]
    _USER32.SetWindowsHookExW.restype = wintypes.HHOOK
    _USER32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    _USER32.UnhookWindowsHookEx.restype = wintypes.BOOL
    _USER32.CallNextHookEx.argtypes = [
        wintypes.HHOOK,
        ctypes.c_int,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    _USER32.CallNextHookEx.restype = ctypes.c_ssize_t
    _USER32.GetMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
    ]
    _USER32.GetMessageW.restype = ctypes.c_int
    _USER32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    _USER32.TranslateMessage.restype = wintypes.BOOL
    _USER32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    _USER32.DispatchMessageW.restype = ctypes.c_ssize_t
    _USER32.PostThreadMessageW.argtypes = [
        wintypes.DWORD,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    _USER32.PostThreadMessageW.restype = wintypes.BOOL

    _KERNEL32.GetCurrentThreadId.argtypes = []
    _KERNEL32.GetCurrentThreadId.restype = wintypes.DWORD
    _KERNEL32.GetConsoleWindow.argtypes = []
    _KERNEL32.GetConsoleWindow.restype = wintypes.HWND

    if _DWMAPI is not None:
        _DWMAPI.DwmGetWindowAttribute.argtypes = [
            wintypes.HWND,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        _DWMAPI.DwmGetWindowAttribute.restype = ctypes.c_long
else:
    ULONG_PTR = ctypes.c_uint64
    _HOOK_PROC_TYPE = None
    _USER32 = None
    _KERNEL32 = None
    _DWMAPI = None


class _MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", ctypes.c_ulong),
        ("flags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ULONG_PTR),
    ]


def enable_dpi_awareness() -> None:
    """Enable per-monitor DPI awareness so ImageGrab, GetCursorPos, and SetCursorPos align 1:1."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            _USER32.SetProcessDPIAware()
        except Exception:
            pass


def get_virtual_screen_bounds() -> tuple[int, int, int, int]:
    """Return (x, y, width, height) covering all connected displays."""
    if sys.platform == "win32" and _USER32 is not None:
        vx = int(_USER32.GetSystemMetrics(76))
        vy = int(_USER32.GetSystemMetrics(77))
        vw = int(_USER32.GetSystemMetrics(78))
        vh = int(_USER32.GetSystemMetrics(79))
        if vw > 0 and vh > 0:
            return vx, vy, vw, vh
        sw = int(_USER32.GetSystemMetrics(0))
        sh = int(_USER32.GetSystemMetrics(1))
        if sw > 0 and sh > 0:
            return 0, 0, sw, sh
    return 0, 0, 1920, 1080


def get_cursor_pos() -> tuple[int, int]:
    """Return current cursor position in virtual-screen physical pixels."""
    if sys.platform == "win32" and _USER32 is not None:
        pt = wintypes.POINT()
        if _USER32.GetCursorPos(ctypes.byref(pt)):
            return int(pt.x), int(pt.y)
    return (0, 0)


def get_root_window_at_point(x: int, y: int) -> int:
    """Return the root HWND under physical pixel (x, y), or 0 if unavailable."""
    if sys.platform != "win32" or _USER32 is None:
        return 0
    hwnd = _USER32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    if not hwnd:
        return 0
    return int(_USER32.GetAncestor(hwnd, GA_ROOT) or hwnd)


def get_window_bbox(hwnd: int) -> tuple[int, int, int, int] | None:
    """Return clamped (left, top, right, bottom) for a specific HWND."""
    if sys.platform != "win32" or not hwnd or _USER32 is None:
        return None
    vx, vy, vw, vh = get_virtual_screen_bounds()
    rect = wintypes.RECT()
    got_rect = False
    if _DWMAPI is not None:
        try:
            res = _DWMAPI.DwmGetWindowAttribute(
                hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect)
            )
            got_rect = res == 0
        except Exception:
            got_rect = False

    if not got_rect and not _USER32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None

    left = max(vx, int(rect.left))
    top = max(vy, int(rect.top))
    right = min(vx + vw, int(rect.right))
    bottom = min(vy + vh, int(rect.bottom))
    if right - left < 80 or bottom - top < 80:
        return None
    return (left, top, right, bottom)


def get_target_window_bbox(cursor_xy: tuple[int, int] | None = None) -> tuple[int, int, int, int]:
    """Capture the simulation window under cursor, falling back to foreground or screen."""
    vx, vy, vw, vh = get_virtual_screen_bounds()
    fallback = (vx, vy, vx + vw, vy + vh)
    if sys.platform != "win32" or _USER32 is None or _KERNEL32 is None:
        return fallback

    console_hwnd = int(_KERNEL32.GetConsoleWindow() or 0)
    if cursor_xy is not None:
        hwnd = get_root_window_at_point(cursor_xy[0], cursor_xy[1])
        if hwnd and hwnd != console_hwnd:
            bbox = get_window_bbox(hwnd)
            if bbox:
                return bbox

    fg = int(_USER32.GetForegroundWindow() or 0)
    if fg and fg != console_hwnd:
        bbox = get_window_bbox(fg)
        if bbox:
            return bbox

    return fallback


def normalize_bbox(p1: tuple[int, int], p2: tuple[int, int]) -> tuple[int, int, int, int]:
    """Normalize two (x, y) corners into (left, top, right, bottom)."""
    return (
        min(p1[0], p2[0]),
        min(p1[1], p2[1]),
        max(p1[0], p2[0]),
        max(p1[1], p2[1]),
    )


def compute_quick_capture_bbox(
    cursor_xy: tuple[int, int],
    box_size: tuple[int, int],
    bounds: tuple[int, int, int, int],
) -> tuple[int, int, int, int]:
    """Compute a clamped screen bounding box biased downward around the cursor.

    `bounds` can be either `(x, y, width, height)` virtual screen metrics or `(left, top, right, bottom)`?
    Expects `(vx, vy, vw, vh)`.
    """
    vx, vy, vw, vh = bounds
    width = min(max(240, box_size[0]), vw)
    height = min(max(180, box_size[1]), vh)
    cx, cy = cursor_xy

    left = cx - width // 2
    top = cy - int(height * 0.25)

    left = max(vx, min(left, vx + vw - width))
    top = max(vy, min(top, vy + vh - height))
    return (left, top, left + width, top + height)


def clamp_bbox_to_window(
    bbox: tuple[int, int, int, int],
    cursor_xy: tuple[int, int],
) -> tuple[int, int, int, int]:
    """Clamp capture box inside the non-console window under the cursor when large enough."""
    if sys.platform != "win32" or _KERNEL32 is None:
        return bbox
    console_hwnd = int(_KERNEL32.GetConsoleWindow() or 0)
    hwnd = get_root_window_at_point(cursor_xy[0], cursor_xy[1])
    if not hwnd or hwnd == console_hwnd:
        return bbox
    win_bbox = get_window_bbox(hwnd)
    if not win_bbox:
        return bbox

    left = max(bbox[0], win_bbox[0])
    top = max(bbox[1], win_bbox[1])
    right = min(bbox[2], win_bbox[2])
    bottom = min(bbox[3], win_bbox[3])
    if right - left >= 240 and bottom - top >= 180:
        return (left, top, right, bottom)
    return bbox


def grab_screen_bbox(bbox: tuple[int, int, int, int]) -> Image.Image:
    """Capture a screen bounding box, handling multi-monitor fallback cleanly."""
    try:
        return ImageGrab.grab(bbox=bbox, all_screens=True)
    except OSError:
        return ImageGrab.grab(bbox=bbox)


def _vk_down(vk: int) -> bool:
    if sys.platform != "win32" or _USER32 is None:
        return False
    return bool(_USER32.GetAsyncKeyState(vk) & 0x8000)


class GlobalInputMonitor:
    """Intercepts trigger mouse events via WH_MOUSE_LL (preventing browser scroll/back) + hotkeys."""

    DRAG_THRESHOLD_PX = 16
    MIN_CAPTURE_PX = 25

    def __init__(
        self,
        trigger_key: str,
        drag_only: bool,
        on_region_capture: Callable[[tuple[int, int, int, int]], None],
        on_quick_capture: Callable[[tuple[int, int]], None],
        on_window_capture: Callable[[tuple[int, int]], None],
        on_toggle_auto: Callable[[], None],
        on_toggle_active: Callable[[], None],
        on_quit: Callable[[], None],
        busy_check: Callable[[], bool],
    ) -> None:
        self.trigger_key = trigger_key
        self.drag_only = drag_only
        self.on_region_capture = on_region_capture
        self.on_quick_capture = on_quick_capture
        self.on_window_capture = on_window_capture
        self.on_toggle_auto = on_toggle_auto
        self.on_toggle_active = on_toggle_active
        self.on_quit = on_quit
        self.busy_check = busy_check

        self.active: bool = True
        self._stop_requested: bool = False

        self._pressing: bool = False
        self._dragging: bool = False
        self._start_xy: tuple[int, int] = (0, 0)
        self._last_xy: tuple[int, int] = (0, 0)

        self._event_queue: queue.SimpleQueue[tuple[str, object]] = queue.SimpleQueue()
        self._hook_handle: int = 0
        self._hook_thread: threading.Thread | None = None
        self._hook_thread_id: int = 0
        self._hook_proc_ref = None
        self._hook_active: bool = False

        self._prev_combos: dict[str, bool] = {
            "q": False,
            "w": False,
            "f8": False,
            "f9": False,
            "f10": False,
        }

    def stop(self) -> None:
        self._stop_requested = True
        if sys.platform == "win32" and _USER32 is not None and self._hook_thread_id:
            _USER32.PostThreadMessageW(self._hook_thread_id, WM_QUIT, 0, 0)

    def _matches_mouse_msg(self, wparam: int, mouse_data: int) -> tuple[bool, bool]:
        """Return (is_down, is_up) for the configured mouse trigger."""
        key = self.trigger_key
        if key == "middle":
            return (wparam == WM_MBUTTONDOWN, wparam == WM_MBUTTONUP)
        if key == "right":
            return (wparam == WM_RBUTTONDOWN, wparam == WM_RBUTTONUP)
        if key == "mouse4":
            xb = (mouse_data >> 16) & 0xFFFF
            return (wparam == WM_XBUTTONDOWN and xb == 1, wparam == WM_XBUTTONUP and xb == 1)
        if key == "mouse5":
            xb = (mouse_data >> 16) & 0xFFFF
            return (wparam == WM_XBUTTONDOWN and xb == 2, wparam == WM_XBUTTONUP and xb == 2)
        if key == "alt_left":
            return (
                wparam == WM_LBUTTONDOWN and _vk_down(VK_MENU),
                wparam == WM_LBUTTONUP,
            )
        return (False, False)

    def _start_mouse_hook_thread(self) -> None:
        if sys.platform != "win32" or _USER32 is None or _KERNEL32 is None or _HOOK_PROC_TYPE is None:
            return
        ready = threading.Event()

        def hook_worker() -> None:
            self._hook_thread_id = int(_KERNEL32.GetCurrentThreadId())
            console_hwnd = int(_KERNEL32.GetConsoleWindow() or 0)

            def low_level_proc(ncode: int, wparam: int, lparam: int) -> int:
                if ncode == HC_ACTION and lparam:
                    info = ctypes.cast(lparam, ctypes.POINTER(_MSLLHOOKSTRUCT)).contents
                    # Never block our own injected SendInput mouse clicks
                    if not (info.flags & LLMHF_INJECTED) and self.active and not self.busy_check():
                        x, y = int(info.pt.x), int(info.pt.y)
                        if wparam == WM_MOUSEMOVE and self._pressing:
                            self._last_xy = (x, y)
                            dist = max(abs(x - self._start_xy[0]), abs(y - self._start_xy[1]))
                            if not self._dragging and dist >= self.DRAG_THRESHOLD_PX:
                                self._dragging = True
                        else:
                            is_down, is_up = self._matches_mouse_msg(int(wparam), int(info.mouseData))
                            if is_down and not self._pressing:
                                # Keep right-click working inside our terminal console window
                                if self.trigger_key == "right" and console_hwnd:
                                    if get_root_window_at_point(x, y) == console_hwnd:
                                        return int(_USER32.CallNextHookEx(self._hook_handle, ncode, wparam, lparam))
                                self._pressing = True
                                self._dragging = False
                                self._start_xy = (x, y)
                                self._last_xy = (x, y)
                                return 1  # Swallow click so browser won't auto-scroll / go Back / open menu
                            if is_up and self._pressing:
                                was_drag = self._dragging
                                bbox = normalize_bbox(self._start_xy, (x, y))
                                self._pressing = False
                                self._dragging = False
                                if was_drag:
                                    if (bbox[2] - bbox[0]) >= self.MIN_CAPTURE_PX and (bbox[3] - bbox[1]) >= self.MIN_CAPTURE_PX:
                                        self._event_queue.put(("region", bbox))
                                elif not self.drag_only:
                                    self._event_queue.put(("quick", (x, y)))
                                return 1  # Swallow button release cleanly

                return int(_USER32.CallNextHookEx(self._hook_handle, ncode, wparam, lparam))

            self._hook_proc_ref = _HOOK_PROC_TYPE(low_level_proc)
            self._hook_handle = _USER32.SetWindowsHookExW(WH_MOUSE_LL, self._hook_proc_ref, None, 0)
            self._hook_active = bool(self._hook_handle)
            ready.set()

            if not self._hook_active:
                return

            msg = wintypes.MSG()
            while _USER32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                _USER32.TranslateMessage(ctypes.byref(msg))
                _USER32.DispatchMessageW(ctypes.byref(msg))

            if self._hook_handle:
                _USER32.UnhookWindowsHookEx(self._hook_handle)
                self._hook_handle = 0
            self._hook_active = False

        self._hook_thread = threading.Thread(target=hook_worker, daemon=True)
        self._hook_thread.start()
        ready.wait(timeout=1.0)

    def _is_mouse_trigger_down_poll(self, continuing: bool) -> bool:
        opt = MOUSE_TRIGGER_OPTIONS.get(self.trigger_key, MOUSE_TRIGGER_OPTIONS["middle"])
        if continuing:
            return _vk_down(opt.vk_codes[-1])
        return all(_vk_down(vk) for vk in opt.vk_codes)

    def _rising_edge(self, name: str, current: bool) -> bool:
        prev = self._prev_combos.get(name, False)
        self._prev_combos[name] = current
        return current and not prev

    def run_forever(self) -> None:
        """Start low-level mouse hook + keyboard polling loop until stopped."""
        self._start_mouse_hook_thread()
        try:
            while not self._stop_requested:
                self._drain_events()
                self._poll_keyboard_and_fallback()
                time.sleep(0.02)
        finally:
            self.stop()
            if self._hook_thread is not None:
                self._hook_thread.join(timeout=0.5)

    def _drain_events(self) -> None:
        while not self._event_queue.empty():
            kind, payload = self._event_queue.get_nowait()
            if kind == "region":
                self.on_region_capture(payload)  # type: ignore[arg-type]
            elif kind == "quick":
                self.on_quick_capture(payload)  # type: ignore[arg-type]

    def _poll_keyboard_and_fallback(self) -> None:
        if self._rising_edge("f10", _vk_down(VK_F10)):
            self.on_quit()
            self.stop()
            return

        if self._rising_edge("f9", _vk_down(VK_F9)):
            self.on_toggle_active()

        if self._rising_edge("f8", _vk_down(VK_F8)):
            self.on_toggle_auto()

        if not self.active or self.busy_check():
            if not self._hook_active:
                self._pressing = False
                self._dragging = False
            return

        ctrl_alt = _vk_down(VK_CONTROL) and _vk_down(VK_MENU)
        if self._rising_edge("q", ctrl_alt and _vk_down(VK_Q)):
            self.on_quick_capture(get_cursor_pos())
            return

        if self._rising_edge("w", ctrl_alt and _vk_down(VK_W)):
            self.on_window_capture(get_cursor_pos())
            return

        # Fallback mouse polling only if WH_MOUSE_LL could not be installed
        if not self._hook_active:
            pressed = self._is_mouse_trigger_down_poll(continuing=self._pressing)
            if pressed and not self._pressing:
                pos = get_cursor_pos()
                self._pressing = True
                self._dragging = False
                self._start_xy = pos
                self._last_xy = pos
            elif pressed and self._pressing:
                pos = get_cursor_pos()
                self._last_xy = pos
                dist = max(abs(pos[0] - self._start_xy[0]), abs(pos[1] - self._start_xy[1]))
                if not self._dragging and dist >= self.DRAG_THRESHOLD_PX:
                    self._dragging = True
            elif not pressed and self._pressing:
                was_drag = self._dragging
                bbox = normalize_bbox(self._start_xy, self._last_xy)
                last_xy = self._last_xy
                self._pressing = False
                self._dragging = False
                if was_drag:
                    if (bbox[2] - bbox[0]) >= self.MIN_CAPTURE_PX and (bbox[3] - bbox[1]) >= self.MIN_CAPTURE_PX:
                        self.on_region_capture(bbox)
                elif not self.drag_only:
                    self.on_quick_capture(last_xy)
