"""Blur placement, spoken targets, and a rendered spot."""

import unittest

import numpy as np

from silva.media.blur_phrases import blur_requests, match_blur_speech
from silva.media.blur_redact import (
    BlurBox,
    adjust_sensitivity,
    apply_blur,
    blur_strength,
    cuda_blur_graph,
    merge_blur_spots,
    move_box,
    region_for_request,
    scale_box,
)


class BlurPlaceTests(unittest.TestCase):
    def test_a_named_part_lands_on_the_person(self):
        boxes, note = region_for_request(
            400,
            600,
            "blur his shirt",
            people=[(100, 40, 180, 500)],
        )
        self.assertIn("shirt", note)
        self.assertEqual(len(boxes), 1)
        self.assertGreater(boxes[0].y, 40)
        self.assertLess(boxes[0].y, 250)

    def test_a_missing_spot_is_a_box_she_can_move(self):
        boxes, note = region_for_request(640, 480, "blur the license plate")
        self.assertIn("Move", note)
        self.assertGreater(boxes[0].w, 8)
        moved = move_box(boxes[0], 640, 480, "left")
        self.assertLess(moved.x, boxes[0].x)
        smaller = scale_box(boxes[0], 640, 480, 0.5)
        self.assertLess(smaller.w, boxes[0].w)
        self.assertLess(smaller.h, boxes[0].h)

    def test_a_face_is_not_blurred_until_they_say_who_and_the_part(self):
        faces = [(40, 30, 80, 80), (600, 30, 80, 80)]
        boxes, note = region_for_request(800, 400, "", faces=faces)
        self.assertEqual(boxes, [])
        self.assertIn("who", note.lower())
        boxes, note = region_for_request(800, 400, "blur the face", faces=faces)
        self.assertEqual(boxes, [])
        self.assertIn("who", note.lower())
        boxes, note = region_for_request(800, 400, "blur him", faces=faces)
        self.assertEqual(boxes, [])
        self.assertIn("body part", note.lower())

    def test_a_named_private_part_is_lower_than_the_shirt(self):
        person = (100, 40, 180, 500)
        shirt, _note = region_for_request(400, 600, "blur his shirt", people=[person])
        private, note = region_for_request(400, 600, "blur his private part", people=[person])
        self.assertIn("private", note)
        self.assertGreater(private[0].y, shirt[0].y)

    def test_the_main_face_on_the_left_is_the_one_that_blurs(self):
        faces = [(40, 30, 80, 80), (600, 30, 80, 80)]
        boxes, _note = region_for_request(800, 400, "blur the face on the left", faces=faces)
        self.assertEqual(len(boxes), 1)
        self.assertLess(boxes[0].x, 200)
        boxes, note = region_for_request(800, 400, "blur his face", faces=faces)
        self.assertEqual(boxes, [])
        self.assertIn("left or the right", note)

    def test_blur_changes_the_spot(self):
        image = np.zeros((80, 80, 3), dtype=np.uint8)
        image[40, 40] = (255, 255, 255)
        blurred = apply_blur(image, [BlurBox(30, 30, 20, 20, "face")])
        self.assertGreater(int(blurred[40, 41].sum()), 0)

    def test_speech_opens_places_moves_and_renders(self):
        self.assertEqual(match_blur_speech("open the blur tool").action, "open")
        self.assertEqual(match_blur_speech("blur his shirt").action, "target")
        self.assertEqual(match_blur_speech("blur his shirt").text, "shirt")
        self.assertEqual(match_blur_speech("move the blur left").action, "move")
        self.assertEqual(match_blur_speech("shrink the blur").action, "shrink")
        self.assertEqual(match_blur_speech("render the blur").action, "render")
        self.assertEqual(match_blur_speech("save the blur").action, "save")
        self.assertEqual(match_blur_speech("download the blur").action, "download")
        self.assertIsNone(match_blur_speech("save this link"))
        self.assertIsNone(match_blur_speech("open the save this link"))
        self.assertIsNone(match_blur_speech("render this"))
        self.assertEqual(match_blur_speech("increase the blur sensitivity").action, "sensitivity_up")
        self.assertEqual(match_blur_speech("decrease the sensitivity").action, "sensitivity_down")
        self.assertEqual(match_blur_speech("add another blur on her face").action, "add")
        self.assertEqual(match_blur_speech("add another blur on her face").text, "her face")
        self.assertEqual(
            blur_requests("blur his face and his shirt"),
            ["blur his face", "blur his shirt"],
        )
        self.assertEqual(adjust_sensitivity(5, "up"), 6)
        self.assertEqual(adjust_sensitivity(10, "up"), 11)
        self.assertEqual(adjust_sensitivity(20, "up"), 20)
        self.assertEqual(adjust_sensitivity(1, "down"), 1)
        self.assertGreater(blur_strength(20), blur_strength(5))
        graph, label = cuda_blur_graph([BlurBox(10, 20, 30, 40, "face")], 200, 100, blur_strength(20))
        self.assertIn("bilateral_cuda", graph)
        self.assertNotIn("gblur", graph)
        self.assertEqual(label, "[out]")
        first = region_for_request(400, 600, "blur his shirt", people=[(100, 40, 180, 500)])[0]
        second = region_for_request(400, 600, "blur his private part", people=[(100, 40, 180, 500)])[0]
        both = merge_blur_spots(first, second)
        self.assertEqual(len(both), 2)
        self.assertIsNone(match_blur_speech("what is a blur"))
