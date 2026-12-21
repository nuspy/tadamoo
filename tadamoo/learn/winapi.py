"""The Windows calls the recorder needs, by ctypes: the low-level hooks of mouse and keyboard, the event of a new foreground window, hot keys, the facts of a window and of its
process (program, whether it runs as administrator), and the character a key makes in the keyboard layout of the window that has the focus. Windows only."""
from __future__ import annotations

import ctypes
from ctypes import wintypes as w
from typing import Optional, Tuple

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, w.WPARAM, w.LPARAM)
WINEVENTPROC = ctypes.WINFUNCTYPE(None, w.HANDLE, w.DWORD, w.HWND, w.LONG, w.LONG, w.DWORD, w.DWORD)

WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
WM_KEYDOWN, WM_SYSKEYDOWN = 0x0100, 0x0104
WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN = 0x0201, 0x0204, 0x0207
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012
EVENT_SYSTEM_FOREGROUND, WINEVENT_OUTOFCONTEXT = 0x0003, 0x0000
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x1, 0x2, 0x4000
LLKHF_INJECTED = 0x10
GA_ROOT = 2
GWL_EXSTYLE, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST = -20, 0x08000000, 0x00000080, 0x00000008
PROCESS_QUERY_LIMITED_INFORMATION, TOKEN_QUERY, TOKEN_ELEVATION = 0x1000, 0x0008, 20


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", w.DWORD), ("scanCode", w.DWORD), ("flags", w.DWORD), ("time", w.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", w.POINT), ("mouseData", w.DWORD), ("flags", w.DWORD), ("time", w.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


def _sig(fn, restype, *argtypes):
    fn.restype, fn.argtypes = restype, list(argtypes)


_sig(user32.SetWindowsHookExW, w.HHOOK, ctypes.c_int, HOOKPROC, w.HINSTANCE, w.DWORD)
_sig(user32.CallNextHookEx, LRESULT, w.HHOOK, ctypes.c_int, w.WPARAM, w.LPARAM)
_sig(user32.UnhookWindowsHookEx, w.BOOL, w.HHOOK)
_sig(user32.GetMessageW, w.BOOL, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT)
_sig(user32.PostThreadMessageW, w.BOOL, w.DWORD, w.UINT, w.WPARAM, w.LPARAM)
_sig(user32.SetWinEventHook, w.HANDLE, w.DWORD, w.DWORD, w.HMODULE, WINEVENTPROC, w.DWORD, w.DWORD, w.DWORD)
_sig(user32.UnhookWinEvent, w.BOOL, w.HANDLE)
_sig(user32.RegisterHotKey, w.BOOL, w.HWND, ctypes.c_int, w.UINT, w.UINT)
_sig(user32.UnregisterHotKey, w.BOOL, w.HWND, ctypes.c_int)
_sig(user32.GetForegroundWindow, w.HWND)
_sig(user32.GetWindowThreadProcessId, w.DWORD, w.HWND, ctypes.POINTER(w.DWORD))
_sig(user32.GetWindowTextW, ctypes.c_int, w.HWND, w.LPWSTR, ctypes.c_int)
_sig(user32.GetClassNameW, ctypes.c_int, w.HWND, w.LPWSTR, ctypes.c_int)
_sig(user32.WindowFromPoint, w.HWND, w.POINT)
_sig(user32.GetAncestor, w.HWND, w.HWND, w.UINT)
_sig(user32.GetKeyboardLayout, w.HKL, w.DWORD)
_sig(user32.ToUnicodeEx, ctypes.c_int, w.UINT, w.UINT, ctypes.POINTER(ctypes.c_ubyte), w.LPWSTR, ctypes.c_int, w.UINT, w.HKL)
_sig(user32.GetAsyncKeyState, ctypes.c_short, ctypes.c_int)
_sig(user32.GetKeyState, ctypes.c_short, ctypes.c_int)
_sig(user32.GetWindowLongW, ctypes.c_long, w.HWND, ctypes.c_int)
_sig(user32.GetWindowLongPtrW, ctypes.c_ssize_t, w.HWND, ctypes.c_int)
_sig(user32.SetWindowLongPtrW, ctypes.c_ssize_t, w.HWND, ctypes.c_int, ctypes.c_ssize_t)
_sig(kernel32.GetCurrentThreadId, w.DWORD)
_sig(kernel32.OpenProcess, w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
_sig(kernel32.CloseHandle, w.BOOL, w.HANDLE)
_sig(kernel32.QueryFullProcessImageNameW, w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD))
_sig(kernel32.GetCurrentProcess, w.HANDLE)
_sig(advapi32.OpenProcessToken, w.BOOL, w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE))
_sig(advapi32.GetTokenInformation, w.BOOL, w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD))


def dpi_aware() -> int:
    """The process sees the screen in real pixels, as UI Automation does (without this the mouse hook gives coordinates scaled down on a screen with 150% text size and the element
    under the mouse is the wrong one). Must be called before any window is made. Returns the dots per inch of the screen."""
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))          # per-monitor aware, version 2
    except (AttributeError, OSError):
        user32.SetProcessDPIAware()
    try:
        return int(user32.GetDpiForSystem())
    except (AttributeError, OSError):
        return 96


def run_elevated(program: str, arguments: str, folder: str) -> bool:
    """Starts a program as administrator: Windows asks the person to allow it. False when they say no (or it cannot be asked)."""
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.ShellExecuteW.restype = ctypes.c_void_p
    shell32.ShellExecuteW.argtypes = [w.HWND, w.LPCWSTR, w.LPCWSTR, w.LPCWSTR, w.LPCWSTR, ctypes.c_int]
    return (shell32.ShellExecuteW(None, "runas", program, arguments, folder, 0) or 0) > 32


def current_thread() -> int:
    return kernel32.GetCurrentThreadId()


def pid_of(hwnd: int) -> int:
    pid = w.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def window_text(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def window_class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def foreground() -> int:
    return user32.GetForegroundWindow() or 0


def root_window_at(x: int, y: int) -> int:
    hwnd = user32.WindowFromPoint(w.POINT(x, y))
    return (user32.GetAncestor(hwnd, GA_ROOT) or hwnd or 0) if hwnd else 0


def process_exe(pid: int) -> str:
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf, size = ctypes.create_unicode_buffer(1024), w.DWORD(1024)
        return buf.value if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)) else ""
    finally:
        kernel32.CloseHandle(handle)


def is_elevated(pid: Optional[int] = None) -> Optional[bool]:
    """Whether the process runs as administrator; None when that cannot be told (the process of another user, or one that guards itself)."""
    handle = kernel32.GetCurrentProcess() if pid is None else kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    token = w.HANDLE()
    try:
        if not advapi32.OpenProcessToken(handle, TOKEN_QUERY, ctypes.byref(token)):
            return None
        elevation, size = w.DWORD(0), w.DWORD(0)
        ok = advapi32.GetTokenInformation(token, TOKEN_ELEVATION, ctypes.byref(elevation), ctypes.sizeof(elevation), ctypes.byref(size))
        return bool(elevation.value) if ok else None
    finally:
        if token:
            kernel32.CloseHandle(token)
        if pid is not None:
            kernel32.CloseHandle(handle)


def modifiers() -> Tuple[bool, bool, bool, bool, bool]:
    """(shift, ctrl, alt, win, caps lock on), now."""
    down = lambda vk: bool(user32.GetAsyncKeyState(vk) & 0x8000)
    return down(0x10), down(0x11), down(0x12), down(0x5B) or down(0x5C), bool(user32.GetKeyState(0x14) & 1)


def char_for(vk: int, scan: int, shift: bool, ctrl: bool, alt: bool, caps: bool) -> str:
    """The character the key makes in the layout of the window that has the focus, with the modifiers given; '' for a key that makes none or a dead key."""
    state = (ctypes.c_ubyte * 256)()
    if shift:
        state[0x10] = 0x80
    if ctrl:
        state[0x11] = 0x80
    if alt:
        state[0x12] = 0x80
    if caps:
        state[0x14] = 0x01
    hwnd = foreground()
    layout = user32.GetKeyboardLayout(user32.GetWindowThreadProcessId(hwnd, None) if hwnd else 0)
    buf = ctypes.create_unicode_buffer(8)
    n = user32.ToUnicodeEx(vk, scan, state, buf, 8, 0x4, layout)      # 4: leave the keyboard's dead-key state as it is
    return buf.value[:n] if n > 0 else ""


def is_password_edit(hwnd: int) -> bool:
    """A classic edit control made to hide what is typed (the style ES_PASSWORD): some of them do not say so through UI Automation."""
    if not hwnd:
        return False
    return "edit" in window_class(hwnd).lower() and bool(user32.GetWindowLongW(hwnd, -16) & 0x20)         # -16: the style; 0x20: ES_PASSWORD


def no_activate(hwnd: int) -> None:
    """A window that is shown above the others and takes no focus when clicked (the red indicator)."""
    style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST)
