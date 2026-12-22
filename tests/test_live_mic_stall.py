"""A frozen microphone (PC slept, mixer restarted) must be noticed and reopened, not listened to forever."""

import sys
import threading
import time
import types
import unittest
from unittest import mock


class _Stream:
    def __init__(self, freeze_after):
        self.reads, self.freeze_after = 0, freeze_after

    def read(self, n, exception_on_overflow=False):
        self.reads += 1
        if self.freeze_after is not None and self.reads > self.freeze_after:
            threading.Event().wait(30)  # a dead Windows stream: read never returns
        time.sleep(0.01)
        return b"\x01\x00" * n

    def stop_stream(self):
        pass

    def close(self):
        pass


def _fake_pyaudio(freeze_after):
    opened = []

    class PyAudio:
        def get_default_input_device_info(self):
            return {"defaultSampleRate": 16000}

        def get_device_info_by_index(self, i):
            return {"defaultSampleRate": 16000}

        def open(self, **kw):
            s = _Stream(freeze_after if not opened else None)  # only the first stream freezes
            opened.append(s)
            return s

        def terminate(self):
            pass

    return types.SimpleNamespace(PyAudio=PyAudio, paInt16=8), opened


def _live_mic():
    """silva.live_mic built on a plain AudioSource (the test stubs replace speech_recognition)."""
    import importlib

    sr = types.ModuleType("speech_recognition")
    sr.AudioSource = type("AudioSource", (), {})
    with mock.patch.dict(sys.modules, {"speech_recognition": sr}):
        sys.modules.pop("silva.live_mic", None)
        return importlib.import_module("silva.live_mic")


class LiveMicStallTests(unittest.TestCase):
    def test_frozen_stream_is_reopened(self):
        live_mic = _live_mic()

        fake, opened = _fake_pyaudio(freeze_after=5)
        with mock.patch.dict(sys.modules, {"pyaudio": fake}), \
                mock.patch.object(live_mic.LiveMic, "STALL_SECONDS", 0.5), \
                mock.patch("silva.live_mic._gain_and_meter", side_effect=lambda raw: raw):
            live_mic.stop()
            first = live_mic.get(None)
            self.assertTrue(first.alive)
            time.sleep(1.0)  # it froze after 5 blocks
            self.assertTrue(first.stalled)
            self.assertFalse(first.alive)
            second = live_mic.get(None)
            self.assertIsNot(first, second)
            self.assertTrue(live_mic.take_stall())
            self.assertFalse(live_mic.take_stall())  # only once
            time.sleep(0.3)
            self.assertTrue(second.alive)
            self.assertEqual(len(opened), 2)
            live_mic.stop()

    def test_working_mic_is_kept(self):
        live_mic = _live_mic()

        fake, opened = _fake_pyaudio(freeze_after=None)
        with mock.patch.dict(sys.modules, {"pyaudio": fake}), \
                mock.patch.object(live_mic.LiveMic, "STALL_SECONDS", 0.5), \
                mock.patch("silva.live_mic._gain_and_meter", side_effect=lambda raw: raw):
            live_mic.stop()
            first = live_mic.get(None)
            time.sleep(1.0)
            self.assertIs(live_mic.get(None), first)
            self.assertFalse(live_mic.take_stall())
            self.assertEqual(len(opened), 1)
            live_mic.stop()


if __name__ == "__main__":
    unittest.main()
