import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock


class UltronTests(unittest.TestCase):
    def setUp(self):
        from silva import ultron
        self.U = ultron
        self.tmp = Path(tempfile.mkdtemp())
        self.root = self.tmp / "proj"
        (self.root / "silva" / "parts").mkdir(parents=True)
        (self.root / "silva" / "__init__.py").write_text("")
        (self.root / "silva" / "parts" / "__init__.py").write_text("")
        self.good = "def hello():\n    return 'hi'\n"
        (self.root / "silva" / "parts" / "hello.py").write_text(self.good)
        self.home = self.tmp / "home"
        self.patches = [mock.patch.object(ultron, "ROOT", self.root), mock.patch.object(ultron, "PKG", self.root / "silva"),
                        mock.patch.object(ultron, "_home", lambda: self.home)]
        for p in self.patches:
            p.start()
        self.U.snapshot()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_syntax_break_is_restored_and_verified(self):
        f = self.root / "silva" / "parts" / "hello.py"
        f.write_text("def hello(:\n    return 'hi'\n")
        report = self.U.protocol("test", files=["silva/parts/hello.py"])
        self.assertTrue(report["ok"])
        self.assertEqual(report["verified"], 3)
        self.assertEqual(f.read_text(), self.good)
        self.assertIn("fully restored", self.U.spoken(report))
        kept = list((self.home / "ultron" / "quarantine").rglob("hello.py"))
        self.assertEqual(len(kept), 1)  # his version is kept

    def test_import_break_is_restored(self):
        f = self.root / "silva" / "parts" / "hello.py"
        f.write_text(self.good + "x = not_a_name\n")
        report = self.U.protocol("test", modules=["silva.parts.hello"])
        self.assertTrue(report["ok"], report)
        self.assertEqual(f.read_text(), self.good)

    def test_new_broken_file_is_set_aside(self):
        new = self.root / "silva" / "parts" / "brand_new.py"
        new.write_text("def x(:\n")
        report = self.U.protocol("test")
        self.assertTrue(report["ok"])
        self.assertFalse(new.exists())

    def test_runtime_traceback_points_at_file(self):
        tb = (f'Traceback (most recent call last):\n  File "{self.root}/silva/parts/hello.py", line 2, in hello\n'
              "    return nope\nNameError: name 'nope' is not defined\n")
        t = self.U.traceback_target(tb)
        self.assertEqual(t["file"], "silva/parts/hello.py")
        self.assertEqual(t["kind"], "NameError")

    def test_unchanged_file_is_not_rolled_back(self):
        report = self.U.protocol("test")
        self.assertEqual(report["fixed"], [])
        self.assertIn("Nothing's broken", self.U.spoken(report))

    def test_restart_limit(self):
        self.assertTrue(self.U.may_restart())
        self.assertTrue(self.U.may_restart())
        self.assertTrue(self.U.may_restart())
        self.assertFalse(self.U.may_restart())

    def test_phrases(self):
        said = []
        a = mock.Mock()
        a.say.side_effect = lambda line, **k: said.append(line)
        with mock.patch("threading.Thread"):
            self.assertTrue(self.U.handle(a, "run the Ultron protocol"))
        self.assertTrue(self.U.handle(a, "ultron report"))
        self.assertFalse(self.U.handle(a, "fix the lights"))


class BrainCheckTests(unittest.TestCase):
    def test_phrases_and_psu(self):
        from silva.memory import brain_check as B
        self.assertTrue(B._ASK.match("what is your current brain on"))
        self.assertTrue(B._ASK.match("check your brain"))
        self.assertFalse(B._ASK.match("what is the weather on"))
        self.assertEqual(B.parse_psu("750 watt 80 plus gold")["watts"], 750)
        self.assertEqual(B.parse_psu("850w platinum")["rating"], "80 Plus Platinum")
        self.assertEqual(B.parse_psu("no idea"), {})

    def test_psu_answer_saved(self):
        from silva.memory import brain_check as B
        store = {}
        fake = mock.Mock()
        fake._load.side_effect = lambda: dict(store)
        fake._save.side_effect = lambda d: store.update(d)
        said = []
        a = mock.Mock()
        a.say.side_effect = lambda line, **k: said.append(line)
        with mock.patch.object(B, "_store", return_value=fake):
            self.assertTrue(B.handle(a, "what's your power supply"))
            self.assertIn("PSU", said[-1])
            self.assertTrue(B.handle(a, "it's 750 watts 80 plus gold"))
        self.assertEqual(store["psu"]["watts"], 750)


class ActivityAndWishTests(unittest.TestCase):
    def test_working_on(self):
        from silva.memory import activity
        said = []
        a = mock.Mock()
        a.say.side_effect = lambda line, **k: said.append(line)
        with activity.working("solar panels", "information gathering", "you asked about it twice"):
            self.assertTrue(activity.handle(a, "what skill are you working on"))
        self.assertIn("information gathering", said[-1])
        self.assertTrue(activity.handle(a, "why that one"))
        self.assertIn("asked about it twice", said[-1])

    def test_wish_after_two_asks(self):
        from silva.memory import wishlist
        with tempfile.TemporaryDirectory() as d, mock.patch.object(wishlist, "STORE", Path(d) / "w.json"), \
                mock.patch.object(wishlist, "TXT", Path(d) / "w.txt"), mock.patch.object(wishlist, "_SEEN", Path(d) / "s.json"), \
                mock.patch("threading.Thread"):
            self.assertIsNone(wishlist.consider("can you order me a pizza"))
            wish = wishlist.consider("can you order me a pizza")
            self.assertTrue(wish)
            self.assertIn("waiting for your OK", (Path(d) / "w.txt").read_text())
            self.assertIsNone(wishlist.consider("what is the capital of france"))
            a = mock.Mock()
            with mock.patch("silva.conversation.feature_wishes.add_wish"):
                self.assertTrue(wishlist.handle(a, "approve wish 1"))
            self.assertEqual(json.loads((Path(d) / "w.json").read_text())[0]["status"], "building")


class SkillReportTests(unittest.TestCase):
    def test_questions(self):
        from silva.memory import skill_report as R
        custom = {"python": {"name": "python", "facts": [{"text": "Python is a programming language.", "source": "Wikipedia"}] * 3,
                             "by": "me", "made": 1}}
        rows = {"math": {"key": "math", "solves": 40, "goal": 500, "uses": 50, "missed": 12}}
        said = []
        a = mock.Mock()
        a.say.side_effect = lambda line, **k: said.append(line)
        with mock.patch.object(R, "_custom", return_value=custom), mock.patch.object(R, "_rows", return_value=rows), \
                mock.patch("silva.memory.skill_forge._project_topics", return_value=[]):
            self.assertTrue(R.handle(a, "what have you learned so far from your skills"))
            self.assertIn("python", said[-1])
            self.assertTrue(R.handle(a, "how would you apply them"))
            self.assertIn("code", said[-1])
            self.assertTrue(R.handle(a, "what types of skills have you learned"))
            self.assertIn("information gathering", said[-1])
            self.assertTrue(R.handle(a, "what should you improve"))
            self.assertIn("math", said[-1])
            self.assertFalse(R.handle(a, "what have you learned"))  # her taught-things list keeps that one



class LowPowerTests(unittest.TestCase):
    def test_low_power_stops_background_work(self):
        from silva import low_power
        from silva.conversation import speech_style
        from silva.vision import eyes
        with mock.patch.object(low_power, "on", return_value=True):
            self.assertIsNone(eyes.study_library())
            self.assertIsNone(speech_style.web_once())
            self.assertEqual(low_power.voice_threads(6), 3)
        with mock.patch.object(low_power, "on", return_value=False):
            self.assertEqual(low_power.voice_threads(6), 4)  # never the whole processor
        with mock.patch("silva.config.load_config", return_value={}):
            self.assertFalse(low_power.on())  # normal power is the default now

    def test_phrases(self):
        from silva import low_power
        a = mock.Mock()
        with mock.patch("silva.config.save_config"), mock.patch("silva.config.load_config", return_value={}):
            self.assertTrue(low_power.handle(a, "turn off low power mode"))
        self.assertIn("off", a.say.call_args[0][0])
        self.assertFalse(low_power.handle(a, "turn on the lights"))


class GpuShareTests(unittest.TestCase):
    def test_small_share_only_when_cpu_busy_and_card_fine(self):
        from silva import gpu_policy as G
        card = {"busy": 30, "temp": 55, "free_gb": 9, "total_gb": 11.9}
        with mock.patch.object(G, "load_config", return_value={"gpu_use": "small"}), mock.patch.object(G, "layers_for", return_value=7):
            self.assertEqual(G.mode(), "small")
            with mock.patch.object(G, "cpu_busy", return_value=75), mock.patch.object(G, "gpu_state", return_value=card):
                self.assertEqual(G.ollama_options({}, "m")["num_gpu"], 7)
            with mock.patch.object(G, "cpu_busy", return_value=30):
                self.assertEqual(G.ollama_options({}, "m")["num_gpu"], 0)
            for bad in ({**card, "busy": 95}, {**card, "temp": 85}, {**card, "free_gb": 1.5}, {}):
                with mock.patch.object(G, "cpu_busy", return_value=75), mock.patch.object(G, "gpu_state", return_value=bad):
                    self.assertEqual(G.ollama_options({}, "m")["num_gpu"], 0, bad)
        with mock.patch.object(G, "load_config", return_value={"gpu_use": "off"}):
            self.assertEqual(G.mode(), "off")

    def test_background_work_uses_card_when_safe(self):
        import threading
        from silva import gpu_policy as G
        card = {"busy": 30, "temp": 55, "free_gb": 9, "total_gb": 11.9}
        out = {}

        def job(key, card_state, game=False):
            G.mark_background_thread()
            with mock.patch.object(G, "gpu_state", return_value=card_state), mock.patch.object(G, "game_in_front", return_value=game):
                out[key] = G.ollama_options({"num_thread": 6}, "m")

        with mock.patch.object(G, "load_config", return_value={"gpu_use": "small"}), mock.patch.object(G, "layers_for", return_value=7), \
                mock.patch.object(G, "cpu_busy", return_value=10):
            for key, state, game in (("fine", card, False), ("hot", {**card, "temp": 85}, False), ("game", card, True)):
                t = threading.Thread(target=job, args=(key, state, game))
                t.start()
                t.join()
            self.assertEqual(out["fine"]["num_gpu"], 7)  # even with the processor quiet
            self.assertEqual(out["hot"], {"num_thread": 2, "num_gpu": 0})  # back to 2 processor threads
            self.assertEqual(out["game"]["num_gpu"], 0)
            self.assertFalse(G.in_background())  # this (test) thread isn't background
            self.assertEqual(G.ollama_options({}, "m")["num_gpu"], 0)  # your own jobs: only when the processor is busy


class CpuGuardTests(unittest.TestCase):
    def test_decide(self):
        from silva.cpu_guard import decide
        self.assertEqual(decide(40, {"silva": 30}, 0, 60), (0, ""))
        self.assertEqual(decide(70, {"silva": 5, "AI model job": 40}, 0, 60), (1, ""))  # one high reading isn't enough
        self.assertEqual(decide(70, {"silva": 5, "AI model job": 40, "eyes": 8}, 2, 60), (0, "AI model job"))  # the heaviest of hers
        self.assertEqual(decide(70, {"silva": 30}, 2, 60), (0, "pause"))  # never ends her main program
        self.assertEqual(decide(70, {"silva": 2, "eyes": 3}, 2, 60), (0, "pause"))  # your programs: only pauses her learning

    def test_graphics_card_is_off_by_default(self):
        from silva import gpu_policy as G
        with mock.patch.object(G, "load_config", return_value={}):
            self.assertEqual(G.mode(), "off")
            self.assertEqual(G.ollama_options({})["num_gpu"], 0)


class IdleUntilAskedTests(unittest.TestCase):
    def test_no_learning_on_her_own_by_default(self):
        from silva.conversation import speech_style
        from silva.memory import skill_forge
        from silva.vision import eyes
        with mock.patch.object(skill_forge, "load_config", return_value={}):
            self.assertTrue(skill_forge.only_when_asked())
        with mock.patch.object(skill_forge, "only_when_asked", return_value=True), mock.patch("silva.low_power.on", return_value=False):
            self.assertIsNone(speech_style.web_once())
            self.assertIsNone(eyes.study_library())

    def test_only_topics_you_asked_for_are_retried(self):
        from silva.memory import skill_forge
        data = {"waiting": [{"topic": "solar", "why": "it's on my study list"}, {"topic": "welding", "why": "you asked me to"}]}
        with mock.patch.object(skill_forge, "_study", side_effect=lambda: data), mock.patch.object(skill_forge.learning, "_save"), \
                mock.patch.object(skill_forge, "_online", return_value=True), mock.patch.object(skill_forge, "figure_out", return_value={"id": "x"}) as fo:
            skill_forge._STATE["last_study"] = 0
            skill_forge._asked_topics()
        fo.assert_called_once()
        self.assertEqual(fo.call_args[0][0], "welding")


class ProgramGuideTests(unittest.TestCase):
    def test_guide_for_every_program(self):
        from silva.memory import program_guide as G
        from silva.memory import tasks as T
        with tempfile.TemporaryDirectory() as d:
            kd = Path(d)
            (kd / "rep_counter").mkdir()
            (kd / "rep_counter" / "main.py").write_text('"""Counts reps.\n\nHOW TO USE IT:\n- Press Q to quit.\n"""\n')
            (kd / "rep_counter" / "program.json").write_text(json.dumps({"version": 2, "goal": "count reps", "t": 1}))
            said = []
            a = mock.Mock()
            a.say.side_effect = lambda line, **k: said.append(line)
            with mock.patch.object(T, "KEEP_DIR", kd), mock.patch.object(G, "show", return_value=True) as shown:
                self.assertTrue(G.handle(a, "list all the ways i can bring the program up and how to start it"))
                text = G.as_text(shown.call_args[0][0])
                for part in ("Bring it up by voice", "Start it without talking", "How to use it", "Press Q to quit",
                             "Control it by voice", "stop the program", "Open Rep Counter.bat"):
                    self.assertIn(part, text)
                self.assertTrue(G.handle(a, "what are the commands for my rep counter program"))
                self.assertIn("Press Q to quit", said[-1])
                self.assertFalse(G.handle(a, "list all the ways to bring up the weather"))


class TaskJournalTests(unittest.TestCase):
    def test_journal_flow(self):
        from silva.memory import task_journal as J
        with tempfile.TemporaryDirectory() as d, mock.patch.object(J, "STORE", Path(d) / "j.json"), \
                mock.patch.object(J, "show_window", return_value=True), mock.patch.object(J, "_owner", return_value=True):
            said = []
            a = mock.Mock()
            a.say.side_effect = lambda line, **k: said.append(line)
            J._STATE["assistant"] = a
            jid = J.begin("skill", "learning welding", resume={"kind": "skill", "topic": "welding"})
            self.assertIn("On it", said[-1])
            J.step(jid, "Looked up welding: 12 facts.")
            J.stuck(jid, "the internet was down", why="internet")
            self.assertTrue(J.handle(a, "what was the task you got stuck on and how far did you get"))
            self.assertIn("1 step", said[-1])
            self.assertIn("internet", said[-1])
            with mock.patch.object(J, "_online", return_value=True), mock.patch.object(J, "resume", return_value=True) as rs:
                self.assertTrue(J.handle(a, "continue"))
            rs.assert_called_once()
            with mock.patch.object(J, "_owner", return_value=False):
                self.assertTrue(J.handle(a, "continue"))
                self.assertIn("Only the owner", said[-1])
            j2 = J.begin("program", "a program: timer", say=False)
            J.step(j2, "Writing try 1.")
            J.finish(j2, "It works.")
            self.assertTrue(J.handle(a, "walk me through it step by step"))
            self.assertIn("Step 1: Writing try 1", said[-1])
            self.assertTrue(J.handle(a, "list your tasks"))
            self.assertTrue(J.handle(a, "what was task 1"))

    def test_program_build_is_journaled(self):
        from silva.memory import task_journal as J
        from silva.memory import tasks as T
        with tempfile.TemporaryDirectory() as d, mock.patch.object(J, "STORE", Path(d) / "j.json"), \
                mock.patch.object(T, "_put"), mock.patch("threading.Thread"):
            task = T.start(None, "count my squats")
            T._log(task, "Writing try 1.")
            row = J.get(task["journal"])
            self.assertEqual(row["kind"], "program")
            self.assertEqual(row["resume"]["goal"], "count my squats")
            self.assertEqual([s["text"] for s in row["steps"]][-1], "Writing try 1.")


class MicDoctorTests(unittest.TestCase):
    def setUp(self):
        from silva import mic_doctor as M
        self.M = M
        M._RECOG.clear()
        M._LEVELS.clear()
        M._STATE["cool"].clear()

    def test_diagnose(self):
        M = self.M
        now = time.time()
        with mock.patch("silva.live_mic._CURRENT", {"mic": None}):
            self.assertEqual(M.diagnose(), "")
            for i in range(3):
                M._RECOG.append((now - i, 5000, False, "RuntimeError: boom"))
            self.assertEqual(M.diagnose(), "recognizer")
            M._RECOG.clear()
            for i in range(900):
                M._LEVELS.append((now - 60 + i * 0.06, 20.0 if i % 10 else 150.0))
            with mock.patch.object(M, "_threshold", return_value=400.0), mock.patch.object(M, "_noise", return_value=20.0):
                self.assertEqual(M.diagnose(), "below_line")
            with mock.patch.object(M, "_threshold", return_value=100.0), mock.patch.object(M, "_noise", return_value=20.0):
                self.assertEqual(M.diagnose(), "")

    def test_fix_is_remembered_and_said(self):
        M = self.M
        with tempfile.TemporaryDirectory() as d:
            paths = (Path(d) / "fixes.json", Path(d) / "hist.json")
            said, calls = [], []
            a = mock.Mock()
            a.say.side_effect = lambda line, **k: said.append(line)
            M._STATE["assistant"] = a
            with mock.patch.object(M, "_paths", return_value=paths), \
                    mock.patch.object(M, "_do", side_effect=lambda f: (calls.append(f), f == "code")[1]), \
                    mock.patch.object(M, "_verify", side_effect=lambda s, wait=8.0: calls[-1] == "code"):
                self.assertTrue(M.treat("stalled"))
                self.assertEqual(calls, ["reopen", "code"])
                self.assertIn("stream froze", said[-1])
                self.assertIn("hearing code", said[-1])
                M._STATE["cool"].clear()
                calls.clear()
                self.assertTrue(M.treat("stalled"))
                self.assertEqual(calls, ["code"])  # what worked goes first now
                self.assertTrue(M.handle(a, "why couldn't you hear me"))


class ErrorBannerTests(unittest.TestCase):
    def test_alert_says_after_banner(self):
        from silva.gui import error_banner
        a = mock.Mock()
        with mock.patch.object(error_banner, "show", return_value=False):
            error_banner.alert(a, "I can't complete the task.", "Task stuck")
        a.say.assert_called_once()


class GuardOnlyInLowPowerTests(unittest.TestCase):
    def test_guard_only_acts_in_low_power(self):
        from silva import cpu_guard as G
        busy = {"silva": [1], "AI model job": [2]}
        with mock.patch.object(G, "her_tasks", return_value=busy), mock.patch.object(G, "system_busy", return_value=90.0), \
                mock.patch.object(G, "share", return_value=40.0), mock.patch.object(G, "_end", return_value=True) as end, \
                mock.patch.object(G, "_tell"), mock.patch.object(G, "_pause_learning"):
            G._STATE.update(last_act=0.0, strikes=0)
            with mock.patch.object(G, "active", return_value=False):
                for _ in range(5):
                    self.assertEqual(G.step(), "")
            end.assert_not_called()
            with mock.patch.object(G, "active", return_value=True):
                results = [G.step() for _ in range(3)]
            self.assertEqual(results[-1], "AI model job")


class ResearchAndSelfKnowledgeTests(unittest.TestCase):
    def test_research_phrases(self):
        from silva.memory import research_report as R
        self.assertEqual(R.match("search the internet for solar panels"), "solar panels")
        self.assertEqual(R.match("learn about solar panels from the internet"), "solar panels")
        self.assertEqual(R.match("research solar panels online"), "solar panels")
        self.assertEqual(R.match("search the internet for the weather"), "")
        self.assertEqual(R.match("learn welding"), "")

    def test_research_waits_then_reports(self):
        from silva.memory import research_report as R, skill_forge as SF, task_journal as J, work_gate as W

        class Clock:
            t = 1000.0

            def time(self):
                Clock.t += 1.0
                return Clock.t

            def sleep(self, s):
                pass

        class Now:
            def __init__(self, target=None, **k):
                self.target = target

            def start(self):
                self.target()

        facts = [{"text": "Solar panels turn sunlight into electricity using photovoltaic cells.", "source": "Wikipedia: Solar panel"}]
        said = []
        a = mock.Mock()
        a.say.side_effect = lambda line, **k: said.append(line)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(J, "STORE", Path(d) / "j.json"), \
                mock.patch.object(R, "REPORTS", Path(d) / "r"), mock.patch.object(SF, "research", side_effect=lambda t, limit=8: list(facts)), \
                mock.patch.object(R, "show"), mock.patch.object(R, "_online", return_value=True), \
                mock.patch("silva.memory.research_report.threading.Thread", Now), mock.patch.object(W, "time", Clock()), \
                mock.patch.object(W, "heavy_now", side_effect=["the program I'm building"] + [""] * 50):
            self.assertTrue(R.handle(a, "search the internet for solar panels"))
            row = J._load()[-1]
            self.assertEqual(row["status"], "done")
            self.assertIn("Waiting for the program I'm building", row["steps"][0]["text"])
            self.assertIn("photovoltaic", said[-1])
            self.assertTrue((Path(d) / "r" / "solar_panels.txt").exists())

    def test_self_knowledge(self):
        from silva.memory import self_knowledge as K
        said = []
        a = mock.Mock()
        a.say.side_effect = lambda line, **k: said.append(line)
        with mock.patch.object(K, "show"), mock.patch.object(K, "_skills_and_programs", return_value=[]):
            self.assertTrue(K.handle(a, "what does the hologram command do"))
            self.assertIn("3D model", said[-1])
            self.assertTrue(K.handle(a, "do you know how to make programs"))
            self.assertTrue(said[-1].startswith("Yes"))
            self.assertTrue(K.handle(a, "go into more detail of what each of them do"))
            self.assertFalse(K.handle(a, "what is the weather"))
            self.assertFalse(K.handle(a, "can you turn on the lights for me"))
            self.assertFalse(K.handle(a, "what does a capacitor do"))


if __name__ == "__main__":
    unittest.main()
