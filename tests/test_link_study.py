"""Saved links can be described, opened, and filed as a DIY guide."""

from __future__ import annotations

import inspect
import tempfile
import unittest
from pathlib import Path

from silva.commands.link_box import comment_on, follows_saved_record
from silva.commands.link_study import (
    is_open_saved_phrase,
    is_saved_detail_ask,
    study_saved_link,
)


class LinkStudyTests(unittest.TestCase):
    def test_link_box_does_not_open_a_browser_itself(self):
        import silva.commands.link_box as link_box

        self.assertNotIn("webbrowser", inspect.getsource(link_box))

    def test_describe_and_open_phrases(self):
        self.assertTrue(is_saved_detail_ask("describe it"))
        self.assertTrue(is_saved_detail_ask("what are the parts"))
        self.assertFalse(is_saved_detail_ask("what is the weather"))
        self.assertTrue(is_open_saved_phrase("play that video"))
        self.assertTrue(is_open_saved_phrase("open the diy folder"))
        self.assertFalse(is_open_saved_phrase("open a text box"))
        self.assertFalse(is_open_saved_phrase("open the link box"))
        saved = {"title": "How to wire a breaker panel", "kind": "video", "about": "breaker and wire"}
        self.assertTrue(follows_saved_record("describe it", saved))
        self.assertFalse(follows_saved_record("what is the weather", saved))

    def test_electrical_how_to_is_filed_with_parts_and_steps(self):
        looked = []

        def skim(query):
            looked.append(query)

            class Result:
                full = "A breaker panel feeds the branch circuits in a house."

            return Result()

        stored = []

        def store(title, body, category=""):
            stored.append((title, category, body))

        record = {
            "title": "How to wire a breaker panel",
            "url": "https://example.com/wire-a-panel",
            "kind": "video",
            "about": (
                "You will need 12 gauge wire, a 20 amp breaker, and an outlet box. "
                "First shut off the breaker. Then strip the wire. Now land it on the outlet."
            ),
        }
        with tempfile.TemporaryDirectory() as tmp:
            spoken = study_saved_link(
                record,
                root=Path(tmp),
                skim=skim,
                store=store,
                fetch_images=False,
                fetch_video=False,
            )
            self.assertTrue(looked)
            self.assertIn("DIY folder", spoken)
            self.assertIn("looked it up", spoken)
            guide = Path(record["diy"]) / "guide.txt"
            text = guide.read_text(encoding="utf-8")
            self.assertIn("12 gauge wire", text)
            self.assertIn("20 amp breaker", text)
            self.assertIn("outlet box", text)
            self.assertIn("shut off the breaker", text)
            self.assertIn("strip the wire", text)
            self.assertIn("branch circuits", text)
            self.assertIn("how-to on the electrical work", record["description"])
        self.assertEqual(stored[0][1], "diy")
        spoken_back = comment_on(record, "describe it")
        self.assertIn("how-to", spoken_back)
        parts = comment_on(record, "what are the parts")
        self.assertIn("wire", parts)
        steps = comment_on(record, "how do I make it")
        self.assertIn("strip the wire", steps)

    def test_plain_video_is_described_without_a_diy_folder(self):
        record = {
            "title": "A talk about cats",
            "url": "https://example.com/cats",
            "kind": "video",
            "about": "The first point is iron. The second point is coal.",
        }
        with tempfile.TemporaryDirectory() as tmp:
            spoken = study_saved_link(
                record,
                root=Path(tmp),
                skim=lambda query: None,
                store=lambda *args, **kwargs: None,
                fetch_images=False,
                fetch_video=False,
            )
        self.assertEqual(spoken, "")
        self.assertEqual(record["diy"], "")
        self.assertFalse(record["craft"])
        self.assertIn("a video", record["description"])
        note = comment_on(record, "what did you think")
        self.assertIn("A talk about cats", note)
        self.assertIn("iron", note)

    def test_what_to_get_names_the_video_parts(self):
        from silva.commands.link_study import is_show_items, is_video_needs_ask, needed_reply

        ask = "can you tell me what to get or what do i need to get in the video"
        later = "tell me what is needed to complete the video or get all the objects thats in the video"

        self.assertTrue(is_video_needs_ask(ask))
        self.assertTrue(is_video_needs_ask(later))
        self.assertTrue(is_show_items("show me the items"))
        self.assertTrue(is_show_items("show the checklist"))
        self.assertFalse(is_show_items("what is the weather"))
        record = {
            "title": "Every Type of Battery Explained in 9 Minutes",
            "about": "You will need lithium cells and a holder.",
            "parts": ["lithium cells", "a holder"],
        }
        spoken = needed_reply(record, watch=False)
        self.assertIn("lithium cells", spoken)
        self.assertIn("Checklist for", spoken)
        self.assertNotIn("is about this", spoken)
        self.assertNotIn("The video names these", spoken)
        self.assertIn("lithium cells", comment_on(record, later))
        sponsor = {
            "title": "Make Your Own Generator - Homemade Alternator",
            "about": "Get a free trial of Altium Designer. Subscribe for coupons. https://example.com",
            "parts": [],
        }
        self.assertEqual(
            needed_reply(sponsor, watch=False),
            "I watched the video, but it never named what to get.",
        )
        listed_in_description = (
            "Get a free trial of Altium. https://example.com\n"
            "Chapters:\n"
            "0:00 Lithium-ion\n"
            "1:27 Alkaline\n"
            "2:25 Lead-acid\n"
        )
        from_description = needed_reply(
            {"title": "Batteries", "about": listed_in_description, "parts": []},
            watch=False,
        )
        self.assertIn("Lithium-ion", from_description)
        self.assertIn("Alkaline", from_description)
        self.assertIn("Lead-acid", from_description)
        self.assertNotIn("Altium", from_description)
        self.assertNotIn("never named", from_description)
        named = needed_reply(
            {"title": "Homemade Alternator", "parts": []},
            captions="The rotor uses copper wire and two magnets.",
            watch=False,
        )
        self.assertIn("copper wire", named)
        self.assertIn("magnets", named)
        self.assertNotIn("never named", named)
        from silva.commands.link_frames import items_from_frames, labels_above_background

        scores = {
            "a plain empty background": 15.4,
            "3d printed parts": 27.0,
            "magnets": 25.2,
            "copper wire": 22.5,
            "bearing": 21.2,
        }
        kept = labels_above_background(scores, 15.4)
        self.assertEqual(kept[:3], ["3d printed parts", "magnets", "copper wire"])
        self.assertNotIn("bearing", kept)

        def see(frame):
            if frame in {1, 2}:
                return ["magnets", "copper wire"]
            if frame == 3:
                return ["cup"]
            return []

        seen = items_from_frames([1, 2, 3, 4], see)
        self.assertEqual(seen, ["copper wire", "magnets"])
        shown = needed_reply(
            {"title": "Homemade Alternator", "parts": [], "about": ""},
            captions="",
            watch=False,
            frames=[1, 2, 3, 4],
            see=see,
        )
        self.assertIn("magnets", shown)
        self.assertIn("copper wire", shown)
        self.assertNotIn("cup", shown)
        self.assertNotIn("never named", shown)
        captions = "Today we build it. You will need copper wire, magnets, and a bearing. Then we spin it."
        listed = needed_reply(
            {"title": "Homemade Alternator", "speech_language": "tr", "parts": []},
            captions=captions,
            translate=lambda text, target, source: text,
            watch=False,
        )
        self.assertIn("copper wire", listed)
        self.assertIn("magnets", listed)
        self.assertIn("bearing", listed)
        self.assertNotIn("Altium", listed)
        reminded = needed_reply(
            {"title": "Homemade Alternator", "checklist": ["copper wire", "magnets"]},
            watch=False,
        )
        self.assertIn("1 copper wire", reminded)
        self.assertIn("2 magnets", reminded)

    def test_item_notes_and_assembly_follow_the_ask(self):
        from silva.commands.link_frames import note_for_item, scenes_from_frames
        from silva.commands.link_study import (
            assembly_from_text,
            build_assembly,
            is_assemble_ask,
            is_video_needs_ask,
            item_line,
        )
        from silva.gui.checklist_popup import _body

        ask = "what do I need to get and how do I assemble it the way it shows in the video"
        self.assertTrue(is_video_needs_ask(ask))
        self.assertTrue(is_assemble_ask(ask))
        self.assertTrue(is_assemble_ask("how to put it together"))
        self.assertFalse(is_assemble_ask("show me the items"))
        self.assertFalse(is_assemble_ask("place an assembler"))
        self.assertFalse(is_assemble_ask("how to make pancakes"))
        self.assertIn("ball bearing", note_for_item("bearing").lower())
        self.assertIn("copper wire", item_line("copper wire").lower())
        self.assertIn("coil", item_line("copper wire").lower())
        spoken = assembly_from_text(
            "First press the magnets into the housing. "
            "Get a free trial of Altium at https://example.com. "
            "Then seat the bearing."
        )
        self.assertEqual(len(spoken), 2)
        self.assertIn("magnets", spoken[0])
        self.assertIn("bearing", spoken[1])
        self.assertNotIn("Altium", " ".join(spoken))

        def see(frame):
            if frame in {1, 2}:
                return ["bearing"]
            if frame in {3, 4}:
                return ["calipers"]
            return ["cup"]

        scenes = scenes_from_frames([1, 2, 3, 4, 5], see)
        self.assertEqual(
            scenes,
            ["First the video shows the bearing.", "Then the video shows the calipers."],
        )
        built = build_assembly(
            {"title": "Homemade Alternator", "about": "Get a free trial of Altium. https://example.com"},
            captions="First press the magnets into the housing. Then seat the bearing.",
            watch=False,
        )
        self.assertIn("magnets", built[0])
        self.assertNotIn("Altium", " ".join(built))
        visual = build_assembly(
            {"title": "Homemade Alternator", "about": "", "parts": []},
            captions="",
            watch=False,
            frames=[1, 2, 3, 4, 5],
            see=see,
        )
        self.assertIn("bearing", visual[0])
        self.assertIn("calipers", visual[1])
        shown = _body(
            [item_line("bearing"), item_line("copper wire")],
            visual,
        )
        self.assertIn("Items", shown)
        self.assertIn("How to assemble it", shown)
        self.assertIn("ball bearing", shown)
        self.assertNotIn("cup", shown)


if __name__ == "__main__":
    unittest.main()
