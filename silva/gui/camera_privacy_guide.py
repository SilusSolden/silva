"""Open Windows camera privacy settings and highlight the desktop-app switch."""

from __future__ import annotations

import subprocess
import sys
import threading
from typing import NamedTuple

from silva.logger import log_error, log_info

_SETTINGS_URI = "ms-settings:privacy-webcam"
_WEBCAM_KEY = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\webcam"
_DESKTOP_KEY = _WEBCAM_KEY + r"\NonPackaged"


class CameraPrivacyState(NamedTuple):
    camera_access: str | None
    desktop_apps: str | None


def read_camera_privacy() -> CameraPrivacyState:
    """Read the Windows camera consent values. Allow means the switch is on."""
    if sys.platform != "win32":
        return CameraPrivacyState(None, None)
    return CameraPrivacyState(_consent_value(_WEBCAM_KEY), _consent_value(_DESKTOP_KEY))


def _consent_value(path: str) -> str | None:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            value, _kind = winreg.QueryValueEx(key, "Value")
    except OSError:
        return None
    text = str(value or "").strip()
    return text or None


def privacy_switch_phrase(state: CameraPrivacyState) -> str:
    desktop = (state.desktop_apps or "").lower()
    camera = (state.camera_access or "").lower()
    if desktop == "allow" and camera in {"", "allow"}:
        return "The desktop camera switch is already on."
    if desktop == "deny":
        return "Let desktop apps access your camera is turned off."
    if camera == "deny":
        return "Camera access is turned off."
    if desktop == "allow":
        return "Let desktop apps access your camera is turned on."
    return "I could not read whether that switch is on."


def camera_privacy_speech(state: CameraPrivacyState) -> str:
    return (
        "The camera still did not open. "
        "I am opening Windows camera privacy settings and highlighting "
        "Let desktop apps access your camera. "
        f"{privacy_switch_phrase(state)}"
    )


def explain_and_show_camera_privacy() -> str:
    """Open the privacy page, highlight the switch, and describe what it shows."""
    state = read_camera_privacy()
    highlighted = {"ok": False}

    def _guide() -> None:
        try:
            highlighted["ok"] = open_and_highlight_camera_privacy()
        except Exception as exc:
            log_error("Camera privacy guide failed", exc=exc)

    threading.Thread(target=_guide, name="silva-camera-privacy", daemon=True).start()
    # Speech uses the registry now. The highlight follows as soon as Settings is on screen.
    log_info(
        "Camera privacy guide: "
        f"camera={state.camera_access or 'unknown'} desktop={state.desktop_apps or 'unknown'}"
    )
    return camera_privacy_speech(state)


def open_and_highlight_camera_privacy() -> bool:
    if sys.platform != "win32":
        return False
    import os

    os.startfile(_SETTINGS_URI)  # noqa: S606 - Windows settings page for this PC
    rect = _find_desktop_camera_row()
    if rect is None:
        log_info("Camera privacy page opened, but the switch was not found to highlight.")
        return False
    _show_highlight(rect)
    log_info(f"Highlighted camera privacy switch at {rect}.")
    return True


def _find_desktop_camera_row() -> tuple[int, int, int, int] | None:
    script = r"""
Add-Type -AssemblyName UIAutomationClient
$needles = @("let desktop apps access your camera", "camera access")
$root = [System.Windows.Automation.AutomationElement]::RootElement
$deadline = (Get-Date).AddSeconds(8)
function Find-Match($el, $needle) {
  $walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
  $node = $walker.GetFirstChild($el)
  while ($null -ne $node) {
    $name = ""
    try { $name = [string]$node.Current.Name } catch {}
    if ($name -and $name.ToLower().Contains($needle)) { return $node }
    $hit = Find-Match $node $needle
    if ($null -ne $hit) { return $hit }
    $node = $walker.GetNextSibling($node)
  }
  return $null
}
$found = $null
$windowRight = 0
do {
  $windows = $root.FindAll(
    [System.Windows.Automation.TreeScope]::Children,
    [System.Windows.Automation.Condition]::TrueCondition)
  foreach ($win in $windows) {
    $title = ""
    try { $title = [string]$win.Current.Name } catch {}
    if ($title -notmatch "Settings|Camera") { continue }
    foreach ($needle in $needles) {
      $found = Find-Match $win $needle
      if ($null -ne $found) {
        $windowRight = [int]$win.Current.BoundingRectangle.Right
        break
      }
    }
    if ($null -ne $found) { break }
  }
  if ($null -ne $found) { break }
  Start-Sleep -Milliseconds 350
} while ((Get-Date) -lt $deadline)
if ($null -eq $found) { exit 2 }
$r = $found.Current.BoundingRectangle
$right = [Math]::Max([int]$r.Right, $windowRight)
Write-Output ("{0},{1},{2},{3}" -f [int]$r.X, [int]$r.Y, [int]($right - $r.X), [int]$r.Height)
"""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", script],
            capture_output=True,
            text=True,
            timeout=14,
            creationflags=flags,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        log_error("Could not locate the camera privacy switch", exc=exc)
        return None
    line = (completed.stdout or "").strip().splitlines()
    if not line:
        return None
    parts = line[-1].split(",")
    if len(parts) != 4:
        return None
    try:
        x, y, width, height = (int(float(part)) for part in parts)
    except ValueError:
        return None
    if width < 40 or height < 8:
        return None
    return x, y, min(width, 760), max(height, 28)


def _show_highlight(rect: tuple[int, int, int, int]) -> None:
    x, y, width, height = rect
    pad = 8
    box_w = width + pad * 2
    box_h = height + pad * 2 + 28
    origin_x = x - pad
    origin_y = max(0, y - pad - 28)

    def _build(parent) -> None:
        import tkinter as tk

        from silva.gui.display_manager import register, unregister, watch_shutdown

        root = tk.Toplevel(parent)
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.configure(bg="#010101")
        root.geometry(f"{box_w}x{box_h}+{origin_x}+{origin_y}")
        try:
            root.attributes("-transparentcolor", "#010101")
        except tk.TclError:
            pass
        canvas = tk.Canvas(root, width=box_w, height=box_h, bg="#010101", highlightthickness=0, bd=0)
        canvas.pack()
        canvas.create_text(12, 4, text="Check this camera switch", fill="#FFEE58", anchor="nw", font=("Segoe UI", 12, "bold"))
        canvas.create_rectangle(4, 26, box_w - 4, box_h - 4, outline="#FFEA00", width=4)
        register(root)
        root.bind("<Destroy>", lambda _event: unregister(root))
        watch_shutdown(root)
        root.after(20000, root.destroy)
        try:
            import ctypes

            root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
            style = ctypes.windll.user32.GetWindowLongW(hwnd, -20)
            ctypes.windll.user32.SetWindowLongW(hwnd, -20, style | 0x00080000 | 0x00000020 | 0x00000080)
        except Exception:
            pass

    try:
        from silva.gui.display_host import host_root

        parent = host_root()
    except Exception:
        parent = None
    if parent is None:
        return
    try:
        parent.after(0, lambda: _build(parent))
    except Exception as exc:
        log_error("Camera privacy highlight failed", exc=exc)
