"""How busy the PC is, and whether a fullscreen game is in front. Shared by Silva's eyes and
the HUD so both slow down by themselves (no extra libraries)."""

from __future__ import annotations

import sys
import time


class Load:
    """Slows everything down when the PC is busy or a fullscreen game is in front."""

    def __init__(self) -> None:
        self.prev = None
        self.busy = 1.0
        self.checked = 0.0
        self.reason = ""

    def _cpu(self) -> float:
        try:
            if sys.platform == "win32":
                import ctypes

                idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
                ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
                busy, total = float(kernel.value + user.value - idle.value), float(kernel.value + user.value)
            else:
                with open("/proc/stat", encoding="ascii") as handle:
                    parts = [float(x) for x in handle.readline().split()[1:]]
                total, busy = sum(parts), sum(parts) - parts[3] - parts[4]
        except Exception:
            return 0.0
        prev, self.prev = self.prev, (busy, total)
        if prev is None or total <= prev[1]:
            return 0.0
        return 100.0 * (busy - prev[0]) / (total - prev[1])

    @staticmethod
    def _fullscreen_game() -> bool:
        if sys.platform != "win32":
            return False
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            if not hwnd or hwnd in (user32.GetDesktopWindow(), user32.GetShellWindow()):
                return False
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            monitor = user32.MonitorFromWindow(hwnd, 2)

            class MONITORINFO(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            user32.GetMonitorInfoW(monitor, ctypes.byref(info))
            m = info.rcMonitor
            if not (rect.left <= m.left and rect.top <= m.top and rect.right >= m.right and rect.bottom >= m.bottom):
                return False
            if user32.IsZoomed(hwnd) or (user32.GetWindowLongW(hwnd, -16) & 0x00C00000):
                return False  # a maximised window or one with a title bar isn't a fullscreen game
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid.value)
            name = ""
            if handle:
                buf = ctypes.create_unicode_buffer(512)
                size = wintypes.DWORD(512)
                if ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                    name = buf.value.lower()
                ctypes.windll.kernel32.CloseHandle(handle)
            return not any(part in name for part in ("python", "explorer.exe", "chrome.exe", "msedge.exe", "firefox.exe"))
        except Exception:
            return False

    def factor(self) -> float:
        now = time.monotonic()
        if now - self.checked >= 2.0:
            self.checked = now
            cpu = self._cpu()
            if self._fullscreen_game():
                self.busy, self.reason = 4.0, "game"
            elif cpu > 85:
                self.busy, self.reason = 4.0, "busy"
            elif cpu > 65:
                self.busy, self.reason = 2.0, "busy"
            else:
                self.busy, self.reason = 1.0, ""
        return self.busy
