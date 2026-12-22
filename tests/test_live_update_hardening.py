"""Regression tests for the live update hardening."""

import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from silva.dev import live_update


class ReloadSilvaPhraseTests(unittest.TestCase):
    def test_reload_silva_is_not_an_update(self):
        from silva.commands.update_phrases import (
            is_reload_silva_phrase,
            is_update_confirm_phrase,
            is_update_speech,
        )

        self.assertTrue(is_reload_silva_phrase("reload silva"))
        self.assertTrue(is_reload_silva_phrase("reload her"))
        self.assertFalse(is_update_confirm_phrase("reload silva"))
        self.assertFalse(is_update_speech("reload silva"))
        self.assertTrue(is_update_confirm_phrase("update"))
        self.assertFalse(is_reload_silva_phrase("reload your player"))


class ReloadRestoreTests(unittest.TestCase):
    def test_reload_failure_restores_the_module(self):
        mod = types.ModuleType("silva.fake_reload_test")
        mod.marker = "old"
        sys.modules["silva.fake_reload_test"] = mod
        try:
            with patch("importlib.reload", side_effect=RuntimeError("boom")):
                ok, message = live_update._reload_one("silva.fake_reload_test")
            self.assertFalse(ok)
            self.assertIn("boom", message)
            self.assertEqual(mod.marker, "old")
        finally:
            sys.modules.pop("silva.fake_reload_test", None)

    def test_failed_module_is_not_stamped_applied(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            with patch.object(live_update, "PENDING_UPDATE_FILE", base / "pending.json"), patch.object(
                live_update, "RELOAD_FLAG_FILE", base / "reload_flag"
            ), patch.object(live_update, "PROGRESS_FILE", base / "progress.json"), patch.object(
                live_update, "APPLIED_UPDATE_FILE", base / "applied.json"
            ):
                live_update.queue_live_update(features=[])
                with patch(
                    "silva.dev.update_scanner.diff_code_files",
                    return_value={"added": [], "modified": ["silva/fake_bad.py"]},
                ), patch.object(live_update, "reload_changed_modules", return_value=[]), patch(
                    "silva.dev.update_scanner.load_bundled_manifest", return_value={"version": "1", "fingerprint": "f"}
                ), patch(
                    "silva.dev.auto_update.remember_code_story"
                ), patch(
                    "silva.dev.whats_new_script.record_apply_delta"
                ):
                    ok, _message = live_update.apply_pending_update()
                self.assertTrue(ok)
                applied = __import__("json").loads((base / "applied.json").read_text(encoding="utf-8"))
                self.assertNotIn("silva/fake_bad.py", applied["files"])


if __name__ == "__main__":
    unittest.main()
