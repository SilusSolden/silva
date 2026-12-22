"""Round 40: the GitHub update that got stuck (false alarm, wording, GitHub ahead, cut-off error)."""
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from silva.dev import github_publish as G


def run(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


class Say:
    def __init__(self):
        self.lines = []

    def say(self, text, **_):
        self.lines.append(text)


class Wording(unittest.TestCase):
    def test_lead_ins(self):
        for t in ("now, can you update your github", "can you update your github", "could you please update your github",
                  "update your github", "push your code to github", "okay silva, can you push your changes to github",
                  "right, update the github repo"):
            self.assertTrue(G._START.match(t), t)
        self.assertFalse(G._START.match("what is github"))

    def test_status_question(self):
        for t in ("is your github updated", "did you update github", "did the github update work",
                  "what went wrong with the github update", "why didn't the github update work"):
            self.assertTrue(G._STATUS.match(t), t)


class FalseAlarm(unittest.TestCase):
    def test_own_file_not_flagged(self):
        self.assertEqual(G.flagged(["silva/dev/github_publish.py"]), [])

    def test_hidden_value_not_flagged_but_real_one_is(self):
        fake = "api_key = \"" + "sk" + "_live_abcdef123456" + "\""
        self.assertTrue(G._SECRET.search(fake))
        self.assertFalse(G._SECRET.search('api_key = "abcd********"'))


class KeepsErrorsWhole(unittest.TestCase):
    def test_brief_trait_does_not_cut_errors(self):
        from silva.conversation import crosschat_memory as C

        long = ("I can't complete the GitHub update: GitHub has changes this PC doesn't have. "
                "Second sentence that matters a lot here. Third sentence too, to be safe.")
        with mock.patch.object(C, "enabled", return_value=True), \
             mock.patch.object(C, "preferences", return_value={"traits": {"brief": 3}}):
            self.assertNotEqual(C.apply_to_reply(long), long)
            C.keep_whole(long)
            self.assertEqual(C.apply_to_reply(long), long)


class PullsBeforePush(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.remote, self.pc, self.web = base / "remote.git", base / "pc", base / "web"
        run(base, "init", "-q", "--bare", "-b", "main", str(self.remote))
        for where in (self.pc, self.web):
            run(base, "clone", "-q", str(self.remote), str(where))
            run(where, "config", "user.email", "t@t")
            run(where, "config", "user.name", "t")
        (self.pc / "a.txt").write_text("one\n")
        run(self.pc, "add", "-A"); run(self.pc, "commit", "-qm", "first"); run(self.pc, "push", "-q", "-u", "origin", "main")
        run(self.web, "pull", "-q", "origin", "main")
        (self.web / "README.md").write_text("made on the website\n")
        run(self.web, "add", "-A"); run(self.web, "commit", "-qm", "web edit"); run(self.web, "push", "-q", "origin", "main")

    def tearDown(self):
        self.tmp.cleanup()

    def _push(self, files):
        a = Say()
        G._PENDING.update(files=files, skip=[], ahead=0)
        with mock.patch.object(G, "ROOT", self.pc), mock.patch("silva.memory.task_journal.STORE", Path(self.tmp.name) / "j.json"), \
             mock.patch("silva.gui.error_banner.show", return_value=False):
            G.push(a)
            for _ in range(100):
                if any(x.startswith(("Done", "I can't")) for x in a.lines):
                    break
                time.sleep(0.1)
        return a.lines

    def test_github_ahead_is_pulled_first(self):
        (self.pc / "b.txt").write_text("two\n")
        lines = self._push(["b.txt"])
        self.assertTrue(any(x.startswith("Done") for x in lines), lines)
        out = subprocess.run(["git", "log", "--oneline", "origin/main"], cwd=self.pc, capture_output=True, text=True).stdout
        self.assertIn("web edit", out)

    def test_waiting_commit_is_sent_when_nothing_changed(self):
        (self.pc / "b.txt").write_text("two\n")
        run(self.pc, "add", "-A"); run(self.pc, "commit", "-qm", "stuck one")
        with mock.patch.object(G, "ROOT", self.pc):
            run(self.pc, "fetch", "-q")
            self.assertEqual(G.changed_files(), [])
            self.assertEqual(G.ahead(), 1)
        lines = self._push([])
        self.assertTrue(any("saved update" in x for x in lines), lines)


if __name__ == "__main__":
    unittest.main()
