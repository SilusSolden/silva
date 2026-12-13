"""Hex-field preview for the system panel."""

from __future__ import annotations

import tkinter as tk
import unittest
from tkinter import ttk

from silva.gui.hex_features import layout_hex_rows
from silva.gui.hex_hud_preview import (
    FIELD_IMAGE,
    glare_direction,
    node_labels,
    point_hits_node,
    readout_lines,
    section_badge,
    section_short_name,
    system_point,
)


class HexLayoutTests(unittest.TestCase):
    def test_hexes_run_left_to_right_then_wrap(self) -> None:
        slots = layout_hex_rows(10, 1100, 720, top=70, bottom=50)
        self.assertEqual(len(slots), 10)
        self.assertLess(slots[0][0], slots[1][0])
        self.assertLess(slots[0][1], slots[6][1])
        self.assertAlmostEqual(slots[6][0], slots[0][0], delta=2)
        narrow = layout_hex_rows(8, 280, 700, top=40, bottom=40)
        rows = {round(point[1]) for point in narrow}
        self.assertGreater(len(rows), 1)

    def test_hit_test_uses_the_hex_radius(self) -> None:
        node = (0.5, 0.7, 0.04, 0.03)
        self.assertTrue(point_hits_node(0.5, 0.7, node))
        self.assertFalse(point_hits_node(0.8, 0.7, node))

    def test_section_labels_match_panel_titles(self) -> None:
        self.assertEqual(section_short_name("7. Voice Access"), "VOICE ACCESS")
        self.assertEqual(section_badge("13. Dev Branch & Votes", 0), "13")
        self.assertEqual(node_labels(["4. Requests", "4. More Features"]), ["REQ", "MORE"])
        self.assertIn("voice", " ".join(readout_lines("7. Voice Access")).lower())
        self.assertTrue(FIELD_IMAGE.exists())

    def test_panels_turn_with_the_sun(self) -> None:
        first = system_point(0, 4, 0.0, 100, 100, 50, 20)
        turned = system_point(0, 4, 1.2, 100, 100, 50, 20)
        self.assertNotEqual((round(first[0]), round(first[1])), (round(turned[0]), round(turned[1])))
        self.assertAlmostEqual(glare_direction(0.0)[0], 1.0, places=5)
        self.assertAlmostEqual(glare_direction(0.0)[1], 0.0, places=5)
        across = glare_direction(1.2)
        self.assertNotAlmostEqual(across[0], 1.0, places=2)

    def test_turning_renders_the_next_system(self) -> None:
        import numpy as np

        from silva.gui.space_scene import render_frame

        first = render_frame(280, 160, 0.0, 0.0)
        again = render_frame(280, 160, 0.0, 0.0)
        turned = render_frame(280, 160, 0.85, 0.0)
        later = render_frame(280, 160, 1.7, 1.2)
        self.assertEqual(first.size, (280, 160))
        self.assertEqual(first.tobytes(), again.tobytes())
        first_px = np.asarray(first).astype(np.int16)
        turned_px = np.asarray(turned).astype(np.int16)
        later_px = np.asarray(later).astype(np.int16)
        self.assertGreater(np.abs(first_px - turned_px).mean(), 2)
        self.assertGreater(np.abs(first_px - later_px).mean(), 2)
        for frame in (first, turned, later):
            bright = np.asarray(frame).sum(axis=2)
            y, _x = np.unravel_index(int(bright.argmax()), bright.shape)
            self.assertLess(y, 70)


class HexHudPreviewTests(unittest.TestCase):
    def test_clicking_one_panel_opens_only_its_features(self) -> None:
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("Tk display unavailable")

        from silva.gui.hex_hud_preview import HexHudPreview

        header = tk.Label(root, text="Silva System Panel")
        header.pack()
        notebook = ttk.Notebook(root)
        first = tk.Frame(notebook)
        second = tk.Frame(notebook)
        notebook.add(first, text="1. Test")
        notebook.add(second, text="2. Train")
        notebook.pack(fill="both", expand=True)
        preview = HexHudPreview(root, notebook, (header, notebook))
        try:
            root.geometry("1100x700")
            preview.enter()
            root.update_idletasks()
            root.update()
            self.assertEqual([item.title for item in preview._current_items()], ["Test", "Train"])

            preview.activate(0, animate=False)
            root.update()
            self.assertFalse(preview.opened)
            self.assertEqual(preview._path, ["Test"])
            titles = [item.title for item in preview._current_items()]
            self.assertIn("Run tests", titles)
            self.assertNotIn("Train", titles)

            preview.activate(0, animate=False)
            root.update()
            self.assertEqual(preview._path, ["Test", "Run tests"])
            self.assertFalse(preview.opened)

            preview.activate(0, animate=False)
            root.update()
            self.assertTrue(preview.opened)
            self.assertEqual(preview.hud_title.cget("text"), "ALL TESTS")
            self.assertEqual(preview._feature.title, "All tests")

            preview.back()
            root.update()
            self.assertFalse(preview.opened)
            self.assertEqual(preview._path, ["Test", "Run tests"])

            preview.back()
            preview.back()
            root.update()
            self.assertEqual([item.title for item in preview._current_items()], ["Test", "Train"])

            preview.look_around()
            self.assertTrue(preview._system_latched)
            self.assertEqual(preview._pull_target, 1.0)
            self.assertGreater(preview._angle_target, 0.5)
            held = preview._angle_target
            preview.look_around()
            self.assertGreater(preview._angle_target, held)

            preview.activate(0, animate=False)
            self.assertEqual(preview._path, ["Test"])
            self.assertEqual(preview._pull_target, 0.0)
            self.assertEqual([item.title for item in preview._current_items()][0], "Run tests")
            preview.look_around()
            self.assertEqual(preview._path, ["Test"])

            preview.back()
            root.update()
            self.assertEqual(preview._path, [])
            self.assertEqual(preview._pull_target, 1.0)
            preview.back()
            self.assertFalse(preview._system_latched)
            self.assertEqual(preview._pull_target, 0.0)

            preview.exit()
            root.update()
            self.assertFalse(preview.active)
            self.assertEqual(notebook.winfo_manager(), "pack")
            self.assertTrue(ttk.Style(root).layout("TNotebook.Tab"))
        finally:
            preview.shutdown()
            root.destroy()


class StaffHelpTests(unittest.TestCase):
    def test_help_words_open_the_chat_without_replacing_capability_questions(self) -> None:
        from types import SimpleNamespace
        from unittest.mock import patch

        from silva.commands.help_handler import handle_help_speech
        from silva.commands.live_chat_commands import wants_staff_help

        self.assertTrue(wants_staff_help("help"))
        self.assertTrue(wants_staff_help("I need help"))
        self.assertTrue(wants_staff_help("can you help me"))
        self.assertTrue(wants_staff_help("talk to a chat rep"))
        self.assertTrue(wants_staff_help("help chat"))
        self.assertFalse(wants_staff_help("how can you help"))
        self.assertFalse(wants_staff_help("what can you do"))

        spoken: list[str] = []
        assistant = SimpleNamespace(say=lambda text, **_kwargs: spoken.append(text))
        with patch("silva.commands.live_chat_commands.open_live_chat_popup") as opener:
            self.assertTrue(handle_help_speech(assistant, "help"))
        opener.assert_called_once()
        self.assertIn("chat rep", spoken[0].lower())



if __name__ == "__main__":
    unittest.main()
