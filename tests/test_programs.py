"""Programs she makes: real program folders, progress, sleep-time review, expanding, opening, the silva_link bridge."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from silva.memory import tasks


class _A:
    def __init__(self, asleep=False):
        self._asleep = asleep
        self.said = []

    def say(self, line, **_k):
        self.said.append(line)


class ProgramTests(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp())
        self.d = d
        self.patches = [mock.patch.object(tasks, "TASK_DIR", d / "tasks"), mock.patch.object(tasks, "TASKS_FILE", d / "tasks" / "tasks.json"),
                        mock.patch.object(tasks, "KEEP_DIR", d / "my_programs"), mock.patch.object(tasks, "_TIMES", d / "tasks" / "times.json"),
                        mock.patch.object(tasks, "BRIDGE", d / "bridge")]
        for p in self.patches:
            p.start()
        tasks._STATE.update(asking="", until=0.0, busy=False)

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def _task(self, **kw):
        task = {"id": "T1", "goal": "a program that counts my reps", "status": "working", "t": time.time(), "notes": [],
                "code": "print('reps: 3')\n", "tries": 2}
        task.update(kw)
        tasks._put(task)
        return task

    def test_progress_says_try_percent_and_time(self):
        self._task(phase="writing", attempt=2, max_tries=6, phase_t=time.time() - 30, error="NameError: x is not defined")
        line = tasks.progress_line()
        self.assertIn("try 2 of up to 6", line)
        self.assertRegex(line, r"\d+%")
        self.assertIn("NameError", line)
        self._task(status="stuck", error="Traceback\nZeroDivisionError: division by zero")
        self.assertIn("ZeroDivisionError", tasks.progress_line())

    def test_finished_while_asleep_waits_for_review(self):
        task = self._task()
        a = _A(asleep=True)
        with mock.patch("silva.screen_link.send"):
            tasks._show(a, task, "reps: 3")
        self.assertEqual(a.said, [])  # she doesn't wake you
        self.assertEqual(tasks.get("T1")["status"], "review")
        self.assertIn("While I slept", tasks.review_note())
        self.assertEqual(tasks.review_note(), "")  # told once
        self.assertTrue(tasks.answer(_A(), "yes"))

    def test_keep_makes_a_real_program_with_versions(self):
        task = self._task(status="review")
        main = tasks.keep(task)
        folder = main.parent
        self.assertEqual(folder.name, "counts_my_reps")
        for name in ("main.py", "silva_view.py", "silva_link.py", "README.txt", "program.json", "Open Counts My Reps.bat"):
            self.assertTrue((folder / name).exists(), name)
        main.write_text("print('reps: 3')  # my own edit\n", encoding="utf-8")
        with mock.patch.object(tasks.threading, "Thread"):
            t2 = tasks.start(_A(), "show the count on the glass window", base="counts_my_reps")
        self.assertIn("my own edit", t2["base_code"])
        self.assertEqual(t2["version"], 2)
        t2.update(code="print('v2')\n", status="review")
        tasks.keep(t2)
        self.assertTrue((folder / "versions" / "v1.py").read_text().count("my own edit"))
        self.assertEqual(json.loads((folder / "program.json").read_text())["version"], 2)

    def test_open_by_name_needs_most_of_the_name(self):
        tasks.keep(self._task(status="review"))
        with mock.patch.object(tasks, "open_program", return_value=True) as op:
            self.assertTrue(tasks.handle_programs(_A(), "open my rep counter program"))
            self.assertFalse(tasks.handle_programs(_A(), "open the glass window"))
            self.assertTrue(tasks.handle_programs(_A(), "open counts my reps"))
        self.assertEqual(op.call_count, 2)

    def test_how_long(self):
        self._task(phase="testing", attempt=1, max_tries=6, phase_t=time.time())
        a = _A()
        self.assertTrue(tasks.handle_programs(a, "how long will it take"))
        self.assertIn("try 1", a.said[-1])

    def test_link_bridge_say_and_ask(self):
        import importlib.util
        import os
        import threading

        (self.d / "lib").mkdir()
        (self.d / "lib" / "silva_link.py").write_text(tasks.LINK_HELPER, encoding="utf-8")
        a = _A()
        tasks._BRIDGE.update(thread=None, assistant=None)
        with mock.patch.dict(os.environ, {"SILVA_BRIDGE_DIR": str(self.d / "bridge")}):
            spec = importlib.util.spec_from_file_location("silva_link", self.d / "lib" / "silva_link.py")
            sl = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(sl)
            tasks.bridge(a)
            sl.say("ten reps")
            answer = sl.ask("how are you", timeout=5)
        self.assertTrue(answer)
        deadline = time.time() + 3
        while "ten reps" not in a.said and time.time() < deadline:
            time.sleep(0.1)
        self.assertIn("ten reps", a.said)
        self.assertIsInstance(threading.active_count(), int)


class FromTutorTests(ProgramTests):
    """"make it a program": the coding tutor's code (the text box) becomes a real program in my_programs."""

    def _answer(self, body):
        tutor = self.d / "cfg" / "code_tutor"
        tutor.mkdir(parents=True, exist_ok=True)
        (tutor / "latest.md").write_text(body, encoding="utf-8")
        return mock.patch.object(tasks, "CONFIG_DIR", self.d / "cfg")

    def test_finds_the_python_code_and_name(self):
        body = ("# Question\n\ncan you make me a program to count my reps\n\n# Answer\n\nInstall it:\n```bash\npip install x\n```\n"
                "Here it is:\n```python\nimport time\nprint('reps: 3')\n```\nSave it as `rep_counter.py`.\n")
        with self._answer(body):
            question, code, hint = tasks.tutor_code()
        self.assertIn("count my reps", question)
        self.assertIn("print('reps: 3')", code)
        self.assertNotIn("pip install", code)
        self.assertEqual(hint, "rep_counter")

    def test_make_it_a_program_tests_first_and_waits_for_yes(self):
        body = "# Question\n\nmake me a tip calculator\n\n# Answer\n\n```python\nprint('reps: 3')\n```\nSave it as `rep_counter.py`.\n"
        a = _A()
        with self._answer(body), mock.patch("silva.screen_link.send"), mock.patch.object(tasks, "_missing_modules", return_value=[]), \
                mock.patch.object(tasks.threading, "Thread") as thread:
            self.assertTrue(tasks.make_from_tutor(a, "okay make it a program"))
            target = thread.call_args.kwargs["args"]
            tasks.work(*target)
            folder = self.d / "my_programs" / "rep_counter"
            self.assertFalse(folder.exists())  # test mode only
            self.assertTrue(any("test mode" in line for line in a.said))
            self.assertTrue(tasks.answer(a, "yes"))
        self.assertTrue((folder / "main.py").exists())
        self.assertTrue((folder / "Open Rep Counter.bat").exists())

    def test_mouse_programs_are_checked_not_run(self):
        body = "# Question\n\nclick for me\n\n# Answer\n\n```python\nimport pyautogui\npyautogui.click(1, 1)\n```\n"
        a = _A()
        with self._answer(body), mock.patch("silva.screen_link.send"), mock.patch.object(tasks, "_missing_modules", return_value=["pyautogui"]), \
                mock.patch.object(tasks.threading, "Thread") as thread, mock.patch.object(tasks, "_run") as run:
            tasks.make_from_tutor(a, "make it a program called clicker")
            tasks.work(*thread.call_args.kwargs["args"])
            self.assertTrue(any("didn't test-run" in line for line in a.said))
            tasks.answer(a, "yes")
        run.assert_not_called()  # never takes over your mouse during a test
        folder = self.d / "my_programs" / "clicker"
        self.assertTrue((folder / "Install what it needs.bat").exists())

    def test_no_recent_answer_leaves_it_alone(self):
        with mock.patch.object(tasks, "CONFIG_DIR", self.d / "nothing"):
            self.assertFalse(tasks.make_from_tutor(_A(), "make it a program"))

    def test_progress_is_name_and_0_to_100(self):
        self._task(phase="writing", attempt=1, max_tries=6, phase_t=time.time() - 30, slug_hint="rep_counter", tries=0)
        with mock.patch("silva.screen_link.send") as send:
            line = tasks.progress_line()
        self.assertRegex(line, r"^Rep Counter: \d{1,2}%")
        self.assertIn("Rep Counter", send.call_args.kwargs["text"])
        self.assertEqual(tasks.overall_pct({"status": "review"}), 100)


class BuildTalkTests(ProgramTests):
    """"I'm building a program", watching her, changes mid-build, and "what percent" in his own words."""

    def test_building_without_details_asks_then_starts(self):
        a = _A()
        with mock.patch.object(tasks, "start") as start:
            self.assertTrue(tasks.handle_speech(a, "I'm building a program"))
            self.assertIn("What should it do", a.said[-1])
            self.assertTrue(tasks.handle_speech(a, "it should count how many times I blink"))
        self.assertIn("count how many times i blink", start.call_args.args[1])

    def test_building_with_details_starts(self):
        a = _A()
        with mock.patch.object(tasks, "start") as start:
            self.assertTrue(tasks.handle_speech(a, "help me build an app to track my sleep"))
        self.assertIn("track my sleep", start.call_args.args[1])

    def test_change_mid_build_reaches_the_worker(self):
        task = self._task(phase="writing", attempt=1, max_tries=6, phase_t=time.time(), tries=0)
        tasks._RUNNING[task["id"]] = task
        try:
            a = _A()
            self.assertTrue(tasks.handle_speech(a, "can you make the background blue in it"))
            self.assertIn("make the background blue in it", task["notes"])
        finally:
            tasks._RUNNING.clear()

    def test_percent_in_his_words(self):
        self._task(phase="writing", attempt=1, max_tries=6, phase_t=time.time() - 10, tries=0, slug_hint="sleep_tracker")
        for line in ("what is the percentage of it", "what is the percentage of the program that you are making",
                     "are you making the program"):
            a = _A()
            with mock.patch("silva.screen_link.send"):
                self.assertTrue(tasks.handle_speech(a, line), line)
            self.assertRegex(a.said[-1], r"^Sleep Tracker: \d+%")

    def test_a_long_description_stays_one_task(self):
        from silva.conversation.multi_task import split

        self.assertEqual(split("make a program where i can touch things on the mirror and when it goes in front of me it's see through"), [])
        self.assertEqual(split("close the mirror and your eyes"), ["close the mirror", "close your eyes"])

    def test_changes_are_built_in_before_showing(self):
        task = self._task(status="working", tries=0, code="", notes=[])
        a = _A()
        calls = []

        def write(goal, prev, err, notes, base="", live=None):
            calls.append(list(notes))
            if len(calls) == 1:
                tasks.add_change("make it say hi")
            return "print('ok')\n"

        with mock.patch.object(tasks, "_write", side_effect=write), mock.patch.object(tasks, "_run", return_value=(True, "ok")), \
                mock.patch.object(tasks, "_show") as show, mock.patch("silva.screen_link.send"), \
                mock.patch.object(tasks, "is_vision_goal", return_value=False):
            tasks._RUNNING.clear()
            orig = tasks.add_change
            tasks.work(a, task)
        self.assertEqual(calls[-1], ["make it say hi"])  # the second try had your change
        show.assert_called_once()
        self.assertTrue(any("Your change" in line for _t, line in task["log"]))
        del orig
