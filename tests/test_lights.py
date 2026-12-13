"""The screen-light window phrases and color samples."""

import unittest


class LightMatchTests(unittest.TestCase):
    def test_she_opens_the_light_window_from_the_words(self):
        from silva.commands.light_handler import is_light_phrase

        self.assertTrue(is_light_phrase("open the monster lights"))
        self.assertTrue(is_light_phrase("show me the led strips"))
        self.assertTrue(is_light_phrase("screen ambiance"))
        self.assertTrue(is_light_phrase("open the smart lights"))
        self.assertFalse(is_light_phrase("what are you doing right now"))

    def test_a_screen_sample_has_an_edge_color(self):
        from PIL import Image

        from silva.lights.match import edges_of, subnet_of

        self.assertEqual(subnet_of("192.168.1.40"), "192.168.1")
        self.assertEqual(subnet_of(""), "")
        image = Image.new("RGB", (32, 16), (10, 20, 30))
        edges = edges_of(image)
        self.assertEqual(edges["left"], "#0a141e")
        self.assertEqual(set(edges), {"left", "right", "top", "bottom"})
        from silva.lights.match import corner_color

        screen = Image.new("RGB", (60, 40), (0, 0, 255))
        for box in ((0, 30, 10, 40), (50, 30, 60, 40), (50, 0, 60, 10), (0, 0, 10, 10)):
            screen.paste((255, 0, 0), box)
        self.assertEqual(corner_color(screen), "#ff0000")
        from silva.lights.match import picture_color

        picture = Image.new("RGB", (140, 84), (0, 0, 255))
        for box in ((0, 0, 140, 4), (0, 80, 140, 84), (0, 0, 4, 84), (136, 0, 140, 84)):
            picture.paste((255, 0, 0), box)
        self.assertEqual(picture_color(picture), "#0000ff")
        from silva.lights.match import segment_colors

        split = Image.new("RGB", (30, 12), (255, 0, 0))
        split.paste((0, 0, 255), (15, 0, 30, 12))
        segments = segment_colors(split, 6)
        self.assertEqual(len(segments), 6)
        self.assertEqual(segments[0], "#ff0000")
        self.assertIn("#0000ff", segments)

    def test_a_scan_keeps_each_strips_own_controls(self):
        from silva.lights import match

        match.reset_for_tests()
        match.apply_found([
            {"ip": "10.0.0.8", "port": 6668},
            {"ip": "10.0.0.9", "port": 6668},
        ])
        match.update_strip("10.0.0.8", power=False, color="#ff0000")
        match.apply_found([{"ip": "10.0.0.8", "port": 6668}, {"ip": "10.0.0.9", "port": 6668}])
        strips = {item["ip"]: item for item in match.snapshot()["strips"]}
        self.assertFalse(strips["10.0.0.8"]["power"])
        self.assertEqual(strips["10.0.0.8"]["color"], "#ff0000")
        self.assertTrue(strips["10.0.0.9"]["power"])
        match.apply_found([])
        self.assertEqual(match.snapshot()["strips"], [])
        match.reset_for_tests()

    def test_a_saved_screen_box_stays_with_its_strip(self):
        import tempfile
        from pathlib import Path

        from silva.lights import match

        match.reset_for_tests()
        match.apply_found([{"ip": "10.0.0.8", "port": 6668}])
        screen = {"left": 1920, "top": 0, "right": 3840, "bottom": 1080, "index": 2}
        area = match.area_from_drag(10, 20, 400, 300, 1920, 0)
        self.assertEqual(area["left"], 1930)
        self.assertIsNone(match.area_from_drag(0, 0, 8, 8))
        match.save_screen_area("10.0.0.8", screen, area)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "lights.json"
            match.save_profile(match.snapshot()["strips"], path)
            loaded = match.load_profile(path)
        self.assertEqual(loaded[0]["area"]["left"], 1930)
        self.assertEqual(loaded[0]["screen"]["index"], 2)
        match.remember_found([{"ip": "10.0.0.9", "port": 6668}])
        strips = {item["ip"]: item for item in match.snapshot()["strips"]}
        self.assertEqual(strips["10.0.0.8"]["area"]["right"], area["right"])
        self.assertIn("10.0.0.9", strips)
        match.update_strip("10.0.0.8", color="#112233", from_sample=True)
        again = {item["ip"]: item for item in match.snapshot()["strips"]}
        self.assertEqual(again["10.0.0.8"]["color"], "#112233")
        self.assertEqual(again["10.0.0.8"]["match"], "area")
        match.reset_for_tests()

    def test_strip_cards_sit_left_to_right_with_the_monitors(self):
        from silva.gui.light_popup import left_to_right

        ordered = left_to_right([
            {"name": "right", "area": {"left": 1920}},
            {"name": "left", "area": {"left": 0}},
        ])
        self.assertEqual([item["name"] for item in ordered], ["left", "right"])
        import tempfile
        from pathlib import Path

        from silva.lights.match import load_profile, save_profile

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "kevin.json"
            save_profile([
                {"ip": "RIGHT", "name": "right", "area": {"left": 1920, "top": 0, "right": 3838, "bottom": 1079}},
                {"ip": "LEFT", "name": "left", "area": {"left": 0, "top": 0, "right": 1919, "bottom": 1079}},
            ], path)
            loaded = load_profile(path)
            self.assertEqual([item["name"] for item in loaded], ["left", "right"])
            self.assertEqual(loaded[0]["area"]["left"], 0)
            self.assertEqual(loaded[1]["area"]["left"], 1920)

    def test_cards_show_only_after_a_strip_is_found(self):
        import tkinter as tk

        from silva.gui.light_popup import build_strip_board
        from silva.lights import match

        match.reset_for_tests()
        root = tk.Tk()
        root.withdraw()
        try:
            board = build_strip_board(root)
            board.sync({"strips": [], "looked": True, "scanning": False})
            self.assertEqual(board.card_count, 0)
            self.assertEqual(board.refresh_button.cget("text"), "Refresh")
            match.apply_found([{"ip": "10.0.0.8", "port": 6668}])
            board.sync(match.snapshot(), force=True)
            self.assertEqual(board.card_count, 1)
            self.assertEqual(board.cards[0].status.cget("text"), "Online")
            board.cards[0]._power()
            self.assertFalse(match.snapshot()["strips"][0]["power"])
            self.assertEqual(board.cards[0].status.cget("text"), "Off")
            board._toggle_all()
            self.assertFalse(board._all_on)
            board._toggle_all()
            self.assertTrue(board._all_on)
            from silva.gui.light_popup import StripMenu

            menu = StripMenu(root, match.snapshot()["strips"][0], board)
            menu._toggle_zones()
            self.assertTrue(menu._zones_shown)
            menu._toggle_dot(0, 0)
            self.assertEqual(match.snapshot()["strips"][0]["zones"][0][0], "")
            menu._toggle_power()
            self.assertFalse(match.snapshot()["strips"][0]["power"])
            menu.close()
        finally:
            root.destroy()
            match.reset_for_tests()

    def test_wifi_and_bluetooth_names_are_filtered(self):
        from silva.lights.match import looks_like_light, wifi_prefixes_from_ipconfig

        sample = "\n".join([
            "Wireless LAN adapter Wi-Fi:",
            "",
            "   IPv4 Address. . . . . . . . . . . : 192.168.1.40",
            "",
            "Ethernet adapter Ethernet:",
            "",
            "   IPv4 Address. . . . . . . . . . . : 10.0.0.5",
        ])
        self.assertEqual(wifi_prefixes_from_ipconfig(sample), ["192.168.1"])
        self.assertTrue(looks_like_light("Xtreme RGBIC"))
        self.assertTrue(looks_like_light("Monster Light Strip"))
        self.assertFalse(looks_like_light("Headset"))
        self.assertFalse(looks_like_light("Intel Wireless Bluetooth"))
        from silva.lights.match import bluetooth_problem, strips_from_beacon

        self.assertEqual(bluetooth_problem("scan-error\twatcher failed"), "watcher failed")
        self.assertEqual(bluetooth_problem("Xtreme RGBIC\t1"), "")
        row = strips_from_beacon(b'prefix {"ip":"192.168.1.50","gwId":"abc"} tail', "192.168.1.50")
        self.assertEqual(row["ip"], "192.168.1.50")
        self.assertEqual(row["device_id"], "abc")
        self.assertIsNone(strips_from_beacon(b"noise", "127.0.0.1"))

    def test_both_strips_get_their_own_single_color(self):
        from silva.lights.feed import commands_for, datapoint_body, devices_from_text

        text = """
        {"device":{"id":1,"product_name":"RGBIC Flow Light Strip 3m","dsn":"AC000W035778155"}}
        {"dsn":"AC000W036318530","product_name":"Xtreme RGBIC 1.2","connection_status":"Online"}
        "key":11,"device_key":1,"product_name":"RGBIC Flow Light Strip 3m","track_only_changes":false,"display_name":"power"
        "key":12,"device_key":1,"product_name":"RGBIC Flow Light Strip 3m","track_only_changes":false,"display_name":"color_select"
        "key":13,"device_key":1,"product_name":"RGBIC Flow Light Strip 3m","track_only_changes":false,"display_name":"brightness"
        """
        strips = {item["name"]: item for item in devices_from_text(text)}
        self.assertEqual(set(strips), {"RGBIC Flow Light Strip 3m", "Xtreme RGBIC 1.2"})
        self.assertNotEqual(strips["RGBIC Flow Light Strip 3m"]["device_id"], strips["Xtreme RGBIC 1.2"]["device_id"])
        body = datapoint_body(1)
        self.assertNotIn(b"ca_b64", body)
        commands = commands_for(strips["RGBIC Flow Light Strip 3m"], power=True, color="#ff0000", brightness=40)
        values = [value for _key, value in commands]
        self.assertIn(1, values)
        self.assertIn(40, values)
        self.assertIn(16711680, values)
        self.assertNotIn(0, values)
        self.assertNotIn("per_ic", values)
        import base64
        import json

        from silva.lights.feed import segment_body

        picture = json.loads(segment_body(["#ff0000", "#00ff00"]))
        raw = base64.b64decode(picture["ca_b64"])
        self.assertEqual(raw[:4], bytes((0xE4, 255, 0, 0)))
        self.assertEqual(raw[4:8], bytes((0xE4, 0, 255, 0)))
        self.assertEqual(picture["v"], "2.1")

    def test_background_sync_does_not_open_a_window(self):
        import tempfile
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        stay = root.joinpath("silva", "lights", "stay_on.py").read_text(encoding="utf-8")
        feed = root.joinpath("silva", "lights", "feed.py").read_text(encoding="utf-8")
        self.assertIn("pythonw.exe", stay)
        self.assertIn("CREATE_NO_WINDOW", stay)
        self.assertIn("restart_background", stay)
        self.assertIn("Screen lights.lnk", stay)
        self.assertEqual(stay.count("def _sync_forever"), 1)
        self.assertNotIn("_sync_once", stay)
        from silva.lights.stay_on import _ssid_from_netsh

        self.assertEqual(_ssid_from_netsh("    SSID                   : HomeWifi\n    BSSID : aa"), "HomeWifi")
        self.assertEqual(_ssid_from_netsh(""), "")
        self.assertIn("monitors_on", stay)
        from silva.lights.match import lights_should_run, remember_lights_off, lights_held_off, save_profile

        self.assertTrue(lights_should_run(True, False))
        self.assertFalse(lights_should_run(False, False))
        self.assertFalse(lights_should_run(True, True))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "lights.json"
            path.write_text('{"chroma_sync": true, "strips": []}', encoding="utf-8")
            remember_lights_off(True, path)
            self.assertTrue(lights_held_off(path))
            save_profile([], path)
            self.assertTrue(lights_held_off(path))
            self.assertIn("chroma_sync", path.read_text(encoding="utf-8"))
            from silva.lights.match import remember_strip_off, strip_is_held

            remember_lights_off(False, path)
            remember_strip_off("LEFT", True, path)
            remember_strip_off("RIGHT", False, path)
            self.assertTrue(strip_is_held({"device_id": "LEFT"}, path))
            self.assertFalse(strip_is_held({"device_id": "RIGHT"}, path))
            save_profile([], path)
            self.assertTrue(strip_is_held({"device_id": "LEFT"}, path))
            self.assertFalse(strip_is_held({"device_id": "RIGHT"}, path))
        popup = root.joinpath("silva", "gui", "light_popup.py").read_text(encoding="utf-8")
        self.assertIn("refresh_lights", popup)
        self.assertNotIn("powershell", feed.lower())
        self.assertNotIn("tasklist", feed.lower())

    def test_the_light_code_does_not_use_tinytuya(self):
        from pathlib import Path

        source = Path(__file__).resolve().parents[1].joinpath("silva", "lights", "match.py").read_text(encoding="utf-8")
        self.assertNotIn("tinytuya", source.lower())
        self.assertNotIn("local_key", source)

    def test_chroma_sync_waits_for_refresh(self):
        from pathlib import Path

        from silva.lights import chroma, match

        source = Path(chroma.__file__).read_text(encoding="utf-8").lower()
        self.assertNotIn("synapse", source)
        self.assertNotIn("chromasdk", source)
        match.reset_for_tests()
        chroma.set_sync(True)
        self.assertTrue(chroma.sync_enabled())
        self.assertIn("saved screen", chroma.status().lower())
        self.assertNotIn("synapse", chroma.chroma_failure_message(False, False, None).lower())
        self.assertIn("Monster Smart Lighting is not open", chroma.chroma_failure_message(False, False, None))
        self.assertIn("not accepting", chroma.chroma_failure_message(True, False, None))
        self.assertIn("refused", chroma.chroma_failure_message(True, True, 400))
        self.assertEqual(chroma.chroma_failure_message(True, True, 101), "")
        chroma.note_started()
        self.assertEqual(chroma.status(), "Syncing…")
        chroma.note_result(0)
        self.assertIn("neither strip", chroma.status())
        chroma.note_result(2)
        self.assertIn("2 separate strips", chroma.status())
        self.assertEqual(chroma.colorref("#ff0000"), 0x000000FF)
        self.assertNotIn("synapse", chroma.status().lower())
        chroma.set_sync(False)
        self.assertFalse(chroma.sync_enabled())
        self.assertEqual(chroma.status(), "")
        match.reset_for_tests()
