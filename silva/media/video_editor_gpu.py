"""Probe media, build a filmstrip, and render through a GPU encoder when one exists."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from silva.config import CONFIG_DIR
from silva.logger import log_error
from silva.media.video_editor_model import ExportPlan, Project, build_export

CREATE_NO_WINDOW = 0x08000000
_TIME_RE = re.compile(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)")
_ENCODER_CACHE: dict | None = None

CPU_ENCODER = {
    "codec": "libx264",
    "label": "CPU x264",
    "args": ["-preset", "veryfast", "-crf", "20"],
    "gpu": False,
}
_PREFERRED = (
    ("h264_nvenc", "NVIDIA NVENC", ["-preset", "p4", "-rc", "vbr", "-cq", "20", "-b:v", "0"], True),
    ("hevc_nvenc", "NVIDIA HEVC", ["-preset", "p4", "-rc", "vbr", "-cq", "22", "-b:v", "0"], True),
    ("h264_amf", "AMD AMF", ["-quality", "balanced", "-rc", "cqp", "-qp_i", "20", "-qp_p", "22"], True),
    ("h264_qsv", "Intel Quick Sync", ["-global_quality", "20"], True),
    ("h264_mf", "Windows Media Foundation", ["-rate_control", "quality", "-quality", "70"], True),
)


def _subprocess_kwargs() -> dict:
    if sys.platform == "win32":
        return {"creationflags": CREATE_NO_WINDOW}
    return {}


def _ffmpeg_candidates() -> list[Path]:
    local = os.environ.get("LOCALAPPDATA", "")
    program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
    candidates = [
        Path(local) / "Microsoft" / "WinGet" / "Links" / "ffmpeg.exe",
        Path(r"C:\ffmpeg\bin\ffmpeg.exe"),
        Path(program_files) / "ffmpeg" / "bin" / "ffmpeg.exe",
    ]
    packages = Path(local) / "Microsoft" / "WinGet" / "Packages"
    if packages.exists():
        candidates.extend(packages.glob("Gyan.FFmpeg*/**/bin/ffmpeg.exe"))
    return candidates


def find_ffmpeg() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    for candidate in _ffmpeg_candidates():
        if candidate.is_file():
            return str(candidate)
    try:
        import imageio_ffmpeg
    except Exception:
        return None
    try:
        return str(imageio_ffmpeg.get_ffmpeg_exe())
    except Exception:
        return None


def find_ffprobe(ffmpeg: str | None = None) -> str | None:
    program = ffmpeg if ffmpeg is not None else find_ffmpeg()
    if program:
        name = "ffprobe.exe" if Path(program).suffix.lower() == ".exe" else "ffprobe"
        sibling = Path(program).with_name(name)
        if sibling.exists():
            return str(sibling)
    return shutil.which("ffprobe")


def find_ffplay(ffmpeg: str | None = None) -> str | None:
    """Separate player so video sound cannot take down Silva's own audio."""
    program = ffmpeg if ffmpeg is not None else find_ffmpeg()
    if program:
        name = "ffplay.exe" if Path(program).suffix.lower() == ".exe" else "ffplay"
        sibling = Path(program).with_name(name)
        if sibling.exists():
            return str(sibling)
    return shutil.which("ffplay")


def _even(value: int) -> int:
    number = max(2, int(value or 0))
    return number if number % 2 == 0 else number - 1


def choose_encoder_from_listing(listing: str) -> dict:
    text = listing or ""
    for codec, label, args, gpu in _PREFERRED:
        if re.search(rf"\b{re.escape(codec)}\b", text):
            return {"codec": codec, "label": label, "args": list(args), "gpu": gpu}
    return dict(CPU_ENCODER)


def pick_encoder(ffmpeg: str | None = None) -> dict:
    global _ENCODER_CACHE
    program = ffmpeg or find_ffmpeg()
    if not program:
        return dict(CPU_ENCODER)
    if _ENCODER_CACHE and _ENCODER_CACHE.get("ffmpeg") == program:
        return {key: value for key, value in _ENCODER_CACHE.items() if key != "ffmpeg"}
    try:
        proc = subprocess.run(
            [program, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=15,
            **_subprocess_kwargs(),
        )
        listing = f"{proc.stdout}\n{proc.stderr}"
    except (OSError, subprocess.TimeoutExpired):
        listing = ""
    chosen = choose_encoder_from_listing(listing)
    _ENCODER_CACHE = {**chosen, "ffmpeg": program}
    return chosen


def gpu_device_name() -> str:
    nvidia = shutil.which("nvidia-smi")
    if not nvidia:
        return ""
    try:
        proc = subprocess.run(
            [nvidia, "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=8,
            **_subprocess_kwargs(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    line = (proc.stdout or "").strip().splitlines()
    return line[0].strip() if line else ""


def gpu_summary() -> str:
    program = find_ffmpeg()
    if not program:
        return "FFmpeg is not installed. You can still preview. Render needs FFmpeg."
    encoder = pick_encoder(program)
    device = gpu_device_name()
    if encoder.get("gpu"):
        suffix = f" on {device}" if device else ""
        return f"GPU render: {encoder['label']}{suffix}"
    if device:
        return f"Render: {encoder['label']}. {device} is present, but FFmpeg has no hardware encoder for it."
    return f"Render: {encoder['label']}"


def _as_seconds(value) -> float:
    if isinstance(value, (int, float)):
        number = float(value)
        if number > 0 and number == number and number < 86400 * 48:
            return number
        return 0.0
    text = str(value or "").strip()
    if not text or text.upper() == "N/A":
        return 0.0
    try:
        number = float(text)
    except ValueError:
        number = 0.0
    if number > 0:
        return number
    match = re.match(r"(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)", text)
    if match is None:
        return 0.0
    hours = int(match.group(1) or 0)
    return hours * 3600 + int(match.group(2)) * 60 + float(match.group(3))


def _fps_from_rate(rate: str) -> float:
    text = str(rate or "")
    if "/" in text:
        num, den = text.split("/", 1)
        try:
            fps = float(num) / float(den)
        except (TypeError, ValueError, ZeroDivisionError):
            return 0.0
    else:
        try:
            fps = float(text)
        except (TypeError, ValueError):
            return 0.0
    if 1 <= fps <= 120:
        return fps
    return 0.0


def _stream_seconds(stream: dict) -> float:
    found = _as_seconds(stream.get("duration"))
    if found:
        return found
    tags = stream.get("tags") or {}
    if isinstance(tags, dict):
        for key, raw in tags.items():
            if "duration" in str(key).lower():
                found = _as_seconds(raw)
                if found:
                    return found
    fps = _fps_from_rate(str(stream.get("avg_frame_rate") or "")) or _fps_from_rate(str(stream.get("r_frame_rate") or ""))
    try:
        frames = float(stream.get("nb_frames") or 0)
    except (TypeError, ValueError):
        frames = 0.0
    if frames > 1 and fps:
        return frames / fps
    return 0.0


def _fill_from_ffprobe_json(info: dict, data: dict) -> bool:
    if not isinstance(data, dict):
        return False
    fmt = data.get("format") or {}
    info["duration"] = _as_seconds(fmt.get("duration"))
    tags = fmt.get("tags") or {}
    if isinstance(tags, dict):
        for key, raw in tags.items():
            if "duration" not in str(key).lower():
                continue
            found = _as_seconds(raw)
            if found > info["duration"]:
                info["duration"] = found
    saw_media = False
    for stream in data.get("streams") or []:
        if not isinstance(stream, dict):
            continue
        kind = stream.get("codec_type")
        if kind == "audio":
            info["has_audio"] = True
            saw_media = True
            if info["duration"] <= 0:
                info["duration"] = _stream_seconds(stream)
            continue
        if kind != "video" or info.get("_video"):
            continue
        codec = str(stream.get("codec_name") or "")
        try:
            frames = int(float(stream.get("nb_frames") or 0))
        except (TypeError, ValueError):
            frames = 0
        if codec in {"mjpeg", "png", "bmp", "jpg", "jpeg", "gif"} and frames in {0, 1}:
            continue
        info["_video"] = True
        saw_media = True
        width = int(stream.get("width") or 0)
        height = int(stream.get("height") or 0)
        if width > 0 and height > 0:
            info["width"] = width
            info["height"] = height
        fps = _fps_from_rate(str(stream.get("avg_frame_rate") or "")) or _fps_from_rate(str(stream.get("r_frame_rate") or ""))
        if fps:
            info["fps"] = fps
        if info["duration"] <= 0:
            info["duration"] = _stream_seconds(stream)
    return saw_media or info["duration"] > 0


def _apply_ffprobe(path: str, info: dict) -> bool:
    ffprobe = find_ffprobe()
    if not ffprobe:
        return False
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-probesize",
                "50000000",
                "-analyzeduration",
                "50000000",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                path,
            ],
            capture_output=True,
            text=True,
            timeout=40,
            **_subprocess_kwargs(),
        )
        data = json.loads(proc.stdout or "{}")
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return False
    return _fill_from_ffprobe_json(info, data) and info["duration"] > 0


def _apply_ffmpeg_banner(path: str, info: dict) -> None:
    program = find_ffmpeg()
    if not program:
        return
    try:
        proc = subprocess.run(
            [program, "-hide_banner", "-i", path],
            capture_output=True,
            text=True,
            timeout=25,
            **_subprocess_kwargs(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return
    text = proc.stderr or ""
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if match:
        hours, minutes, seconds = match.groups()
        info["duration"] = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    if "Audio:" in text:
        info["has_audio"] = True
    if "Video:" in text:
        info["_video"] = True
    size = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", text)
    if size:
        info["width"] = int(size.group(1))
        info["height"] = int(size.group(2))
    fps_match = re.search(r"(\d+(?:\.\d+)?)\s*fps", text)
    if fps_match:
        fps = float(fps_match.group(1))
        if 1 <= fps <= 120:
            info["fps"] = fps


def open_video_capture(path: str):
    """Open a movie with the backend that can actually decode a frame."""
    try:
        import cv2
    except Exception:
        return None
    backends = []
    if hasattr(cv2, "CAP_FFMPEG"):
        backends.append(cv2.CAP_FFMPEG)
    if sys.platform == "win32" and hasattr(cv2, "CAP_MSMF"):
        backends.append(cv2.CAP_MSMF)
    backends.append(None)
    for backend in backends:
        try:
            capture = cv2.VideoCapture(path) if backend is None else cv2.VideoCapture(path, backend)
        except Exception:
            continue
        if not capture.isOpened():
            capture.release()
            continue
        ok, frame = capture.read()
        if not ok or frame is None:
            capture.release()
            continue
        capture.set(cv2.CAP_PROP_POS_MSEC, 0)
        return capture
    return None


def _apply_opencv(path: str, info: dict) -> None:
    capture = open_video_capture(path)
    if capture is None:
        return
    try:
        import cv2

        fps = float(capture.get(cv2.CAP_PROP_FPS) or 0)
        frames = float(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    finally:
        capture.release()
    if width > 0 and height > 0:
        info["width"] = width
        info["height"] = height
        info["_video"] = True
    if fps > 1 and frames > 0:
        info["duration"] = frames / fps
        info["fps"] = fps if fps <= 120 else 30.0


def _duration_by_counting_frames(path: str) -> float:
    ffprobe = find_ffprobe()
    if not ffprobe:
        return 0.0
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-count_frames",
                "-show_entries",
                "stream=nb_read_frames,avg_frame_rate,r_frame_rate",
                "-of",
                "json",
                path,
            ],
            capture_output=True,
            text=True,
            timeout=90,
            **_subprocess_kwargs(),
        )
        data = json.loads(proc.stdout or "{}")
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return 0.0
    streams = data.get("streams") or []
    if not streams or not isinstance(streams[0], dict):
        return 0.0
    stream = dict(streams[0])
    stream["nb_frames"] = stream.get("nb_read_frames")
    return _stream_seconds(stream)


def probe_media(path: str) -> dict:
    info = {
        "path": path,
        "duration": 0.0,
        "fps": 30.0,
        "width": 1280,
        "height": 720,
        "has_audio": False,
    }
    if not path or not Path(path).exists():
        return info
    if not _apply_ffprobe(path, info):
        _apply_ffmpeg_banner(path, info)
    if info["duration"] <= 0:
        _apply_opencv(path, info)
    if info["duration"] <= 0 and info.get("_video"):
        counted = _duration_by_counting_frames(path)
        if counted > 0:
            info["duration"] = counted
    info["has_video"] = bool(info.pop("_video", None))
    info["width"] = _even(int(info["width"]))
    info["height"] = _even(int(info["height"]))
    return info


def thumbnail_dir(path: str) -> Path:
    file_path = Path(path)
    stamp = int(file_path.stat().st_mtime) if file_path.exists() else 0
    digest = hashlib.sha1(f"{path}|{stamp}".encode()).hexdigest()[:16]
    folder = CONFIG_DIR / "video_editor" / "thumbs" / digest
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _report_thumb_progress(piece: bytes, duration: float, on_progress) -> None:
    if not piece or on_progress is None:
        return
    frac = progress_from_ffmpeg_line(piece.decode("utf-8", "replace"), duration)
    if frac is not None:
        on_progress(frac)


def progress_from_ffmpeg_line(line: str, duration: float) -> float | None:
    match = _TIME_RE.search(line or "")
    if match is None or duration <= 0:
        return None
    return max(0.0, min(1.0, _clock_seconds(match) / duration))


def _thumbs_opencv(path: str, folder: Path, on_progress=None, duration: float = 0.0) -> list[str]:
    try:
        import cv2
    except Exception:
        return []
    capture = cv2.VideoCapture(path)
    saved: list[str] = []
    try:
        if not capture.isOpened():
            return []
        fps = float(capture.get(cv2.CAP_PROP_FPS) or 30) or 30
        frames = float(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        duration = frames / fps if frames else 0
        second = 0
        while second <= duration + 0.01 and second < 7200:
            capture.set(cv2.CAP_PROP_POS_MSEC, second * 1000)
            ok, frame = capture.read()
            if not ok:
                break
            frame = cv2.resize(frame, (160, 90))
            dest = folder / f"t_{second:05d}.jpg"
            cv2.imwrite(str(dest), frame)
            saved.append(str(dest))
            if on_progress and duration > 0:
                on_progress(min(1.0, second / duration))
            second += 1
    finally:
        capture.release()
    return saved


def gpu_thumbnail_commands(program: str, path: str, pattern: str) -> list[list[str]]:
    """Filmstrip commands. Decode stays on the GPU."""
    return [
        [
            program,
            "-y",
            "-hwaccel",
            "cuda",
            "-hwaccel_output_format",
            "cuda",
            "-i",
            path,
            "-vf",
            "scale_cuda=160:90,hwdownload,format=nv12,fps=1",
            "-q:v",
            "7",
            pattern,
        ],
        [
            program,
            "-y",
            "-hwaccel",
            "d3d11va",
            "-hwaccel_output_format",
            "d3d11",
            "-i",
            path,
            "-vf",
            "hwdownload,format=nv12,fps=1,scale=160:90",
            "-q:v",
            "7",
            pattern,
        ],
    ]


def grab_gpu_frame(path: str, seconds: float, dest: Path) -> bool:
    """Grab one preview frame with the GPU decoder."""
    program = find_ffmpeg()
    if not program:
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    stamp = f"{max(0.0, float(seconds)):.3f}"
    commands = [
        [program, "-y", "-hwaccel", "cuda", "-ss", stamp, "-i", path, "-frames:v", "1", "-q:v", "3", str(dest)],
        [program, "-y", "-hwaccel", "d3d11va", "-ss", stamp, "-i", path, "-frames:v", "1", "-q:v", "3", str(dest)],
    ]
    for command in commands:
        try:
            subprocess.run(command, capture_output=True, timeout=20, **_subprocess_kwargs())
        except (OSError, subprocess.TimeoutExpired):
            continue
        if dest.exists() and dest.stat().st_size > 0:
            return True
    return False


def preview_ffplay_command(program: str, path: str, start: float, duration: float, rate: float = 1.0) -> list[str]:
    """Play the clip's sound in its own process, outside Silva's microphone."""
    command = [
        program,
        "-nodisp",
        "-autoexit",
        "-loglevel",
        "error",
        "-ss",
        f"{max(0.0, start):.3f}",
        "-t",
        f"{max(0.05, duration):.3f}",
    ]
    filters = _atempo_filters(rate)
    if filters:
        command.extend(["-af", ",".join(filters)])
    command.append(path)
    return command


def preview_audio_command(program: str, path: str, start: float, duration: float, rate: float = 1.0) -> list[str]:
    command = [
        program,
        "-ss",
        f"{max(0.0, start):.3f}",
        "-t",
        f"{max(0.05, duration):.3f}",
        "-i",
        path,
        "-vn",
    ]
    filters = _atempo_filters(rate)
    if filters:
        command.extend(["-filter:a", ",".join(filters)])
    command.extend(["-f", "s16le", "-ac", "2", "-ar", "48000", "pipe:1"])
    return command


def _atempo_filters(rate: float) -> list[str]:
    speed = max(0.25, min(1.0, float(rate or 1.0)))
    if speed >= 0.99:
        return []
    filters = []
    while speed < 0.99:
        step = 0.5 if speed < 0.5 else speed
        filters.append(f"atempo={step:.3f}")
        speed /= step
    return filters


def _collect_thumbnail_command(command: list[str], folder: Path, on_progress, duration: float) -> list[str]:
    for old in folder.glob("t_*.jpg"):
        try:
            old.unlink()
        except OSError:
            pass
    try:
        proc = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            **_subprocess_kwargs(),
        )
    except OSError:
        return []
    started = time.monotonic()
    pending = b""
    try:
        assert proc.stderr is not None
        while True:
            if time.monotonic() - started > 900:
                proc.kill()
                break
            chunk = proc.stderr.read(256)
            if not chunk:
                break
            pending += chunk
            pieces = re.split(br"[\r\n]", pending)
            pending = pieces.pop() if pieces else b""
            for piece in pieces:
                _report_thumb_progress(piece, duration, on_progress)
        if pending:
            _report_thumb_progress(pending, duration, on_progress)
        proc.wait()
    finally:
        if proc.stderr is not None:
            proc.stderr.close()
    return [str(item) for item in sorted(folder.glob("t_*.jpg"))]


def extract_thumbnails(path: str, on_progress=None, duration: float = 0.0) -> list[str]:
    folder = thumbnail_dir(path)
    existing = sorted(folder.glob("t_*.jpg"))
    if existing:
        if on_progress:
            on_progress(1.0)
        return [str(item) for item in existing]
    program = find_ffmpeg()
    if not program:
        log_error(f"Video editor compile needs FFmpeg for {Path(path).name}")
        return []
    pattern = str(folder / "t_%05d.jpg")
    saved: list[str] = []
    for command in gpu_thumbnail_commands(program, path, pattern):
        saved = _collect_thumbnail_command(command, folder, on_progress, duration)
        if saved:
            if on_progress:
                on_progress(1.0)
            return saved
    log_error(f"Video editor GPU compile produced no frames for {Path(path).name}")
    return []


def compile_video(path: str, on_progress=None) -> dict:
    """Read a dropped video and build the filmstrip the editor scrubs through."""
    if on_progress:
        on_progress(0.02)
    info = probe_media(path)
    duration = float(info.get("duration") or 0)

    def thumb_progress(frac: float) -> None:
        if on_progress:
            on_progress(0.05 + 0.95 * max(0.0, min(1.0, frac)))

    frames = extract_thumbnails(path, on_progress=thumb_progress, duration=duration) if duration > 0 else []
    if on_progress:
        on_progress(1.0)
    return {"info": info, "frames": frames}


def ffmpeg_command(
    plan: ExportPlan,
    output: str,
    *,
    ffmpeg: str,
    encoder: dict,
    width: int,
    height: int,
    mode: str = "video",
) -> list[str]:
    if mode == "video" and (plan.duration <= 0 or not plan.video):
        raise RuntimeError("Add a video before rendering.")
    if mode == "audio" and plan.duration <= 0:
        raise RuntimeError("There is no sound to mix yet.")
    width = _even(width)
    height = _even(height)
    fps = min(60, max(1, int(round(plan.fps or 30))))
    input_args: list[str] = []
    file_index: dict[str, int] = {}
    next_index = 0

    def add_file(path: str) -> int:
        nonlocal next_index
        if path in file_index:
            return file_index[path]
        file_index[path] = next_index
        input_args.extend(["-i", path])
        next_index += 1
        return file_index[path]

    def add_bleep(duration: float) -> int:
        nonlocal next_index
        idx = next_index
        safe = max(0.05, duration)
        input_args.extend(
            ["-f", "lavfi", "-t", f"{safe:.3f}", "-i", f"aevalsrc=0.35*sin(2*PI*1000*t):s=48000:d={safe:.3f}"]
        )
        next_index += 1
        return idx

    filters: list[str] = []
    if mode == "video":
        labels: list[str] = []
        for number, piece in enumerate(plan.video):
            label = f"v{number}"
            if piece.black:
                dur = max(0.04, piece.duration)
                filters.append(
                    f"color=c=black:s={width}x{height}:r={fps}:d={dur:.3f},format=yuv420p,setsar=1[{label}]"
                )
            else:
                idx = add_file(piece.path)
                filters.append(
                    f"[{idx}:v]trim=start={piece.source_in:.3f}:end={piece.source_out:.3f},"
                    f"setpts=PTS-STARTPTS,"
                    f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                    f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black,"
                    f"fps={fps},format=yuv420p,setsar=1[{label}]"
                )
            labels.append(f"[{label}]")
        if len(labels) == 1:
            filters.append(f"{labels[0]}null[vout]")
        else:
            filters.append(f"{''.join(labels)}concat=n={len(labels)}:v=1:a=0[vout]")

    audio_labels: list[str] = []
    for number, piece in enumerate(plan.audio):
        label = f"a{number}"
        delay = max(0, int(round(piece.timeline_start * 1000)))
        if piece.bleep:
            idx = add_bleep(piece.duration)
            filters.append(
                f"[{idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
                f"volume={piece.volume:.3f},adelay={delay}|{delay}[{label}]"
            )
        elif piece.path:
            idx = add_file(piece.path)
            filters.append(
                f"[{idx}:a]atrim=start={piece.source_in:.3f}:end={piece.source_out:.3f},"
                f"asetpts=PTS-STARTPTS,"
                f"aformat=sample_rates=48000:channel_layouts=stereo,"
                f"volume={piece.volume:.3f},adelay={delay}|{delay}[{label}]"
            )
        else:
            continue
        audio_labels.append(f"[{label}]")

    if not audio_labels:
        filters.append(
            f"anullsrc=r=48000:cl=stereo,atrim=0:{max(0.1, plan.duration):.3f},"
            "aformat=sample_rates=48000:channel_layouts=stereo[aout]"
        )
    elif len(audio_labels) == 1:
        filters.append(f"{audio_labels[0]}anull[aout]")
    else:
        filters.append(
            f"{''.join(audio_labels)}amix=inputs={len(audio_labels)}:"
            "duration=longest:dropout_transition=0:normalize=0[aout]"
        )

    graph = ";".join(filters)
    if mode == "audio":
        return [
            ffmpeg,
            "-y",
            *input_args,
            "-filter_complex",
            graph,
            "-map",
            "[aout]",
            "-ac",
            "2",
            "-ar",
            "48000",
            "-t",
            f"{plan.duration:.3f}",
            output,
        ]
    return [
        ffmpeg,
        "-y",
        *input_args,
        "-filter_complex",
        graph,
        "-map",
        "[vout]",
        "-map",
        "[aout]",
        "-c:v",
        str(encoder.get("codec") or "libx264"),
        *list(encoder.get("args") or []),
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-t",
        f"{plan.duration:.3f}",
        "-movflags",
        "+faststart",
        output,
    ]


def _clock_seconds(match: re.Match[str]) -> float:
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def _run_ffmpeg(command: list[str], duration: float, on_progress, label: str) -> None:
    try:
        proc = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            **_subprocess_kwargs(),
        )
    except OSError as exc:
        raise RuntimeError(f"Could not start FFmpeg: {exc}") from exc
    lines: list[str] = []
    last = -1
    code = 1
    try:
        assert proc.stderr is not None
        for line in proc.stderr:
            lines.append(line)
            match = _TIME_RE.search(line)
            if match and on_progress and duration > 0:
                percent = int(min(99, (_clock_seconds(match) / duration) * 100))
                if percent != last:
                    last = percent
                    on_progress(f"{label} {percent}%")
        code = proc.wait()
    finally:
        if proc.stderr is not None:
            proc.stderr.close()
        if proc.stdout is not None:
            proc.stdout.close()
    if code != 0:
        tail = "".join(lines[-25:]).strip()
        raise RuntimeError(tail or f"FFmpeg stopped with code {code}.")


def render_project(project: Project, output: str, on_progress=None, *, encoder: dict | None = None) -> dict:
    program = find_ffmpeg()
    if not program:
        raise RuntimeError("FFmpeg is not installed, so the video cannot be rendered.")
    plan = build_export(project)
    if plan.duration <= 0 or not any(not piece.black for piece in plan.video):
        raise RuntimeError("Add a video before rendering.")
    for piece in list(plan.video) + list(plan.audio):
        if piece.path and not piece.black and not piece.bleep and not Path(piece.path).exists():
            raise RuntimeError(f"Missing media file: {piece.path}")
    sample = next(piece for piece in plan.video if piece.path)
    probed = probe_media(sample.path)
    chosen = encoder or pick_encoder(program)
    command = ffmpeg_command(
        plan,
        output,
        ffmpeg=program,
        encoder=chosen,
        width=int(probed.get("width") or 1280),
        height=int(probed.get("height") or 720),
    )
    label = f"Rendering with {chosen['label']}"
    if on_progress:
        on_progress(label)
    try:
        _run_ffmpeg(command, plan.duration, on_progress, label)
    except RuntimeError:
        if encoder is not None or chosen.get("codec") == "libx264":
            raise
        if on_progress:
            on_progress("The hardware encoder failed. Rendering with CPU x264 instead.")
        fallback = dict(CPU_ENCODER)
        command = ffmpeg_command(
            plan,
            output,
            ffmpeg=program,
            encoder=fallback,
            width=int(probed.get("width") or 1280),
            height=int(probed.get("height") or 720),
        )
        _run_ffmpeg(command, plan.duration, on_progress, "Rendering with CPU x264")
        chosen = fallback
    if on_progress:
        on_progress(f"Saved {output}")
    return {"output": output, "encoder": chosen["label"]}


def write_preview_wav(project: Project, dest: Path) -> bool:
    program = find_ffmpeg()
    if not program:
        return False
    plan = build_export(project)
    if plan.duration <= 0 or not plan.audio:
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    command = ffmpeg_command(
        plan,
        str(dest),
        ffmpeg=program,
        encoder=CPU_ENCODER,
        width=16,
        height=16,
        mode="audio",
    )
    _run_ffmpeg(command, plan.duration, None, "Mixing")
    return dest.exists() and dest.stat().st_size > 44
