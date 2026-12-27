"""Closing a program and what it started, on Windows, without touching anybody else.

`taskkill /T` follows the parent's number alone. Windows gives the number of a program that ended to a new one, so a stranger whose parent ended long ago
can look like a child of the program being closed, and is closed with it. Here a program counts as a child only when it started after its parent."""
from __future__ import annotations

import ctypes
import os
from typing import Dict, List, Tuple

if os.name == "nt":
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _Entry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("pid", wintypes.DWORD), ("heap", ctypes.c_size_t), ("module", wintypes.DWORD),
                    ("threads", wintypes.DWORD), ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD), ("name", wintypes.WCHAR * 260)]

    _k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _k32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    _k32.Process32FirstW.argtypes = _k32.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_Entry))
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _k32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
    _k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _k32.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    _INVALID = ctypes.c_void_p(-1).value
    _QUERY, _TERMINATE = 0x1000, 0x0001


def _started(handle: int) -> int:
    t = [wintypes.FILETIME() for _ in range(4)]
    if not _k32.GetProcessTimes(handle, *(ctypes.byref(x) for x in t)):
        return 0
    return (t[0].dwHighDateTime << 32) | t[0].dwLowDateTime


def _parents() -> Dict[int, List[int]]:
    """The programs running now, by the number of the one that started them."""
    out: Dict[int, List[int]] = {}
    snap = _k32.CreateToolhelp32Snapshot(0x2, 0)
    if not snap or snap == _INVALID:
        return out
    try:
        e = _Entry()
        e.dwSize = ctypes.sizeof(_Entry)
        more = _k32.Process32FirstW(snap, ctypes.byref(e))
        while more:
            if e.pid and e.pid != e.parent:
                out.setdefault(e.parent, []).append(e.pid)
            more = _k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        _k32.CloseHandle(snap)
    return out


def kill_tree(pid: int) -> int:
    """Closes the program `pid` and what it started; how many were closed. The caller holds the program's handle (a Popen), so its number is still its own."""
    closed, seen = 0, set()
    for _ in range(3):                                         # again: something may have been started while the others were being closed
        kids = _parents()
        found: List[Tuple[int, int]] = []                      # (handle, pid), the first program first
        root = _k32.OpenProcess(_QUERY | _TERMINATE, False, pid)
        if not root:
            return closed
        found.append((root, pid))
        try:
            for handle, number in found:                       # grows while it is read
                born = _started(handle)
                for kid in kids.get(number, ()):
                    if any(kid == p for _h, p in found) or kid == os.getpid():
                        continue
                    h = _k32.OpenProcess(_QUERY | _TERMINATE, False, kid)
                    if not h:
                        continue
                    if born and _started(h) >= born:
                        found.append((h, kid))
                    else:
                        _k32.CloseHandle(h)                    # it only has the number of a parent that ended before this one began
            new = [(h, p) for h, p in found if p not in seen]
            for h, p in new:
                closed += bool(_k32.TerminateProcess(h, 1))
                seen.add(p)
            if not new:
                return closed
        finally:
            for h, _p in found:
                _k32.CloseHandle(h)
    return closed
