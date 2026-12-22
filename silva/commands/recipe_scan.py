"""One-time screen and photo reading for the recipe organizer.

This does not watch the monitor. It looks once, when asked or when a picture is dropped.
"""

from __future__ import annotations

import re
import subprocess
import tempfile
import uuid
from pathlib import Path

_SKIP_NAME_RE = re.compile(
    r"\b(?:nutrition facts|calories|serving size|amount per serving|daily value|"
    r"total fat|saturated fat|trans fat|cholesterol|sodium|total carbohydrate|"
    r"dietary fiber|total sugars|includes|protein|ingredients|vitamin|calcium|iron|"
    r"potassium|percent|% )\b",
    re.I,
)

_HEALTH_RES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("serving", re.compile(r"serving size\s*[:\-]?\s*([A-Za-z0-9()./\- ]{1,40}?)(?=\s+calories|\s+total|\s+amount|$)", re.I)),
    ("calories", re.compile(r"\bcalories\s*[:\-]?\s*(\d{1,4})\b", re.I)),
    ("fat", re.compile(r"\btotal fat\s*[:\-]?\s*(\d+(?:\.\d+)?\s*g)\b", re.I)),
    ("saturated_fat", re.compile(r"\bsaturated fat\s*[:\-]?\s*(\d+(?:\.\d+)?\s*g)\b", re.I)),
    ("sodium", re.compile(r"\bsodium\s*[:\-]?\s*(\d+(?:\.\d+)?\s*mg)\b", re.I)),
    ("carbs", re.compile(r"\btotal carbohydrate\s*[:\-]?\s*(\d+(?:\.\d+)?\s*g)\b", re.I)),
    ("fiber", re.compile(r"\b(?:dietary fiber|fiber)\s*[:\-]?\s*(\d+(?:\.\d+)?\s*g)\b", re.I)),
    ("sugar", re.compile(r"\b(?:total sugars|sugars)\s*[:\-]?\s*(\d+(?:\.\d+)?\s*g)\b", re.I)),
    ("protein", re.compile(r"\bprotein\s*[:\-]?\s*(\d+(?:\.\d+)?\s*g)\b", re.I)),
)

_OCR_PS = r"""
param([string]$Path)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Media.Ocr, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult, Windows.Media.Ocr, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1)
function Await($op, $type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
    $task.Wait(-1) | Out-Null
    $task.Result
}
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($Path)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) { return }
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$result.Text
"""


def capture_view_image() -> str:
    """Grab the monitor under the mouse once and return the saved picture path."""
    from silva.media.screenshot import capture_cursor_screen

    _frame, path = capture_cursor_screen(save=True)
    if path is None:
        return ""
    return str(path)


def copy_picture_files(paths: list[str]) -> list[str]:
    """Copy dropped pictures immediately. The source file can vanish when the drop ends."""
    folder = Path(tempfile.gettempdir()) / "silva-recipe-drops"
    folder.mkdir(parents=True, exist_ok=True)
    kept: list[str] = []
    for source in paths:
        src = Path(str(source))
        if not src.is_file():
            continue
        ext = src.suffix.lower() if src.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"} else ".png"
        dest = folder / f"{uuid.uuid4().hex}{ext}"
        try:
            dest.write_bytes(src.read_bytes())
        except OSError:
            continue
        kept.append(str(dest))
    return kept


def save_picture_file(image) -> str:
    """Save a copied picture so it can be read after the clipboard changes."""
    folder = Path(tempfile.gettempdir()) / "silva-recipe-drops"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"{uuid.uuid4().hex}.jpg"
    image.convert("RGB").save(dest, "JPEG", quality=90)
    return str(dest) if dest.is_file() else ""


def save_clipboard_picture() -> str:
    """Read a picture the user copied. Empty when the clipboard has no picture."""
    try:
        from PIL import ImageGrab
    except Exception:
        return ""
    try:
        data = ImageGrab.grabclipboard()
    except Exception:
        return ""
    if isinstance(data, list):
        files = copy_picture_files([item for item in data if isinstance(item, str)])
        return files[0] if files else ""
    if data is not None and hasattr(data, "save"):
        try:
            return save_picture_file(data)
        except Exception:
            return ""
    return ""


def zoom_text(image_path: str) -> str:
    """Read a picture. When it is too small, zoom in on pieces of it and read those."""
    path = Path(image_path)
    if not path.is_file():
        return ""
    whole = read_image_text(str(path), name_band=True)
    if not _needs_zoom(path, whole):
        return whole
    parts = [whole]
    for crop in _zoom_crops(path):
        try:
            parts.append(_ocr_file(crop))
        except Exception:
            parts.append("")
        finally:
            if crop != path:
                crop.unlink(missing_ok=True)
    kept = [part for part in parts if part and not _junk_text(part)]
    return "\n".join(kept)


def _needs_zoom(path: Path, text: str) -> bool:
    letters = len(re.findall(r"[A-Za-z]", text or ""))
    if letters < 12:
        return True
    try:
        from PIL import Image

        with Image.open(path) as image:
            return max(image.size) < 700
    except Exception:
        return True


def _zoom_crops(path: Path) -> list[Path]:
    """Overlapping close-ups. The label reader sees words that were too small before."""
    try:
        from PIL import Image
    except Exception:
        return []
    crops: list[Path] = []
    try:
        with Image.open(path) as image:
            width, height = image.size
            if width < 20 or height < 20:
                return []
            boxes = (
                (0, 0, width, max(1, int(height * 0.55))),
                (0, int(height * 0.45), width, height),
                (0, int(height * 0.52), width, int(height * 0.86)),
                (0, 0, max(1, int(width * 0.6)), height),
                (int(width * 0.4), 0, width, height),
            )
            image = image.convert("RGB")
            for left, top, right, bottom in boxes:
                if right - left < 12 or bottom - top < 12:
                    continue
                dest = Path(tempfile.gettempdir()) / f"silva-zoom-{uuid.uuid4().hex}.jpg"
                image.crop((left, top, right, bottom)).save(dest, "JPEG", quality=90)
                crops.append(dest)
    except Exception:
        for crop in crops:
            crop.unlink(missing_ok=True)
        return []
    return crops


def read_image_text(image_path: str, *, name_band: bool = False) -> str:
    """Read words on a picture with the Windows label reader. Empty when it cannot."""
    path = Path(image_path)
    if not path.is_file():
        return ""
    parts = [_ocr_file(path)]
    if name_band:
        band = _name_band(path)
        if band is not None:
            parts.append(_ocr_file(band))
            if band != path:
                band.unlink(missing_ok=True)
    kept = [part for part in parts if part and not _junk_text(part)]
    return "\n".join(kept)


def _ocr_file(path: Path) -> str:
    reading = _reading_copy(path)
    script = Path(tempfile.gettempdir()) / f"silva_recipe_ocr_{uuid.uuid4().hex}.ps1"
    completed = None
    try:
        script.write_text(_OCR_PS, encoding="utf-8")
        completed = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
                "-Path",
                str(reading),
            ],
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    finally:
        script.unlink(missing_ok=True)
        if reading != path:
            reading.unlink(missing_ok=True)
    if completed is None:
        return ""
    text = (completed.stdout or "").strip()
    if completed.returncode != 0 and not text:
        return ""
    return text


def _reading_copy(path: Path) -> Path:
    """Enlarge a small package photo and sharpen it so the label reader can see the words."""
    try:
        from PIL import Image, ImageEnhance, ImageFilter, ImageOps
    except Exception:
        return path
    dest = Path(tempfile.gettempdir()) / f"silva-label-{uuid.uuid4().hex}.jpg"
    try:
        with Image.open(path) as image:
            image = ImageOps.autocontrast(image.convert("RGB"))
            long_side = max(image.size)
            if long_side < 900:
                scale = min(6, max(2, int(900 / max(1, long_side))))
                image = image.resize((image.width * scale, image.height * scale), Image.Resampling.LANCZOS)
            image.thumbnail((1600, 1600))
            image = ImageEnhance.Contrast(image).enhance(1.7)
            image = image.filter(ImageFilter.SHARPEN)
            image.save(dest, "JPEG", quality=90)
    except Exception:
        dest.unlink(missing_ok=True)
        return path
    return dest if dest.is_file() else path


def _name_band(path: Path) -> Path | None:
    """The printed product name usually sits on the lower half of the package front."""
    try:
        from PIL import Image
    except Exception:
        return None
    dest = Path(tempfile.gettempdir()) / f"silva-name-{uuid.uuid4().hex}.jpg"
    try:
        with Image.open(path) as image:
            width, height = image.size
            if height < 40:
                return None
            band = image.convert("RGB").crop((0, int(height * 0.52), width, int(height * 0.86)))
            band.save(dest, "JPEG", quality=90)
    except Exception:
        dest.unlink(missing_ok=True)
        return None
    return dest if dest.is_file() else None


def _junk_text(text: str) -> bool:
    letters = re.findall(r"[A-Za-z]", text or "")
    return len(letters) < 3


_SLOGAN_RE = re.compile(
    r"\b(?:fully cooked|ready to heat|no added|all natural|glazed|nutrition|artificial|"
    r"preservative|hormone|steroid|white meat|per serving|calories|flavors|colors)\b",
    re.I,
)
_FOOD_RE = re.compile(
    r"\b(?:chicken strips|chicken nuggets|chicken tenders|chicken bites|chicken patties)\b",
    re.I,
)
_HEADING_WORDS = frozenset(
    {
        "preparation",
        "ingredients",
        "ingredient",
        "contains",
        "directions",
        "cooking",
        "instructions",
        "nutrition",
        "serving",
        "servings",
        "heating",
        "contents",
    }
)


def parse_food_label(text: str) -> dict:
    """Pull the item name and the health numbers off label text."""
    raw = str(text or "").strip()
    lines = [_clean_line(line) for line in re.split(r"[\r\n]+", raw)]
    lines = [line for line in lines if line and not _junk_line(line)]
    kept = "\n".join(lines)
    name = _product_name(lines, _normalize_food_words(kept))
    health: dict[str, str] = {}
    flat = re.sub(r"\s+", " ", kept)
    flat = flat.replace("bbo", "bbq").replace("BBO", "BBQ")
    for key, pattern in _HEALTH_RES:
        match = pattern.search(flat)
        if match:
            health[key] = re.sub(r"\s+", " ", match.group(1)).strip()
    if "calories" not in health:
        calories = re.search(r"nutri\w*(?:\s+\w+){0,2}\s+facts?\D{0,12}(\d{2,4})\b", flat, re.I)
        if calories:
            health["calories"] = calories.group(1)
    protein = re.search(r"\b(\d{1,3})\s*g?\s*protein\b", flat, re.I)
    if protein:
        number = protein.group(1)
        if len(number) == 3 and number.endswith("9"):
            number = number[:-1]
        health["protein"] = f"{number}g"
    ingredients = ""
    ing = re.search(r"\bingredients?\s*[:\-]\s*(.+)", flat, re.I)
    if ing:
        ingredients = ing.group(1).strip()[:400]
        health["ingredients"] = ingredients
    return {"name": name, "label_health": health, "label_text": kept}


def _normalize_food_words(text: str) -> str:
    return re.sub(r"ch[1l]cken", "chicken", text or "", flags=re.I)


def _is_heading(line: str) -> bool:
    words = re.findall(r"[a-z]+", (line or "").lower())
    return bool(words) and len(words) <= 2 and words[0] in _HEADING_WORDS


def _product_name(lines: list[str], kept: str) -> str:
    lines = [_normalize_food_words(line) for line in lines]
    kept = _normalize_food_words(kept)
    for line in lines:
        if _FOOD_RE.search(line) and _SLOGAN_RE.search(line) is None:
            return _title_name(_FOOD_RE.search(line).group(0))
    for line in lines:
        fuzzy = _fuzzy_food(line)
        if fuzzy and _SLOGAN_RE.search(line) is None:
            return fuzzy
    parts = re.split(r"nutrition facts", kept, maxsplit=1, flags=re.I)
    if len(parts) == 2:
        before = [_clean_line(line) for line in re.split(r"[\r\n]+", parts[0])]
        before = [line for line in before if line and not _junk_line(line) and _SLOGAN_RE.search(line) is None]
        if before and re.search(r"[A-Za-z]", before[-1]) and not _is_heading(before[-1]):
            return before[-1][:80]
    for line in lines:
        if _name_line(line) and _SLOGAN_RE.search(line) is None and _readable_title(line) and not _is_heading(line):
            return line[:80]
    return ""


def _readable_title(line: str) -> bool:
    chars = re.sub(r"\s+", "", line or "")
    if len(chars) < 4 or len(re.findall(r"[^A-Za-z0-9\s']", line or "")) > 1:
        return False
    letters = len(re.findall(r"[A-Za-z]", chars))
    return letters / max(1, len(chars)) >= 0.8 and re.search(r"[AEIOUaeiou]", line or "") is not None


def _fuzzy_food(line: str) -> str:
    from difflib import SequenceMatcher

    letters = re.sub(r"[^a-z]", "", line.lower())
    if not 6 <= len(letters) <= 22:
        return ""
    foods = ("chicken strips", "chicken nuggets", "chicken tenders", "chicken bites", "chicken patties")
    best = ""
    score = 0.0
    for food in foods:
        ratio = SequenceMatcher(None, letters, food.replace(" ", "")).ratio()
        if ratio > score:
            score = ratio
            best = food
    if score < 0.62:
        return ""
    return _title_name(best)


def _title_name(text: str) -> str:
    return " ".join(part.capitalize() for part in text.split())


def _junk_line(line: str) -> bool:
    if re.fullmatch(r"[-–]?\s*\d+\s*%?", line or ""):
        return True
    return len(re.findall(r"[A-Za-z]", line or "")) < 3


def _name_line(line: str) -> bool:
    if len(line) < 3 or len(line) > 80:
        return False
    if not re.search(r"[A-Za-z]", line):
        return False
    return _SKIP_NAME_RE.search(line) is None


def _clean_line(line: str) -> str:
    return re.sub(r"\s+", " ", str(line or "")).strip(" -|")
