"""Live update permission, feeling replies, and saved placement corrections."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class LiveFeatureTests(unittest.TestCase):
    def test_owner_can_update_and_staff_need_permission(self) -> None:
        from silva.dev.update_permissions import can_apply_update

        owner = {"id": "kevin", "role": "owner", "tier": 5}
        rep = {"id": "rep", "role": "chat rep", "tier": 2}
        admin = {"id": "sam", "role": "admin", "tier": 4}
        with patch("silva.dev.update_permissions.is_owner", side_effect=lambda user: user.get("role") == "owner"):
            self.assertTrue(can_apply_update(owner))
            with patch("silva.users.admin_access.is_capability_enabled", return_value=False):
                self.assertFalse(can_apply_update(rep))
                self.assertFalse(can_apply_update(admin))
            with patch("silva.users.admin_access.is_capability_enabled", return_value=True):
                self.assertTrue(can_apply_update(rep))
                self.assertTrue(can_apply_update(admin))

    def test_feeling_and_saved_placement(self) -> None:
        from silva.commands.live_features import dispatch_live_features, feeling_reply
        from silva.commands.live_fixes import match_open_phrase, placements, set_store_path

        self.assertIn("calm", feeling_reply("how do you feel").lower())
        self.assertIsNone(feeling_reply("how do you feel about the bus"))
        spoken: list[str] = []

        class Assistant:
            def say(self, text: str, interruptible: bool = False) -> None:
                del interruptible
                spoken.append(text)

            def _user_id(self) -> str:
                return "kevin"

        with tempfile.TemporaryDirectory() as raw, patch(
            "silva.gui.monitors.save_weather_popup_place", return_value=["primary"]
        ):
            set_store_path(Path(raw) / "fixes.json")
            assistant = Assistant()
            self.assertTrue(dispatch_live_features(assistant, "the weather popup goes on the main monitor"))
            self.assertEqual(placements()[0]["where"], "the main monitor")
            self.assertTrue(
                dispatch_live_features(
                    assistant,
                    "when I say open the blur tool it opens the blur tool",
                )
            )
            found = match_open_phrase("open the blur tool")
            self.assertIsNotNone(found)
            self.assertIn("blur", str(found.get("what")).lower())
            self.assertTrue(any("Saved" in line for line in spoken))


class RenderSpeechTests(unittest.TestCase):
    def test_only_explicit_render_lines_are_added(self) -> None:
        from silva.commands.live_features import (
            classify_render_speech,
            clear_render_topic,
            dispatch_live_features,
            set_render_inbox_path,
            set_render_topic_path,
            touch_render_topic,
        )

        spoken: list[str] = []

        class Assistant:
            def say(self, text: str, interruptible: bool = False) -> None:
                del interruptible
                spoken.append(text)

            def _user_id(self) -> str:
                return "kevin"

        with tempfile.TemporaryDirectory() as raw:
            folder = Path(raw)
            set_render_topic_path(folder / "topic.json")
            set_render_inbox_path(folder / "inbox.js")
            clear_render_topic()
            self.assertIsNone(classify_render_speech("render me a house"))
            self.assertIsNone(classify_render_speech("how are you"))
            self.assertIsNone(classify_render_speech("what's the weather"))
            self.assertIsNone(classify_render_speech("render the blur"))
            self.assertIsNone(classify_render_speech("add a door"))
            self.assertEqual(classify_render_speech("add a door to the render"), ("add", "a door"))
            self.assertEqual(classify_render_speech("render in this a window"), ("add", "a window"))
            self.assertEqual(classify_render_speech("render this a window"), ("add", "a window"))
            self.assertIsNone(classify_render_speech("render this video"))
            self.assertEqual(classify_render_speech("add this to the render"), ("ask", ""))
            self.assertEqual(classify_render_speech("let's work on the render"), ("topic", ""))
            self.assertEqual(classify_render_speech("use the wall tool"), ("tool", "wall"))
            self.assertEqual(classify_render_speech("move the desk", on_topic=True), ("tool", "move"))
            self.assertIsNone(classify_render_speech("move the desk"))
            touch_render_topic("kevin")
            self.assertEqual(
                classify_render_speech("add a window", on_topic=True),
                ("add", "a window"),
            )
            self.assertIsNone(classify_render_speech("I think the door looks weird", on_topic=True))
            self.assertIsNone(classify_render_speech("what's the weather", on_topic=True))
            self.assertEqual(classify_render_speech("done with the render", on_topic=True), ("leave", ""))
            with patch("render3d.view.open_view", return_value="view"):
                assistant = Assistant()
                self.assertFalse(dispatch_live_features(assistant, "render me a house"))
                self.assertTrue(dispatch_live_features(assistant, "add a door to the render"))
            inbox = (folder / "inbox.js").read_text(encoding="utf-8")
            self.assertIn("a door", inbox)
            self.assertIn('"action": "add"', inbox)
            self.assertTrue(any("Added a door" in line for line in spoken))
            clear_render_topic()


class GeologyTests(unittest.TestCase):
    def test_chunks_stay_float32_and_pause_over_the_limit(self) -> None:
        from render3d.geology_engine import RAM_LIMIT_BYTES, GeologyVolume, as_points, downsample

        dense = np_grid()
        small = downsample(dense, 2.0)
        self.assertEqual(small.dtype, __import__("numpy").float32)
        self.assertLess(small.shape[0], dense.shape[0])
        from render3d.structure_builder import default_scene

        scene = default_scene()
        kinds = {item["kind"] for item in scene["structures"]}
        self.assertTrue({"footing", "wall", "floor", "fixture"} <= kinds)
        self.assertEqual(scene["sqft"], 100)
        self.assertEqual(scene["width_ft"], 10)
        self.assertEqual(scene["depth_ft"], 10)
        names = " ".join(item["name"] for item in scene["structures"])
        for word in ("kitchen", "living", "office", "bedroom", "bathroom", "metal door", "slide door", "shower"):
            self.assertIn(word, names)
        self.assertNotIn("sofa", names)
        self.assertNotIn("tub", names)
        self.assertEqual(len(scene["structures"][0]["positions"]), 24)
        detailed = [item for item in scene["structures"] if item["kind"] in {"wall", "floor", "fixture"}]
        self.assertGreaterEqual(len(detailed), 8)
        for item in detailed:
            self.assertGreaterEqual(len(item["parts"]), 2)
            self.assertEqual(len(item["parts"][0]["positions"]), 24)
        self.assertEqual({layer["name"] for layer in scene["layers"]}, {"topsoil", "clay", "water", "bedrock"})
        cast = as_points(__import__("numpy").ones((4, 3), dtype=__import__("numpy").float64))
        self.assertEqual(cast.dtype, __import__("numpy").float32)

        volume = GeologyVolume()
        near = __import__("numpy").array([[1, 2, 3], [1.2, 2.2, 3.2]], dtype=__import__("numpy").float32)
        far = __import__("numpy").array([[100, 0, 0]], dtype=__import__("numpy").float32)
        status = volume.add_points(__import__("numpy").vstack((near, far)), layer="clay", voxel=0.5)
        self.assertFalse(status["paused"])
        self.assertGreaterEqual(status["chunks"], 2)
        held = volume.slice_chunk(0, 0, 0, "clay")
        self.assertEqual(held.dtype, __import__("numpy").float32)

        blocked = volume.add_points(near, ram_used=RAM_LIMIT_BYTES + 1)
        self.assertTrue(blocked["paused"])
        self.assertIn("Paused", blocked["warning"])


def np_grid():
    import numpy as np

    axis = np.linspace(0, 4, 12, dtype=np.float32)
    xx, yy, zz = np.meshgrid(axis, axis, axis, indexing="ij")
    return np.stack((xx, yy, zz), axis=-1).reshape(-1, 3)


if __name__ == "__main__":
    unittest.main()
