"""A picture of a page whose browser window is minimized. Such a window is not painted, so the picture never comes: for a moment it is `park`ed, open but wholly
transparent, behind every other window and without the focus, and then minimized again (`unpark`). Works in the person's session: a server outside it asks the
desktop helper (tadamoo/desktop/helper.py)."""
from __future__ import annotations

import sys
from typing import Any, List

STATES = ("park", "unpark")


def set_state(pid: int, state: str, title: str = "") -> int:
    """Parks the minimized windows of a browser (its process number), only the one with this page title when there is one, or minimizes the parked ones again; returns
    how many. Windows only: elsewhere 0, and the browser is asked itself."""
    if state not in STATES:
        raise ValueError(f"the state is one of: {', '.join(STATES)}")
    if sys.platform != "win32":
        return 0
    import ctypes
    from ctypes import wintypes

    user = ctypes.WinDLL("user32", use_last_error=True)
    minimized, no_activate = 7, 4                                   # SW_SHOWMINNOACTIVE, SW_SHOWNOACTIVATE
    user.IsIconic.argtypes = user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user.GetWindowLongW.argtypes, user.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int], [wintypes.HWND, ctypes.c_int, wintypes.LONG]
    user.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.DWORD, wintypes.BYTE, wintypes.DWORD]
    style, layered, alpha, bottom, still = -20, 0x80000, 2, 1, 0x13          # GWL_EXSTYLE, WS_EX_LAYERED, LWA_ALPHA, HWND_BOTTOM, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
    found: List[Any] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(handle: Any, _: Any) -> bool:
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(owner))
        name, words = ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(300)
        user.GetClassNameW(wintypes.HWND(handle), name, 64)
        user.GetWindowTextW(wintypes.HWND(handle), words, 300)
        if owner.value == pid and user.IsWindowVisible(handle) and name.value == "Chrome_WidgetWin_1" and words.value:
            found.append((handle, words.value))
        return True

    user.EnumWindows(each, 0)
    if state == "park":
        named = [f for f in found if title and f[1].startswith(title[:80])]
        done = 0
        for handle, _ in named or found:
            if user.IsIconic(handle):                                # one that is on the screen is painted already
                user.SetWindowLongW(handle, style, user.GetWindowLongW(handle, style) | layered)
                user.SetLayeredWindowAttributes(handle, 0, 0, alpha)
                user.ShowWindow(handle, no_activate)
                user.SetWindowPos(handle, bottom, 0, 0, 0, 0, still)
                done += 1
        return done
    done = 0
    for handle, words in found:
        now = user.GetWindowLongW(handle, style)
        if now & layered and (not title or words.startswith(title[:80])):
            user.ShowWindow(handle, minimized)
            user.SetLayeredWindowAttributes(handle, 0, 255, alpha)
            user.SetWindowLongW(handle, style, now & ~layered)
            done += 1
    return done
