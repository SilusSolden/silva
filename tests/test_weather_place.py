"""Weather card placement and staying quiet while asleep."""

import unittest

from silva.gui.monitors import (
    Monitor,
    geometry_on_monitor,
    match_weather_place_speech,
    remember_weather_popup,
    resolve_weather_popup_monitors,
    weather_popup_monitors,
)
from silva.wake_context import line_without_wake_word


class WeatherPlaceTests(unittest.TestCase):
    def setUp(self):
        self.main = Monitor(0, 0, 1920, 1080, True)
        self.second = Monitor(1920, 0, 3840, 1032, False)

    def test_default_place_is_the_main_monitor_top_right(self):
        screens = weather_popup_monitors([self.main, self.second], "primary")
        self.assertEqual(screens, [self.main])
        self.assertEqual(
            geometry_on_monitor(460, 200, anchor="ne", margin=24, monitor=screens[0]),
            "460x200+1436+24",
        )

    def test_multicast_shows_the_popup_on_the_chosen_monitor(self):
        screens = weather_popup_monitors([self.main, self.second], "popup")
        self.assertEqual(screens, [self.main])
        self.assertEqual(weather_popup_monitors([self.main, self.second], "all"), [self.main])

    def test_speech_picks_main_second_or_a_later_screen(self):
        self.assertEqual(match_weather_place_speech("multicast the weather"), "popup")
        self.assertIsNone(match_weather_place_speech("multicast the screens"))
        self.assertEqual(match_weather_place_speech("show the weather on the main monitor"), "add:primary")
        self.assertEqual(match_weather_place_speech("put the weather on the second monitor"), "add:second")
        self.assertEqual(match_weather_place_speech("move the weather to the second monitor"), "move:second")
        self.assertEqual(
            match_weather_place_speech("hook the weather to the touch screen"),
            "add:node:touch screen",
        )
        self.assertEqual(
            match_weather_place_speech("hook the weather to the lab pc"),
            "add:remote:lab pc",
        )

    def test_saved_popups_stay_and_another_can_be_added(self):
        saved = remember_weather_popup([{"place": "primary"}], "second", monitor=self.second)
        self.assertEqual([item["place"] for item in saved], ["primary", "second"])
        screens = resolve_weather_popup_monitors([self.main, self.second], saved)
        self.assertEqual(screens, [self.main, self.second])
        moved = remember_weather_popup(saved, "second", replace=True, monitor=self.second)
        self.assertEqual([item["place"] for item in moved], ["primary", "second"])
        touch = remember_weather_popup(moved, "node:touch screen")
        self.assertEqual(
            [item["place"] for item in touch],
            ["primary", "second", "node:touch screen"],
        )
        screens = resolve_weather_popup_monitors([self.main, self.second], touch)
        self.assertEqual(screens, [self.main, self.second])
        own_pc = remember_weather_popup(touch, "remote:lab pc")
        self.assertIn("remote:lab pc", [item["place"] for item in own_pc])
        self.assertEqual(
            resolve_weather_popup_monitors([self.main, self.second], own_pc),
            [self.main, self.second],
        )

    def test_a_saved_popup_stays_on_that_screen_after_another_is_added(self):
        third = Monitor(3840, 0, 5760, 1080, False)
        saved = [
            {"place": "second", "left": 1920, "top": 0, "right": 3840, "bottom": 1032},
            {"place": "node:touch screen"},
        ]
        screens = resolve_weather_popup_monitors([self.main, self.second, third], saved)
        self.assertEqual(screens, [self.main, self.second])
        self.assertIsNone(match_weather_place_speech("multi show the"))


class SleepSilenceTests(unittest.TestCase):
    def test_mumble_does_not_leave_sleep(self):
        self.assertIsNone(line_without_wake_word("multi show the"))
        self.assertIsNone(line_without_wake_word("sure what's new with you"))

    def test_a_real_request_still_runs_once(self):
        self.assertEqual(
            line_without_wake_word("look up how to make pancakes"),
            "look up how to make pancakes",
        )
        self.assertEqual(line_without_wake_word("wake up silva"), "")
