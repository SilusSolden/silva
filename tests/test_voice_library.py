"""Voice library stores wav references and keeps Edge as the default voice."""

from __future__ import annotations

import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

from silva.media.voice_coqui import apply_pitch, render_from_model
from silva.media.voice_library import (
    active_speak_engine,
    add_voice_samples,
    add_wav_file,
    choice_for,
    describe_user,
    reference_wavs,
    save_choice,
    save_style,
    set_library_root,
    style_values,
)
from silva.media.voice_library_phrases import match_voice_library_speech


class _FakeCoqui:
    def __init__(self) -> None:
        self.kwargs = {}

    def tts(self, **kwargs):
        self.kwargs = kwargs
        return np.full(80, 0.25, dtype=np.float32)


class VoiceLibraryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        set_library_root(Path(self.tmp.name))

    def tearDown(self) -> None:
        set_library_root(None)
        self.tmp.cleanup()

    def test_each_user_keeps_their_own_voice(self) -> None:
        first = add_voice_samples("Kevin", np.linspace(-0.2, 0.2, 400), 22050, "kevin")
        second = add_voice_samples("Guest", np.linspace(-0.1, 0.1, 400), 22050, "guest")
        save_choice("kevin", {"engine": "coqui", "voice_ids": [first["id"], second["id"]], "style": "calm"})
        save_choice("guest", {"engine": "pyttsx3", "voice_ids": [second["id"]], "style": "natural"})
        save_choice("admin", {"engine": "edge", "voice_ids": [], "style": "bright"})
        self.assertEqual(active_speak_engine("kevin"), "coqui")
        self.assertEqual(active_speak_engine("guest"), "pyttsx3")
        self.assertEqual(active_speak_engine("admin"), "edge")
        self.assertEqual(choice_for("nobody")["engine"], "edge")
        paths = reference_wavs("kevin")
        self.assertEqual(len(paths), 2)
        with wave.open(str(paths[0]), "rb") as handle:
            self.assertEqual(handle.getnchannels(), 1)

    def test_render_uses_the_wavs_as_references_only(self) -> None:
        folder = Path(self.tmp.name)
        source = folder / "stereo.wav"
        stereo = np.column_stack((np.full(200, 0.4), np.full(200, -0.2))).astype(np.float32)
        frames = (stereo.reshape(-1) * 32767).astype(np.int16).tobytes()
        with wave.open(str(source), "wb") as handle:
            handle.setnchannels(2)
            handle.setsampwidth(2)
            handle.setframerate(22050)
            handle.writeframes(frames)
        stored = add_wav_file(source, "Together", "kevin")
        other = add_voice_samples("Other", np.full(200, 0.05), 22050, "kevin")
        model = _FakeCoqui()
        wavs = [folder / "wavs" / f"{stored['id']}.wav", folder / "wavs" / f"{other['id']}.wav"]
        samples, rate = render_from_model(
            model,
            "Hello from the library",
            wavs,
            {"speed": 0.92, "temperature": 0.4, "pitch": 0.0},
        )
        self.assertEqual(rate, 24000)
        self.assertEqual(model.kwargs["speaker_wav"], [str(path) for path in wavs])
        self.assertTrue(np.allclose(samples, 0.25))
        with wave.open(str(wavs[0]), "rb") as handle:
            raw = np.frombuffer(handle.readframes(handle.getnframes()), dtype=np.int16)
        self.assertNotEqual(float(np.mean(raw)), float(np.mean(samples)))

    def test_styles_and_pitch(self) -> None:
        calm = style_values("calm")
        self.assertLess(calm["speed"], 1.0)
        save_style("Late night", 0.85, 0.35, -2.0)
        self.assertAlmostEqual(style_values("Late night")["pitch"], -2.0)
        source = np.linspace(-1.0, 1.0, 180, dtype=np.float32)
        self.assertTrue(np.allclose(apply_pitch(source, 0.0), source))
        self.assertFalse(np.allclose(apply_pitch(source, 3.0), source))

    def test_speech_switches_back(self) -> None:
        self.assertEqual(match_voice_library_speech("open the voice library").action, "open")
        self.assertEqual(match_voice_library_speech("open the coqui voice").action, "open")
        self.assertEqual(match_voice_library_speech("switch back to edge tts").action, "edge")
        self.assertEqual(match_voice_library_speech("use pyttsx3").action, "pyttsx3")
        self.assertEqual(match_voice_library_speech("use the coqui voice").action, "coqui")
        self.assertIsNone(match_voice_library_speech("what is coqui"))
        self.assertIsNone(match_voice_library_speech("hello there"))
        self.assertIn("chat rep", describe_user({"id": "sam", "name": "Sam", "role": "admin", "tier": 4}))


if __name__ == "__main__":
    unittest.main()
