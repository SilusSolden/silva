"""Live webcam vision behavior checks."""

from __future__ import annotations

import unittest
from unittest.mock import patch

import numpy as np


class LiveVisionTests(unittest.TestCase):
    def test_yolo_model_download_does_not_write_a_path_to_ultralytics_settings(self):
        import inspect

        from silva.media import live_vision

        source = inspect.getsource(live_vision._pose_model)
        self.assertIn("attempt_download_asset", source)
        self.assertNotIn('SETTINGS["weights_dir"]', source)

    def test_live_vision_uses_safe_opencv_arguments_and_gpu_limit(self):
        import inspect

        from silva.media import live_vision

        source = inspect.getsource(live_vision._person_boxes)
        self.assertNotIn("finalThreshold", source)
        loop = inspect.getsource(live_vision.LiveVisionController._loop)
        self.assertIn("live_vision_max_fps", loop)
        self.assertIn("model.to(\"cuda\")", inspect.getsource(live_vision._pose_model))

    def test_yolo_empty_pose_result_is_ignored(self):
        from types import SimpleNamespace

        import torch

        from silva.media.live_vision import _yolo_keypoints

        empty = SimpleNamespace(
            keypoints=SimpleNamespace(
                xy=torch.empty((0, 17, 2)),
                conf=torch.empty((0, 17)),
            )
        )
        self.assertEqual(_yolo_keypoints(SimpleNamespace(predict=lambda *_args, **_kwargs: [empty]), np.zeros((32, 32, 3), dtype=np.uint8), offset_x=0, offset_y=0), {})

    def test_camera_app_is_custom_silva_window_without_windows_camera_app(self):
        import inspect

        from silva.media import live_vision

        source = inspect.getsource(live_vision.LiveVisionController._loop)
        self.assertIn("live_vision_camera_app_enabled", source)
        self.assertIn("open_camera", source)
        self.assertIn("_show_camera_app", source)
        self.assertIn("_push_camera_app_frame", source)
        self.assertNotIn("open_default_camera_app", source)
        self.assertNotIn("capture_screen", source)
        self.assertFalse(hasattr(live_vision, "_camera_app_frame"))

    def test_show_camera_app_uses_silva_gui_not_windows_uwp_window(self):
        import inspect

        from silva.media import live_vision

        source = inspect.getsource(live_vision._show_camera_app)
        self.assertIn("silva.gui.camera_app", source)
        self.assertNotIn("ApplicationFrameWindow", source)

    def test_custom_camera_app_supports_extensible_features_and_pose_overlay(self):
        from silva.gui import camera_app

        seen = []
        custom = camera_app.CameraFeature(
            feature_id="test_custom_tint",
            label="Tint",
            kind="toggle",
            enabled=True,
            on_frame=lambda frame, _ctx: seen.append(frame.shape) or frame,
            order=999,
        )
        camera_app.register_camera_feature(custom)
        try:
            ids = [item.feature_id for item in camera_app.list_camera_features()]
            self.assertIn("pose_overlay", ids)
            self.assertIn("grid", ids)
            self.assertIn("test_custom_tint", ids)

            frame = np.zeros((120, 160, 3), dtype=np.uint8)
            rendered = camera_app.draw_pose_overlay(
                frame,
                [
                    {
                        "bbox": [20, 10, 60, 90],
                        "confidence": 0.91,
                        "keypoints": {
                            "left_shoulder": {"x": 35, "y": 30, "confidence": 0.9},
                            "right_shoulder": {"x": 65, "y": 30, "confidence": 0.9},
                            "torso": {"x": 50, "y": 55, "confidence": 0.9},
                        },
                    }
                ],
                mirror=False,
            )
            self.assertEqual(rendered.shape, frame.shape)
            self.assertGreater(int(rendered.sum()), 0)
            self.assertEqual(seen, [])
        finally:
            camera_app.unregister_camera_feature("test_custom_tint")

    def test_custom_camera_app_speech_commands_route_cleanly(self):
        from silva.commands.measurement_phrases import (
            match_live_vision_speech,
            match_measurement_speech,
        )

        self.assertEqual(match_live_vision_speech("open the camera"), "open_camera")
        self.assertEqual(match_live_vision_speech("open silva camera"), "open_camera")
        self.assertEqual(match_live_vision_speech("open the camera app"), "open_camera")
        self.assertEqual(match_live_vision_speech("close the camera"), "close_camera")
        self.assertEqual(match_live_vision_speech("start camera test"), "")
        self.assertEqual(match_measurement_speech("retake the picture").action, "camera_app")

    def test_camera_app_yolo_filters_ui_false_positives(self):
        import inspect

        from silva.media import live_vision

        source = inspect.getsource(live_vision._yolo_observations)
        self.assertIn("torso_conf", source)
        self.assertIn("confidence < 0.35", source)
        self.assertIn("torso_conf < 0.5", source)

    def test_yolo_detect_people_skips_hog_and_uses_same_model_boxes_and_keypoints(self):
        from types import SimpleNamespace

        import torch

        from silva.media import live_vision

        kp_xy = torch.zeros((1, 17, 2))
        kp_xy[0, 5] = torch.tensor([120.0, 200.0])
        kp_xy[0, 6] = torch.tensor([180.0, 200.0])
        kp_xy[0, 11] = torch.tensor([130.0, 320.0])
        kp_xy[0, 12] = torch.tensor([170.0, 320.0])
        kp_conf = torch.full((1, 17), 0.9)
        fake_result = SimpleNamespace(
            boxes=SimpleNamespace(
                xyxy=torch.tensor([[100.0, 150.0, 220.0, 400.0]]),
                conf=torch.tensor([0.92]),
            ),
            keypoints=SimpleNamespace(xy=kp_xy, conf=kp_conf),
        )
        model = SimpleNamespace(predict=lambda *_args, **_kwargs: [fake_result])
        frame = np.zeros((480, 640, 3), dtype=np.uint8)

        with patch("silva.media.live_vision._person_boxes", side_effect=AssertionError("HOG must not run")):
            observations = live_vision.detect_people(frame, ("yolo", model))

        self.assertEqual(len(observations), 1)
        self.assertEqual(observations[0].bbox, (100, 150, 120, 250))
        self.assertAlmostEqual(observations[0].confidence, 0.92, places=2)
        self.assertIn("torso", observations[0].keypoints)
        self.assertGreaterEqual(observations[0].keypoints["torso"]["confidence"], 0.5)

    def test_loop_loads_pose_model_even_when_mediapipe_is_disabled(self):
        import inspect

        from silva.media import live_vision

        loop = inspect.getsource(live_vision.LiveVisionController._loop)
        self.assertIn("self._pose = _pose_model()", loop)
        self.assertNotIn(
            'if bool(config.get("live_vision_mediapipe_enabled", True)):\n            self._pose = _pose_model()',
            loop,
        )

    def test_live_vision_settings_are_saved_for_the_current_system(self):
        from silva.media import live_vision

        config = {
            "camera_index": 0,
            "live_vision_camera_app_enabled": True,
            "live_vision_max_fps": 8,
            "live_vision_mediapipe_enabled": True,
            "live_vision_tts_enabled": True,
        }
        with patch("silva.media.live_vision.load_config", return_value=config), patch(
            "silva.media.live_vision.save_config"
        ) as save:
            live_vision._remember_live_vision_settings()

        saved = save.call_args.args[0]
        self.assertTrue(saved["live_vision_camera_app_enabled"])
        self.assertEqual(saved["live_vision_max_fps"], 8)
        self.assertEqual(saved["live_vision_camera_index"], 0)

    def test_live_vision_status_reads_the_saved_controller_state(self):
        import tempfile
        from pathlib import Path

        from silva.media import live_vision

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            path.write_text(
                '{"running": true, "source": "camera_app", "person_count": 1}',
                encoding="utf-8",
            )
            with patch.object(live_vision, "_controller", None), patch.object(
                live_vision, "STATE_FILE", path
            ):
                state = live_vision.live_vision_status()

        self.assertTrue(state["running"])
        self.assertEqual(state["source"], "camera_app")
        self.assertEqual(state["person_count"], 1)

    def test_live_vision_phrases_are_separate_actions(self):
        from silva.commands.measurement_phrases import match_live_vision_speech

        self.assertEqual(match_live_vision_speech("start live vision"), "start")
        self.assertEqual(match_live_vision_speech("stop body tracking"), "stop")
        self.assertEqual(match_live_vision_speech("what is live vision seeing"), "status")
        self.assertEqual(match_live_vision_speech("can you see anybody right now"), "status")
        self.assertEqual(match_live_vision_speech("who do you see on the vibe vision"), "status")
        self.assertEqual(match_live_vision_speech("what is my vision seeing"), "status")
        self.assertEqual(match_live_vision_speech("what is the weather"), "")

    def test_pose_state_and_status_include_upper_and_lower_body(self):
        from silva.media.live_vision import PersonObservation, detection_state, status_for

        keypoints = {
            "left_shoulder": {"confidence": 0.9},
            "right_shoulder": {"confidence": 0.9},
            "left_hand": {"confidence": 0.9},
            "right_hand": {"confidence": 0.9},
            "torso": {"confidence": 0.9},
            "left_knee": {"confidence": 0.9},
            "right_knee": {"confidence": 0.9},
            "left_ankle": {"confidence": 0.9},
            "right_ankle": {"confidence": 0.9},
        }
        person = PersonObservation((10, 10, 100, 200), 0.88, keypoints)
        self.assertIn("shoulders", detection_state([person]))
        self.assertIn("lower_body", detection_state([person]))
        status = status_for([person])
        self.assertIn("one person", status)
        self.assertIn("lower body", status)

    def test_ollama_request_uses_system_prompt_and_frame(self):
        from silva.media.live_vision import summarize_frame

        frame = np.zeros((48, 64, 3), dtype=np.uint8)
        response = type(
            "Response",
            (),
            {
                "raise_for_status": lambda self: None,
                "json": lambda self: {
                    "message": {"content": "One person is standing. They are waving."}
                },
            },
        )()
        with patch("silva.media.live_vision.requests.post", return_value=response) as post:
            summary = summarize_frame(frame, model="llava", ollama_url="http://localhost:11434")

        self.assertEqual(summary, "One person is standing.")
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["model"], "llava")
        self.assertEqual(payload["messages"][0]["role"], "system")
        self.assertIn("objective", payload["messages"][0]["content"])
        self.assertTrue(payload["messages"][1]["images"][0])


if __name__ == "__main__":
    unittest.main()
