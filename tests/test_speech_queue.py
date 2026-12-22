"""Later speech waits, and a finished task is not run again just to say it."""

from __future__ import annotations

import io
import time
import unittest
from contextlib import redirect_stdout

from silva.commands.speech_queue import (
    begin_task,
    deliver_speech,
    finish_task,
    handle_done_question,
    reset_for_tests,
)


class _Speaker:
    def __init__(self):
        self._speaking = False
        self._answering_user = True
        self.said: list[str] = []

    def say(self, text: str, **_kwargs) -> bool:
        self.said.append(text)
        return True


class SpeechQueueTests(unittest.TestCase):
    def setUp(self):
        reset_for_tests()

    def test_a_second_line_waits_until_the_first_finishes(self):
        assistant = _Speaker()
        spoken: list[str] = []

        def speak(owner, text: str, **_kwargs) -> None:
            owner._speaking = True
            spoken.append(text)
            if len(spoken) == 1:
                deliver_speech(owner, "I skimmed Make Your Own Generator from the link and saved it.", important=False, _speak=speak)
            owner._speaking = False

        deliver_speech(assistant, "You need these from the video: lithium cells.", important=True, _speak=speak)
        self.assertEqual(
            spoken,
            [
                "You need these from the video: lithium cells.",
                "I skimmed Make Your Own Generator from the link and saved it.",
            ],
        )

    def test_extra_lines_are_posted_and_not_run_again(self):
        assistant = _Speaker()
        spoken: list[str] = []
        task_id = begin_task("saving the link")
        finish_task(task_id, "I skimmed the generator and saved it.")

        def speak(owner, text: str, **_kwargs) -> None:
            owner._speaking = True
            spoken.append(text)
            if text == "first":
                for _ in range(4):
                    deliver_speech(
                        owner,
                        "I skimmed the generator and saved it.",
                        important=False,
                        task_id=task_id,
                        _speak=speak,
                    )
            owner._speaking = False

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            deliver_speech(assistant, "first", important=True, _speak=speak)
        self.assertEqual(spoken[0], "first")
        self.assertEqual(len(spoken), 4)
        self.assertIn("I skimmed the generator and saved it.", buffer.getvalue())
        before = list(spoken)
        handle_done_question(assistant, "did you do what i asked")
        self.assertIn("Yes.", assistant.said)
        self.assertEqual(spoken, before)

    def test_a_failed_task_runs_once_when_asked(self):
        assistant = _Speaker()
        ran: list[int] = []
        task_id = begin_task("saving the link")

        def rerun() -> None:
            ran.append(1)

        finish_task(task_id, "I couldn't read that link.", failed=True, rerun=rerun)
        handle_done_question(assistant, "did you finish it")
        handle_done_question(assistant, "did you finish it")
        time.sleep(0.1)
        self.assertEqual(ran, [1])
        self.assertIn("No. I'll finish it in the background.", assistant.said)
        self.assertIn("No. I didn't finish it, and I won't start it over on my own.", assistant.said)


if __name__ == "__main__":
    unittest.main()
