"""Timeline, render command, and voice checks for the video editor."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from silva.commands.help_phrases import match_feature_id
from silva.commands.intent import is_action_command
from silva.media.video_editor_gpu import choose_encoder_from_listing, ffmpeg_command, find_ffmpeg, _fill_from_ffprobe_json
from silva.media.video_editor_model import (
    add_audio,
    add_audio_track,
    add_video,
    build_export,
    cut_action,
    delete_between,
    format_timecode,
    kind_for_path,
    move_clip,
    new_project,
    normalize_media_path,
    place_words,
    project_from_dict,
    project_to_dict,
    set_marks,
    set_track_color,
    split_at,
    timeline_duration,
    trim_edge,
)
from silva.media.video_editor_phrases import match_video_editor_speech
from silva.stt_quick_commands import is_complete_command


class VideoEditorTimelineTests(unittest.TestCase):
    def test_video_brings_its_own_audio_track(self) -> None:
        project = new_project()
        created = add_video(project, "clip.mp4", 10, has_audio=True, fps=30)
        self.assertEqual(len(created), 2)
        self.assertEqual(created[0].kind, "video")
        self.assertEqual(created[1].track, 1)
        self.assertEqual(created[0].group, created[1].group)
        self.assertEqual(created[1].color, "#2E7D32")
        self.assertEqual(project.fps, 30)

    def test_cut_marks_then_removes_the_middle(self) -> None:
        project = new_project()
        add_video(project, "clip.mp4", 10, has_audio=True)
        project.playhead = 5
        self.assertEqual(cut_action(project), "armed")
        self.assertEqual(project.cut_marks, [0.0])
        self.assertEqual(cut_action(project), "highlight")
        self.assertEqual(timeline_duration(project), 10)
        self.assertEqual(cut_action(project, highlighted=True), "deleted")
        self.assertAlmostEqual(timeline_duration(project), 5)
        self.assertFalse(project.cut_marks)
        video = [clip for clip in project.clips if clip.kind == "video"]
        audio = [clip for clip in project.clips if clip.kind == "audio"]
        self.assertEqual(len(video), 1)
        self.assertEqual(len(audio), 1)
        self.assertEqual(video[0].group, audio[0].group)
        self.assertAlmostEqual(video[0].source_in, 5)

    def test_dragged_range_deletes_on_confirm(self) -> None:
        project = new_project()
        add_video(project, "clip.mp4", 8, has_audio=False)
        set_marks(project, 1, 3)
        self.assertTrue(delete_between(project))
        self.assertAlmostEqual(timeline_duration(project), 6)

    def test_split_keeps_both_sides(self) -> None:
        project = new_project()
        add_video(project, "clip.mp4", 6, has_audio=True)
        self.assertEqual(split_at(project, 2), 2)
        self.assertAlmostEqual(timeline_duration(project), 6)
        self.assertEqual(len([clip for clip in project.clips if clip.kind == "video"]), 2)

    def test_sound_track_can_be_shortened_and_recolored(self) -> None:
        project = new_project()
        track = add_audio_track(project)
        clip = add_audio(project, "beep.wav", 30, track.index, 4, label="Beep")
        self.assertIsNotNone(clip)
        assert clip is not None
        trim_edge(project, clip.id, "end", 9)
        self.assertAlmostEqual(clip.timeline_end, 9)
        self.assertAlmostEqual(clip.duration, 5)
        set_track_color(project, track.index, "#112233")
        self.assertEqual(track.color, "#112233")
        self.assertEqual(clip.color, "#112233")
        move_clip(project, clip.id, 1)
        self.assertAlmostEqual(clip.timeline_start, 1)

    def test_words_cover_the_video_audio_and_add_a_bleep(self) -> None:
        project = new_project()
        add_video(project, "clip.mp4", 10, has_audio=True)
        place_words(project, ["secret"], 4, duration=1, bleep=True)
        plan = build_export(project)
        audible = [piece for piece in plan.audio if not piece.bleep]
        bleeps = [piece for piece in plan.audio if piece.bleep]
        self.assertEqual(len(bleeps), 1)
        self.assertAlmostEqual(bleeps[0].timeline_start, 4)
        covered = [piece.timeline_start for piece in audible]
        self.assertIn(0, covered)
        self.assertTrue(any(abs(piece.timeline_start - 5) < 0.01 for piece in audible))
        self.assertFalse(any(4 <= piece.timeline_start < 5 and piece.duration > 0.2 and not piece.bleep for piece in plan.audio if piece.timeline_start < 5 and piece.timeline_start + piece.duration > 4.2))

    def test_timecode_and_project_roundtrip(self) -> None:
        self.assertEqual(format_timecode(3669 + 1 / 30, 30), "TCG 01:01:09:01")
        project = new_project()
        add_video(project, "clip.mp4", 3, has_audio=False)
        project.output_dir = "D:/exports"
        restored = project_from_dict(project_to_dict(project))
        self.assertEqual(restored.output_dir, "D:/exports")
        self.assertEqual(len(restored.clips), 1)

    def test_render_command_uses_the_requested_gpu_encoder(self) -> None:
        listing = " V....D h264_nvenc           NVIDIA NVENC H.264 encoder\n"
        chosen = choose_encoder_from_listing(listing)
        self.assertEqual(chosen["codec"], "h264_nvenc")
        self.assertTrue(chosen["gpu"])
        self.assertEqual(choose_encoder_from_listing("libx264 only")["codec"], "libx264")
        project = new_project()
        add_video(project, "C:/clips/demo.mp4", 10, has_audio=True)
        place_words(project, ["nope"], 6, duration=0.5, bleep=True)
        plan = build_export(project)
        command = ffmpeg_command(
            plan,
            "C:/out/edit.mp4",
            ffmpeg="ffmpeg",
            encoder=chosen,
            width=1280,
            height=720,
        )
        text = " ".join(command)
        self.assertIn("h264_nvenc", text)
        self.assertIn("adelay=", text)
        self.assertIn("aevalsrc=", text)
        self.assertEqual(command.count("C:/clips/demo.mp4"), 1)
        self.assertIn("[vout]", command)
        self.assertIn("[aout]", command)

    def test_voice_opens_the_editor_without_stealing_help(self) -> None:
        self.assertEqual(match_video_editor_speech("open the video editor"), "open")
        self.assertEqual(match_video_editor_speech("please start the video editor"), "open")
        self.assertEqual(match_video_editor_speech("video editor"), "open")
        self.assertEqual(match_video_editor_speech("can you open up the video editor"), "open")
        self.assertEqual(match_video_editor_speech("pull up the video editor for me"), "open")
        self.assertIsNone(match_video_editor_speech("what is the video editor"))
        self.assertIsNone(match_video_editor_speech("how does the video editor work"))
        self.assertTrue(is_action_command("video editor"))
        self.assertTrue(is_action_command("open the video editor"))
        self.assertTrue(is_complete_command("open the video editor"))
        self.assertEqual(match_feature_id("what is the video editor"), "video_editor")


class VideoEditorMediaTests(unittest.TestCase):
    def test_mp4_types_and_file_links_are_videos(self) -> None:
        self.assertEqual(kind_for_path("phone.MP4"), "video")
        self.assertEqual(kind_for_path("clip.3gp"), "video")
        self.assertEqual(kind_for_path("movie.m4v"), "video")
        normalized = normalize_media_path("file:///C:/Videos/phone%20clip.mp4")
        self.assertTrue(normalized.lower().endswith("phone clip.mp4"))
        self.assertTrue(normalized[1:3] == ":\\" or normalized.lower().startswith("c:"))

    def test_extensionless_mp4_container_is_a_video(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "phone-download"
            path.write_bytes(b"\x00\x00\x00\x18ftypavc1\x00\x00\x00\x00")
            self.assertEqual(kind_for_path(str(path)), "video")
            audio = Path(folder) / "song.bin"
            audio.write_bytes(b"\x00\x00\x00\x18ftypM4A \x00\x00\x00\x00")
            self.assertEqual(kind_for_path(str(audio)), "audio")

    def test_missing_format_duration_uses_the_video_stream(self) -> None:
        info = {"duration": 0.0, "fps": 30.0, "width": 0, "height": 0, "has_audio": False}
        data = {
            "format": {"duration": "N/A", "tags": {"DURATION": "00:00:04.50"}},
            "streams": [
                {"codec_type": "video", "codec_name": "mjpeg", "nb_frames": "1", "width": 120, "height": 80},
                {
                    "codec_type": "video",
                    "codec_name": "hevc",
                    "width": 1920,
                    "height": 1080,
                    "avg_frame_rate": "30000/1001",
                    "duration": "4.5",
                },
                {"codec_type": "audio", "codec_name": "aac", "duration": "4.5"},
            ],
        }
        self.assertTrue(_fill_from_ffprobe_json(info, data))
        self.assertAlmostEqual(info["duration"], 4.5)
        self.assertTrue(info["_video"])
        self.assertTrue(info["has_audio"])
        self.assertEqual(info["width"], 1920)

    def test_clip_slides_after_the_line_reaches_halfway(self) -> None:
        from silva.gui.video_editor_popup import playhead_view_origin

        self.assertEqual(playhead_view_origin(120, 400, 2000), 0.0)
        self.assertEqual(playhead_view_origin(200, 400, 2000), 0.0)
        self.assertAlmostEqual(playhead_view_origin(260, 400, 2000), 60.0)
        self.assertAlmostEqual(playhead_view_origin(1900, 400, 2000), 1600.0)

    def test_preview_frame_is_the_one_under_the_red_line(self) -> None:
        from silva.gui.video_editor_popup import frame_index_for_time, filmstrip_index, preview_matches_playhead

        self.assertEqual(frame_index_for_time(2.0, 30), 60)
        self.assertEqual(frame_index_for_time(6.5, 30), 195)
        self.assertTrue(preview_matches_playhead(2.0, 2.02, 30))
        self.assertFalse(preview_matches_playhead(2.0, 2.2, 30))
        self.assertEqual(filmstrip_index(0, 0, 5.2, 10), 5)
        self.assertEqual(filmstrip_index(0, 0, 5.9, 10), 5)

    def test_compile_and_slow_preview_stay_off_the_cpu_encoder(self) -> None:
        from silva.media.video_editor_gpu import gpu_thumbnail_commands, preview_audio_command, preview_ffplay_command

        command = gpu_thumbnail_commands("ffmpeg", "clip.mp4", "t_%05d.jpg")[0]
        self.assertIn("cuda", command)
        self.assertNotIn("libx264", command)
        audio = " ".join(preview_audio_command("ffmpeg", "clip.mp4", 1.5, 4, 0.25))
        self.assertEqual(audio.count("atempo=0.500"), 2)
        self.assertIn("pipe:1", audio)
        self.assertNotIn("libx264", audio)
        played = " ".join(preview_ffplay_command("ffplay", "clip.mp4", 1.5, 4, 0.25))
        self.assertIn("-nodisp", played)
        self.assertEqual(played.count("atempo=0.500"), 2)
        self.assertNotIn("pipe:1", played)

    def test_drop_target_registers_on_the_window(self) -> None:
        try:
            import tkinter as tk
        except Exception as exc:
            self.skipTest(str(exc))
        from silva.gui.video_editor_popup import (
            _DropRegistration,
            _prepare_drop_target,
            _register_widget_drop,
            _revoke_drop_registration,
        )

        root = tk.Tk()
        root.withdraw()
        try:
            frame = tk.Frame(root, width=20, height=20)
            frame.pack()
            root.update_idletasks()
            registration = _DropRegistration()
            self.assertTrue(_prepare_drop_target(registration, lambda paths, point: None))
            _register_widget_drop(registration, root)
            _register_widget_drop(registration, frame)
            self.assertGreaterEqual(len(registration.hwnds), 2)
            _revoke_drop_registration(registration)
            self.assertEqual(len(registration.hwnds), 0)
        finally:
            root.destroy()


class VideoEditorCompileTests(unittest.TestCase):
    def test_ffmpeg_time_becomes_a_fraction(self) -> None:
        from silva.media.video_editor_gpu import progress_from_ffmpeg_line

        self.assertAlmostEqual(progress_from_ffmpeg_line("frame=12 fps=30 time=00:00:01.00 bitrate=1k", 2.0), 0.5)
        self.assertAlmostEqual(progress_from_ffmpeg_line("time=00:00:02.50", 2.0), 1.0)
        self.assertIsNone(progress_from_ffmpeg_line("configuration: --enable-nvenc", 2.0))
        self.assertIsNone(progress_from_ffmpeg_line("time=00:00:01.00", 0))

    def test_compile_builds_a_filmstrip(self) -> None:
        program = find_ffmpeg()
        if not program:
            self.skipTest("ffmpeg is not installed")
        from silva.media.video_editor_gpu import compile_video

        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "drop.mp4"
            import subprocess

            made = subprocess.run(
                [
                    program,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=red:s=320x180:r=30:d=2",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    str(source),
                ],
                capture_output=True,
                text=True,
            )
            if made.returncode != 0:
                self.skipTest(made.stderr[-300:])
            seen: list[float] = []
            result = compile_video(str(source), on_progress=seen.append)
            self.assertGreaterEqual(len(result["frames"]), 2)
            self.assertGreater(result["info"]["duration"], 1.5)
            self.assertTrue(seen)
            self.assertEqual(seen[-1], 1.0)


class VideoEditorRenderTests(unittest.TestCase):
    def test_ffmpeg_renders_a_cut(self) -> None:
        program = find_ffmpeg()
        if not program:
            self.skipTest("ffmpeg is not installed")
        from silva.media.video_editor_gpu import probe_media, render_project

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source.mp4"
            output = root / "cut.mp4"
            import subprocess

            made = subprocess.run(
                [
                    program,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=blue:s=320x180:r=30:d=2",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:duration=2",
                    "-shortest",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    str(source),
                ],
                capture_output=True,
                text=True,
            )
            if made.returncode != 0:
                self.skipTest(made.stderr[-300:])
            info = probe_media(str(source))
            project = new_project()
            add_video(project, str(source), float(info["duration"]), has_audio=bool(info["has_audio"]), fps=30)
            project.playhead = 0.5
            set_marks(project, 0.5, 1.0)
            self.assertTrue(delete_between(project))
            result = render_project(
                project,
                str(output),
                encoder={"codec": "libx264", "label": "CPU x264", "args": ["-preset", "ultrafast", "-crf", "28"], "gpu": False},
            )
            self.assertTrue(output.exists())
            self.assertEqual(result["encoder"], "CPU x264")
            rendered = probe_media(str(output))
            self.assertGreater(rendered["duration"], 1.2)
            self.assertLess(rendered["duration"], 1.8)


if __name__ == "__main__":
    unittest.main()
