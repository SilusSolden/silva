"""Let Windows drop files onto a Tk window (drag a screenshot from File Explorer onto a graph).

Tk can't receive dropped files by itself. This asks Windows to send the window its
"files were dropped" message and catches it, using only Windows' own functions (no extra
package to install). The dropped paths are handed over as a plain list; the window picks
them up on its next idle check, so nothing touches Tk from inside Windows' message handler.
Turn off with "board_file_drop": false in config.json if it ever misbehaves.
"""

from __future__ import annotations

import sys

WM_DROPFILES = 0x0233
GWLP_WNDPROC = -4


def enable(root, inbox: list) -> bool:
    """Dropped file paths are appended to inbox. True when dropping is turned on."""
    if sys.platform != "win32":
        return False
    try:
        from silva.config import load_config

        if not bool(load_config().get("board_file_drop", True)):
            return False
    except Exception:
        pass
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        shell32 = ctypes.windll.shell32
        root.update_idletasks()
        hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()

        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.CallWindowProcW.restype = LRESULT
        set_proc = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
        set_proc.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        set_proc.restype = ctypes.c_void_p
        shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, wintypes.UINT, ctypes.c_wchar_p, wintypes.UINT]
        shell32.DragQueryFileW.restype = wintypes.UINT
        shell32.DragFinish.argtypes = [ctypes.c_void_p]
        shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]

        previous: list = [None]

        def handler(h, msg, wparam, lparam):
            if msg == WM_DROPFILES:
                try:
                    count = shell32.DragQueryFileW(wparam, 0xFFFFFFFF, None, 0)
                    for index in range(count):
                        size = shell32.DragQueryFileW(wparam, index, None, 0) + 1
                        buffer = ctypes.create_unicode_buffer(size)
                        shell32.DragQueryFileW(wparam, index, buffer, size)
                        inbox.append(buffer.value)
                finally:
                    shell32.DragFinish(wparam)
                return 0
            return user32.CallWindowProcW(previous[0], h, msg, wparam, lparam)

        callback = WNDPROC(handler)
        previous[0] = set_proc(hwnd, GWLP_WNDPROC, ctypes.cast(callback, ctypes.c_void_p))
        shell32.DragAcceptFiles(hwnd, True)
        root._silva_drop_keep = (callback, previous)  # keep alive as long as the window
        return True
    except Exception:
        return False
