"""Make the desktop "Silva" shortcut start Silva with only her screen (no black console flash).

Runs once (in the background, a second or two) when Silva starts with her screen on, on Windows:
  - Desktop shortcuts that start Silva through a .bat file, cmd or python.exe are pointed at
    Silva.pyw instead (it runs with pythonw, which has no window). Their name and place stay the same.
  - If there's no Silva shortcut at all, one called "Silva" is made.
  - Each shortcut's old target is saved in ~/.silva/shortcut_backup.json first.
  - The shortcut gets Silva's own icon (the glowing core), made into ~/.silva/silva.ico.
Turn it off with the setting "fix_desktop_shortcut": false.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from pathlib import Path

from silva.config import CONFIG_DIR, load_config
from silva.logger import log_info

ROOT = Path(__file__).resolve().parents[1]
MARKER = CONFIG_DIR / "shortcut_fixed_v1"
BACKUP = CONFIG_DIR / "shortcut_backup.json"
ICON = CONFIG_DIR / "silva.ico"


def make_icon() -> Path | None:
    if ICON.is_file():
        return ICON
    try:
        from PIL import Image

        from silva.gui import screen_sphere

        paths = screen_sphere.build(120)
        core = Image.open(paths["core"][2]).convert("RGBA")
        frame = Image.open(paths["frames"][0]).convert("RGBA")
        size = frame.size[0]
        icon = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        icon.alpha_composite(frame)
        icon.alpha_composite(core, ((size - core.size[0]) // 2, (size - core.size[1]) // 2))
        ICON.parent.mkdir(parents=True, exist_ok=True)
        icon.save(ICON, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
        return ICON
    except Exception as exc:
        log_info(f"Silva icon not made: {exc}")
        return None


def _ps(text: str) -> str:
    return text.replace("'", "''")


def fix_now() -> str:
    if sys.platform != "win32":
        return ""
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.is_file():
        return "pythonw.exe not found"
    starter = ROOT / "Silva.pyw"
    if not starter.is_file():
        return "Silva.pyw not found"
    icon = make_icon()
    script = f"""
$ws = New-Object -ComObject WScript.Shell
$desk = [Environment]::GetFolderPath('Desktop')
$root = '{_ps(str(ROOT))}'
$rows = @()
foreach ($f in Get-ChildItem -LiteralPath $desk -Filter *.lnk) {{
  $s = $ws.CreateShortcut($f.FullName)
  $all = "$($s.TargetPath) $($s.Arguments) $($s.WorkingDirectory)"
  if ($all -notlike "*$root*") {{ continue }}
  $t = $s.TargetPath.ToLower()
  $starts = $t.EndsWith('.bat') -or $t.EndsWith('.cmd') -or $t.EndsWith('cmd.exe') -or $t.EndsWith('python.exe') -or $t.EndsWith('py.exe')
  if (-not $starts) {{ continue }}
  $rows += @{{file=$f.FullName; target=$s.TargetPath; args=$s.Arguments; dir=$s.WorkingDirectory; icon=$s.IconLocation}}
  $s.TargetPath = '{_ps(str(pythonw))}'
  $s.Arguments = '"{_ps(str(starter))}"'
  $s.WorkingDirectory = $root
  $s.WindowStyle = 1
  {"$s.IconLocation = '" + _ps(str(icon)) + ",0'" if icon else ""}
  $s.Save()
}}
if ($rows.Count -eq 0) {{
  $p = Join-Path $desk 'Silva.lnk'
  if (-not (Test-Path -LiteralPath $p)) {{
    $s = $ws.CreateShortcut($p)
    $s.TargetPath = '{_ps(str(pythonw))}'
    $s.Arguments = '"{_ps(str(starter))}"'
    $s.WorkingDirectory = $root
    {"$s.IconLocation = '" + _ps(str(icon)) + ",0'" if icon else ""}
    $s.Save()
    $rows += @{{file=$p; target='(new)'}}
  }}
}}
$rows | ConvertTo-Json -Compress
"""
    try:
        done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                              capture_output=True, text=True, timeout=60, creationflags=0x08000000)
    except Exception as exc:
        return f"couldn't run PowerShell: {exc}"
    out = (done.stdout or "").strip()
    if done.returncode != 0:
        return (done.stderr or "failed").strip()[:200]
    try:
        rows = json.loads(out) if out else []
        rows = rows if isinstance(rows, list) else [rows]
    except ValueError:
        rows = []
    if rows:
        old = []
        try:
            old = json.loads(BACKUP.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        BACKUP.write_text(json.dumps(old + rows, indent=1), encoding="utf-8")
    return "changed: " + ", ".join(Path(r.get("file", "")).name for r in rows) if rows else "nothing to change"


def fix_in_background() -> None:
    if sys.platform != "win32" or MARKER.exists() or not bool(load_config().get("fix_desktop_shortcut", True)):
        return

    def run():
        result = fix_now()
        log_info(f"Desktop shortcut check: {result}")
        if result and not result.startswith(("couldn't", "pythonw", "Silva.pyw")):
            try:
                MARKER.write_text(result, encoding="utf-8")
            except OSError:
                pass

    threading.Thread(target=run, name="silva-shortcut", daemon=True).start()
