"""Timeline model for the Silva video editor.

The picture lives on one track. The video's own sound is a separate track.
Extra sound tracks, cut marks, and word covers are plain data so the window
and the renderer share one set of rules.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path


VIDEO_TRACK = 0
VIDEO_AUDIO_TRACK = 1

VIDEO_EXTENSIONS = {
    ".mp4",
    ".m4v",
    ".mov",
    ".mkv",
    ".avi",
    ".webm",
    ".wmv",
    ".mpeg",
    ".mpg",
    ".mpeg4",
    ".3gp",
    ".3g2",
    ".ts",
    ".mts",
    ".m2ts",
    ".m2t",
    ".flv",
    ".f4v",
    ".qt",
    ".vob",
    ".ogv",
    ".asf",
    ".divx",
}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".aac", ".m4a", ".flac", ".ogg", ".wma", ".aiff", ".aif"}
_AUDIO_BRANDS = {b"M4A ", b"M4B ", b"M4P "}

VIDEO_AUDIO_COLOR = "#2E7D32"
TRACK_COLORS = (
    "#1E88E5",
    "#8E24AA",
    "#FB8C00",
    "#00ACC1",
    "#E53935",
    "#FDD835",
    "#6D4C41",
    "#3949AB",
)


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def normalize_media_path(path: str) -> str:
    text = str(path or "").strip().strip('"').strip()
    if text.lower().startswith("file:"):
        from urllib.parse import unquote, urlparse

        parsed = urlparse(text)
        text = unquote(parsed.path or "")
        if len(text) >= 3 and text[0] == "/" and text[2] == ":":
            text = text[1:]
    if not text:
        return ""
    return str(Path(text))


def kind_for_path(path: str) -> str | None:
    suffix = Path(str(path or "")).suffix.lower()
    if suffix in VIDEO_EXTENSIONS:
        return "video"
    if suffix in AUDIO_EXTENSIONS:
        return "audio"
    return _sniff_container(path)


def _sniff_container(path: str) -> str | None:
    try:
        handle = open(path, "rb")
    except OSError:
        return None
    try:
        header = handle.read(32)
    finally:
        handle.close()
    if len(header) < 12 or header[4:8] != b"ftyp":
        return None
    if header[8:12] in _AUDIO_BRANDS:
        return "audio"
    return "video"


@dataclass
class Track:
    index: int
    name: str
    color: str
    kind: str
    muted: bool = False


@dataclass
class Clip:
    id: str
    path: str
    kind: str
    track: int
    timeline_start: float
    source_in: float
    source_out: float
    media_duration: float
    color: str
    label: str
    group: str = ""
    sync: bool = False
    muted: bool = False
    volume: float = 1.0
    words: tuple[str, ...] = ()
    censor: bool = False
    bleep: bool = False
    replacement_path: str = ""

    @property
    def duration(self) -> float:
        return max(0.0, self.source_out - self.source_in)

    @property
    def timeline_end(self) -> float:
        return self.timeline_start + self.duration


@dataclass(frozen=True)
class ExportPiece:
    path: str
    source_in: float
    source_out: float
    timeline_start: float
    volume: float = 1.0
    bleep: bool = False
    black: bool = False

    @property
    def duration(self) -> float:
        return max(0.0, self.source_out - self.source_in)


@dataclass(frozen=True)
class ExportPlan:
    video: tuple[ExportPiece, ...]
    audio: tuple[ExportPiece, ...]
    duration: float
    fps: float


@dataclass
class Project:
    title: str = "Untitled"
    clips: list[Clip] = field(default_factory=list)
    tracks: list[Track] = field(default_factory=list)
    cut_marks: list[float] = field(default_factory=list)
    playhead: float = 0.0
    output_dir: str = ""
    fps: float = 30.0


def new_project() -> Project:
    project = Project()
    project.tracks = [
        Track(VIDEO_TRACK, "Video", "#263238", "video"),
        Track(VIDEO_AUDIO_TRACK, "Video audio", VIDEO_AUDIO_COLOR, "audio"),
    ]
    return project


def timeline_duration(project: Project) -> float:
    if not project.clips:
        return 0.0
    return max(clip.timeline_end for clip in project.clips)


def format_timecode(seconds: float, fps: float = 30.0) -> str:
    rate = max(1, int(round(fps or 30)))
    total = int(round(max(0.0, float(seconds)) * rate))
    frames = total % rate
    whole = total // rate
    ss = whole % 60
    mm = (whole // 60) % 60
    hh = whole // 3600
    return f"TCG {hh:02d}:{mm:02d}:{ss:02d}:{frames:02d}"


def find_clip(project: Project, clip_id: str) -> Clip | None:
    for clip in project.clips:
        if clip.id == clip_id:
            return clip
    return None


def track_by_index(project: Project, index: int) -> Track | None:
    for track in project.tracks:
        if track.index == index:
            return track
    return None


def track_color(project: Project, index: int) -> str:
    track = track_by_index(project, index)
    return track.color if track is not None else "#607D8B"


def video_track_end(project: Project) -> float:
    ends = [clip.timeline_end for clip in project.clips if clip.kind == "video"]
    return max(ends) if ends else 0.0


def add_video(
    project: Project,
    path: str,
    duration: float,
    *,
    timeline_start: float | None = None,
    has_audio: bool = True,
    label: str = "",
    fps: float | None = None,
) -> list[Clip]:
    length = max(0.0, float(duration))
    if length < 0.05:
        return []
    if fps and 1 <= fps <= 120 and not any(clip.kind == "video" for clip in project.clips):
        project.fps = float(fps)
    start = video_track_end(project) if timeline_start is None else max(0.0, float(timeline_start))
    name = label or Path(path).stem or "Video"
    group = new_id()
    video = Clip(
        id=new_id(),
        path=path,
        kind="video",
        track=VIDEO_TRACK,
        timeline_start=start,
        source_in=0.0,
        source_out=length,
        media_duration=length,
        color="#37474F",
        label=name,
        group=group,
        sync=True,
    )
    created = [video]
    if has_audio:
        created.append(
            Clip(
                id=new_id(),
                path=path,
                kind="audio",
                track=VIDEO_AUDIO_TRACK,
                timeline_start=start,
                source_in=0.0,
                source_out=length,
                media_duration=length,
                color=track_color(project, VIDEO_AUDIO_TRACK),
                label=f"{name} audio",
                group=group,
                sync=True,
            )
        )
    project.clips.extend(created)
    return created


def add_audio_track(project: Project, name: str = "") -> Track:
    index = max(track.index for track in project.tracks) + 1
    color = TRACK_COLORS[(index - 2) % len(TRACK_COLORS)]
    track = Track(index, name or f"Audio {index - 1}", color, "audio")
    project.tracks.append(track)
    return track


def set_track_color(project: Project, index: int, color: str) -> None:
    chosen = str(color or "").strip()
    if not chosen:
        return
    track = track_by_index(project, index)
    if track is None or track.kind != "audio":
        return
    track.color = chosen
    for clip in project.clips:
        if clip.track == index and clip.kind == "audio":
            clip.color = chosen


def set_track_muted(project: Project, index: int, muted: bool) -> None:
    track = track_by_index(project, index)
    if track is not None and track.kind == "audio":
        track.muted = bool(muted)


def add_audio(
    project: Project,
    path: str,
    duration: float,
    track: int,
    timeline_start: float,
    *,
    label: str = "",
) -> Clip | None:
    length = max(0.0, float(duration))
    if length < 0.05 or track_by_index(project, track) is None:
        return None
    clip = Clip(
        id=new_id(),
        path=path,
        kind="audio",
        track=track,
        timeline_start=max(0.0, float(timeline_start)),
        source_in=0.0,
        source_out=length,
        media_duration=length,
        color=track_color(project, track),
        label=label or Path(path).stem or "Audio",
    )
    project.clips.append(clip)
    return clip


def place_words(
    project: Project,
    words: list[str] | tuple[str, ...],
    timeline_start: float,
    *,
    duration: float | None = None,
    bleep: bool = True,
) -> Clip:
    cleaned = tuple(part.strip() for part in words if str(part).strip())
    span = float(duration) if duration is not None else min(3.0, max(0.5, 0.7 * max(1, len(cleaned))))
    span = min(3600.0, max(0.1, span))
    label = ", ".join(cleaned) if cleaned else "Bleep"
    clip = Clip(
        id=new_id(),
        path="",
        kind="audio",
        track=VIDEO_AUDIO_TRACK,
        timeline_start=max(0.0, float(timeline_start)),
        source_in=0.0,
        source_out=span,
        media_duration=3600.0,
        color=track_color(project, VIDEO_AUDIO_TRACK),
        label=label,
        words=cleaned,
        censor=True,
        bleep=bool(bleep),
    )
    project.clips.append(clip)
    return clip


def place_bleep(project: Project, timeline_start: float, duration: float = 1.0) -> Clip:
    return place_words(project, (), timeline_start, duration=duration, bleep=True)


def marked_span(project: Project) -> tuple[float, float] | None:
    points = [float(mark) for mark in project.cut_marks]
    if len(points) == 1:
        points.append(float(project.playhead))
    if len(points) < 2:
        return None
    start, end = sorted(points[:2])
    if end - start < 0.05:
        return None
    return start, end


def set_marks(project: Project, start: float, end: float) -> None:
    left = round(max(0.0, min(start, end)), 3)
    right = round(max(0.0, max(start, end)), 3)
    if right - left < 0.05:
        project.cut_marks = [left]
    else:
        project.cut_marks = [left, right]


def cut_action(project: Project, *, highlighted: bool = False) -> str:
    """Arm a cut from the start of the video to the main red line, then remove it once highlighted."""
    play = round(max(0.0, float(project.playhead)), 3)
    marks = [round(float(mark), 3) for mark in project.cut_marks]
    armed = len(marks) >= 2 or (len(marks) == 1 and abs(marks[0] - play) >= 0.05)
    if armed:
        if not highlighted:
            return "highlight"
        return "deleted" if delete_between(project) else "narrow"
    if play < 0.05:
        return "same"
    project.cut_marks = [0.0]
    return "armed"


def delete_between(project: Project) -> bool:
    span = marked_span(project)
    if span is None:
        return False
    start, end = span
    gap = end - start
    kept: list[Clip] = []
    group_pairs: dict[str, tuple[str, str]] = {}
    for clip in project.clips:
        if clip.duration < 0.05:
            continue
        c0 = clip.timeline_start
        c1 = clip.timeline_end
        if c1 <= start + 0.02:
            kept.append(clip)
            continue
        if c0 >= end - 0.02:
            clip.timeline_start = max(0.0, c0 - gap)
            kept.append(clip)
            continue
        if c0 >= start - 0.02 and c1 <= end + 0.02:
            continue
        if c0 < start and c1 > end:
            left = replace(clip, id=new_id(), source_out=clip.source_in + (start - c0))
            right = replace(
                clip,
                id=new_id(),
                timeline_start=start,
                source_in=clip.source_in + (end - c0),
            )
            if clip.group:
                pair = group_pairs.setdefault(clip.group, (new_id(), new_id()))
                left.group, right.group = pair
            if left.duration >= 0.05:
                kept.append(left)
            if right.duration >= 0.05:
                kept.append(right)
            continue
        if c0 < start < c1:
            clip.source_out = clip.source_in + (start - c0)
            if clip.duration >= 0.05:
                kept.append(clip)
            continue
        if c0 < end < c1:
            clip.source_in = clip.source_in + (end - c0)
            clip.timeline_start = start
            if clip.duration >= 0.05:
                kept.append(clip)
            continue
        kept.append(clip)
    project.clips = kept
    project.cut_marks.clear()
    project.playhead = start
    return True


def _split_clip(clip: Clip, time: float) -> tuple[Clip, Clip]:
    offset = time - clip.timeline_start
    left = replace(clip, id=new_id(), source_out=clip.source_in + offset)
    right = replace(clip, id=new_id(), timeline_start=time, source_in=clip.source_in + offset)
    return left, right


def split_at(project: Project, time: float) -> int:
    result: list[Clip] = []
    groups: dict[str, tuple[str, str]] = {}
    count = 0
    for clip in project.clips:
        if clip.timeline_start + 0.05 < time < clip.timeline_end - 0.05:
            left, right = _split_clip(clip, time)
            if clip.group:
                pair = groups.setdefault(clip.group, (new_id(), new_id()))
                left.group, right.group = pair
            result.extend((left, right))
            count += 1
        else:
            result.append(clip)
    project.clips = result
    return count


def _sync_members(project: Project, clip: Clip) -> list[Clip]:
    if clip.sync and clip.group:
        members = [item for item in project.clips if item.group == clip.group and item.sync]
        if members:
            return members
    return [clip]


def move_clip(project: Project, clip_id: str, new_start: float) -> None:
    clip = find_clip(project, clip_id)
    if clip is None:
        return
    members = _sync_members(project, clip)
    delta = max(0.0, float(new_start)) - clip.timeline_start
    if delta < 0:
        lowest = min(item.timeline_start for item in members)
        if lowest + delta < 0:
            delta = -lowest
    for item in members:
        item.timeline_start = max(0.0, item.timeline_start + delta)


def trim_edge(project: Project, clip_id: str, edge: str, timeline_time: float) -> None:
    clip = find_clip(project, clip_id)
    if clip is None:
        return
    members = _sync_members(project, clip)
    if edge == "start":
        delta = float(timeline_time) - clip.timeline_start
        delta = max(delta, max(-item.source_in for item in members))
        delta = min(delta, min(item.duration - 0.1 for item in members))
        for item in members:
            item.timeline_start += delta
            item.source_in += delta
        return
    delta = float(timeline_time) - clip.timeline_end
    grow = min(item.media_duration - item.source_out for item in members)
    shrink = min(item.duration - 0.1 for item in members)
    delta = min(delta, grow) if delta > 0 else max(delta, -shrink)
    for item in members:
        item.source_out += delta


def remove_clip(project: Project, clip_id: str) -> None:
    clip = find_clip(project, clip_id)
    if clip is None:
        return
    if clip.sync and clip.group:
        drop = {item.id for item in project.clips if item.group == clip.group and item.sync}
        project.clips = [item for item in project.clips if item.id not in drop]
        return
    project.clips = [item for item in project.clips if item.id != clip_id]


def duplicate_clips(clips: list[Clip], timeline_start: float) -> list[Clip]:
    if not clips:
        return []
    origin = min(clip.timeline_start for clip in clips)
    shift = max(0.0, float(timeline_start)) - origin
    groups: dict[str, str] = {}
    copies: list[Clip] = []
    for clip in clips:
        group = ""
        if clip.group:
            group = groups.setdefault(clip.group, new_id())
        copies.append(replace(clip, id=new_id(), group=group, timeline_start=max(0.0, clip.timeline_start + shift)))
    return copies


def _without_holes(clip: Clip, holes: list[tuple[float, float]]) -> list[tuple[float, float, float, float]]:
    spans = [(clip.timeline_start, clip.timeline_end)]
    for left, right in sorted(holes):
        nxt: list[tuple[float, float]] = []
        for start, end in spans:
            if right <= start or left >= end:
                nxt.append((start, end))
                continue
            if left > start:
                nxt.append((start, left))
            if right < end:
                nxt.append((right, end))
        spans = nxt
    pieces: list[tuple[float, float, float, float]] = []
    for start, end in spans:
        if end - start < 0.04:
            continue
        src_in = clip.source_in + (start - clip.timeline_start)
        pieces.append((start, end, src_in, src_in + (end - start)))
    return pieces


def build_export(project: Project) -> ExportPlan:
    fps = float(project.fps) if 1 <= float(project.fps or 0) <= 120 else 30.0
    videos = [clip for clip in project.clips if clip.kind == "video" and clip.duration >= 0.05 and clip.path]
    videos.sort(key=lambda clip: (clip.timeline_start, clip.id))
    sequence: list[ExportPiece] = []
    cursor = 0.0
    for clip in videos:
        start = max(clip.timeline_start, cursor)
        if start >= clip.timeline_end - 0.04:
            continue
        if start > cursor + 0.04:
            sequence.append(ExportPiece("", 0.0, start - cursor, cursor, black=True))
            cursor = start
        src_in = clip.source_in + (start - clip.timeline_start)
        sequence.append(ExportPiece(clip.path, src_in, clip.source_out, cursor))
        cursor = start + (clip.source_out - src_in)

    muted = {track.index for track in project.tracks if track.muted}
    audio: list[ExportPiece] = []
    for track in project.tracks:
        if track.kind != "audio" or track.index in muted:
            continue
        clips = [
            clip
            for clip in project.clips
            if clip.track == track.index and clip.kind == "audio" and not clip.muted and clip.duration >= 0.05
        ]
        holes = [(clip.timeline_start, clip.timeline_end) for clip in clips if clip.censor]
        for clip in clips:
            if clip.censor:
                path = clip.replacement_path or clip.path
                if path:
                    audio.append(
                        ExportPiece(path, clip.source_in, clip.source_out, clip.timeline_start, clip.volume)
                    )
                elif clip.bleep:
                    audio.append(
                        ExportPiece("", 0.0, clip.duration, clip.timeline_start, clip.volume, bleep=True)
                    )
                continue
            if not clip.path:
                continue
            for start, _end, src_in, src_out in _without_holes(clip, holes):
                audio.append(ExportPiece(clip.path, src_in, src_out, start, clip.volume))

    audio_end = max((piece.timeline_start + piece.duration for piece in audio), default=0.0)
    duration = max(cursor, audio_end, 0.0)
    if duration > cursor + 0.04:
        sequence.append(ExportPiece("", 0.0, duration - cursor, cursor, black=True))
    return ExportPlan(tuple(sequence), tuple(audio), duration, fps)


def project_to_dict(project: Project) -> dict:
    return {
        "title": project.title,
        "fps": project.fps,
        "playhead": project.playhead,
        "output_dir": project.output_dir,
        "cut_marks": list(project.cut_marks),
        "tracks": [asdict(track) for track in project.tracks],
        "clips": [asdict(clip) for clip in project.clips],
    }


def project_from_dict(data: dict) -> Project:
    project = new_project()
    project.title = str(data.get("title") or "Untitled")
    project.fps = float(data.get("fps") or 30.0)
    project.playhead = float(data.get("playhead") or 0.0)
    project.output_dir = str(data.get("output_dir") or "")
    project.cut_marks = [float(mark) for mark in data.get("cut_marks") or []]
    tracks = []
    for raw in data.get("tracks") or []:
        if isinstance(raw, dict):
            tracks.append(
                Track(
                    index=int(raw.get("index", 0)),
                    name=str(raw.get("name") or "Track"),
                    color=str(raw.get("color") or "#607D8B"),
                    kind=str(raw.get("kind") or "audio"),
                    muted=bool(raw.get("muted", False)),
                )
            )
    if tracks:
        project.tracks = tracks
    clips: list[Clip] = []
    for raw in data.get("clips") or []:
        if not isinstance(raw, dict):
            continue
        words = raw.get("words") or ()
        clips.append(
            Clip(
                id=str(raw.get("id") or new_id()),
                path=str(raw.get("path") or ""),
                kind=str(raw.get("kind") or "audio"),
                track=int(raw.get("track", VIDEO_AUDIO_TRACK)),
                timeline_start=float(raw.get("timeline_start") or 0.0),
                source_in=float(raw.get("source_in") or 0.0),
                source_out=float(raw.get("source_out") or 0.0),
                media_duration=float(raw.get("media_duration") or 0.0),
                color=str(raw.get("color") or "#607D8B"),
                label=str(raw.get("label") or ""),
                group=str(raw.get("group") or ""),
                sync=bool(raw.get("sync", False)),
                muted=bool(raw.get("muted", False)),
                volume=float(raw.get("volume") or 1.0),
                words=tuple(str(word) for word in words),
                censor=bool(raw.get("censor", False)),
                bleep=bool(raw.get("bleep", False)),
                replacement_path=str(raw.get("replacement_path") or ""),
            )
        )
    project.clips = clips
    return project


def mix_signature(project: Project) -> str:
    payload = project_to_dict(project)
    payload["playhead"] = 0
    payload["cut_marks"] = []
    return json.dumps(payload, sort_keys=True)
