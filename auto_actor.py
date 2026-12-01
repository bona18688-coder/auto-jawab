"""Windows browser activation, SendInput mouse clicking, and Unicode essay typing."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import sys
import time
from typing import Iterable

import pyperclip

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

VK_CONTROL = 0x11
VK_V = 0x56
GA_ROOT = 2

if sys.platform == "win32":
    ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32
    _USER32 = ctypes.WinDLL("user32", use_last_error=True)
    _KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
else:
    ULONG_PTR = ctypes.c_uint64
    _USER32 = None
    _KERNEL32 = None


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ULONG_PTR),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ULONG_PTR),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.c_ulong),
        ("wParamL", ctypes.c_ushort),
        ("wParamH", ctypes.c_ushort),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_ulong),
        ("union", _INPUT_UNION),
    ]


if sys.platform == "win32" and _USER32 is not None and _KERNEL32 is not None:
    _USER32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _USER32.GetAsyncKeyState.restype = ctypes.c_short
    _USER32.WindowFromPoint.argtypes = [wintypes.POINT]
    _USER32.WindowFromPoint.restype = wintypes.HWND
    _USER32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    _USER32.GetAncestor.restype = wintypes.HWND
    _USER32.GetForegroundWindow.argtypes = []
    _USER32.GetForegroundWindow.restype = wintypes.HWND
    _USER32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _USER32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _USER32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    _USER32.AttachThreadInput.restype = wintypes.BOOL
    _USER32.IsIconic.argtypes = [wintypes.HWND]
    _USER32.IsIconic.restype = wintypes.BOOL
    _USER32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _USER32.ShowWindow.restype = wintypes.BOOL
    _USER32.BringWindowToTop.argtypes = [wintypes.HWND]
    _USER32.BringWindowToTop.restype = wintypes.BOOL
    _USER32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _USER32.SetForegroundWindow.restype = wintypes.BOOL
    _USER32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
    _USER32.AllowSetForegroundWindow.restype = wintypes.BOOL
    _USER32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    _USER32.SetWindowPos.restype = wintypes.BOOL
    _USER32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
    _USER32.SetCursorPos.restype = wintypes.BOOL
    _USER32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
    _USER32.MapVirtualKeyW.restype = wintypes.UINT
    _USER32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
    _USER32.SendInput.restype = wintypes.UINT
    _KERNEL32.GetCurrentThreadId.argtypes = []
    _KERNEL32.GetCurrentThreadId.restype = wintypes.DWORD


def wait_keys_released(vk_codes: Iterable[int], timeout_sec: float = 0.8) -> None:
    """Wait briefly until modifier or trigger keys are released so automated inputs stay clean."""
    if sys.platform != "win32" or _USER32 is None:
        return
    codes = list(vk_codes)
    if not codes:
        return
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        if not any(bool(_USER32.GetAsyncKeyState(vk) & 0x8000) for vk in codes):
            return
        time.sleep(0.02)


def focus_window_at_point(x: int, y: int) -> None:
    """Bring the root window at (x, y) to the foreground so browser inputs register immediately."""
    if sys.platform != "win32" or _USER32 is None or _KERNEL32 is None:
        return
    hwnd = _USER32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    if not hwnd:
        return
    root_hwnd = _USER32.GetAncestor(hwnd, GA_ROOT) or hwnd
    fg_hwnd = _USER32.GetForegroundWindow()
    if fg_hwnd == root_hwnd:
        return

    fg_tid = _USER32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
    cur_tid = _KERNEL32.GetCurrentThreadId()
    attached = False
    if fg_tid and fg_tid != cur_tid:
        attached = bool(_USER32.AttachThreadInput(cur_tid, fg_tid, True))
    try:
        _USER32.AllowSetForegroundWindow(0xFFFFFFFF)
        if _USER32.IsIconic(root_hwnd):
            _USER32.ShowWindow(root_hwnd, 9)
        _USER32.SetWindowPos(root_hwnd, 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
        _USER32.BringWindowToTop(root_hwnd)
        _USER32.SetForegroundWindow(root_hwnd)
    finally:
        if attached:
            _USER32.AttachThreadInput(cur_tid, fg_tid, False)
    time.sleep(0.06)


def _send_inputs(inputs: list[_INPUT]) -> int:
    if sys.platform != "win32" or _USER32 is None or not inputs:
        return 0
    arr = (_INPUT * len(inputs))(*inputs)
    return int(_USER32.SendInput(len(inputs), arr, ctypes.sizeof(_INPUT)))


def click_screen_point(x: int, y: int) -> bool:
    """Activate target window, move cursor to (x, y), and perform a realistic left-click."""
    if sys.platform != "win32" or _USER32 is None:
        return False

    focus_window_at_point(x, y)
    _USER32.SetCursorPos(int(x), int(y))
    # Small relative move nudges Chromium hover hit-testing before click
    _send_inputs([_INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=_MOUSEINPUT(dwFlags=MOUSEEVENTF_MOVE)))])
    time.sleep(0.04)

    sent_down = _send_inputs(
        [_INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=_MOUSEINPUT(dwFlags=MOUSEEVENTF_LEFTDOWN)))]
    )
    time.sleep(0.05)
    sent_up = _send_inputs(
        [_INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=_MOUSEINPUT(dwFlags=MOUSEEVENTF_LEFTUP)))]
    )
    return sent_down > 0 and sent_up > 0


def type_unicode_text(text: str) -> bool:
    """Type Unicode text directly via KEYEVENTF_UNICODE (works even when Ctrl+V paste is blocked)."""
    if sys.platform != "win32":
        return False

    # Keep essay as single clean line so Enter never prematurely submits web forms
    normalized = " ".join((text or "").replace("\r", " ").replace("\n", " ").split())
    if not normalized:
        return False

    # Encode to UTF-16LE code units so characters outside BMP are handled cleanly too
    raw_u16 = normalized.encode("utf-16-le")
    code_units = [
        int.from_bytes(raw_u16[i : i + 2], "little")
        for i in range(0, len(raw_u16), 2)
    ]

    total_sent = 0
    chunk_size = 24
    for start in range(0, len(code_units), chunk_size):
        chunk = code_units[start : start + chunk_size]
        batch: list[_INPUT] = []
        for unit in chunk:
            batch.append(
                _INPUT(
                    type=INPUT_KEYBOARD,
                    union=_INPUT_UNION(
                        ki=_KEYBDINPUT(wVk=0, wScan=unit, dwFlags=KEYEVENTF_UNICODE)
                    ),
                )
            )
            batch.append(
                _INPUT(
                    type=INPUT_KEYBOARD,
                    union=_INPUT_UNION(
                        ki=_KEYBDINPUT(wVk=0, wScan=unit, dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)
                    ),
                )
            )
        sent = _send_inputs(batch)
        if sent == 0:
            return False
        total_sent += sent
        time.sleep(0.01)

    return total_sent > 0


def send_ctrl_v() -> bool:
    """Fallback Ctrl+V keystroke with hardware scan codes."""
    if sys.platform != "win32" or _USER32 is None:
        return False
    sc_ctrl = int(_USER32.MapVirtualKeyW(VK_CONTROL, 0))
    sc_v = int(_USER32.MapVirtualKeyW(VK_V, 0))

    sent = _send_inputs(
        [
            _INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=VK_CONTROL, wScan=sc_ctrl))),
            _INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=VK_V, wScan=sc_v))),
            _INPUT(
                type=INPUT_KEYBOARD,
                union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=VK_V, wScan=sc_v, dwFlags=KEYEVENTF_KEYUP)),
            ),
            _INPUT(
                type=INPUT_KEYBOARD,
                union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=VK_CONTROL, wScan=sc_ctrl, dwFlags=KEYEVENTF_KEYUP)),
            ),
        ]
    )
    return sent > 0


def fill_essay_answer(text: str, click_point: tuple[int, int] | None = None) -> bool:
    """Focus the essay input box (if coordinates are known) and type the answer directly."""
    clean = " ".join((text or "").split())
    if not clean:
        return False

    if click_point is not None:
        clicked = click_screen_point(click_point[0], click_point[1])
        if not clicked:
            return False
        time.sleep(0.12)

    pyperclip.copy(clean)
    if type_unicode_text(clean):
        return True
    return send_ctrl_v()
