#!/usr/bin/env python3
"""Unit tests for the signal map (signals.py) and how selection uses it. No ffmpeg, Whisper
or model download needed.

    python3 tests/test_signals.py          (or: python3 -m pytest tests/test_signals.py)
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import select, signals  # noqa: E402

SR = 16000


def tone(freqs_and_seconds, harmonics=1, amp=0.3):
    """Concatenated tones, e.g. [(150, 3), (300, 3)]; `harmonics` > 1 makes a buzzy, voice-like wave."""
    out = []
    for f, secs in freqs_and_seconds:
        t = np.arange(int(SR * secs)) / SR
        out.append(sum(amp / h * np.sin(2 * np.pi * f * h * t) for h in range(1, harmonics + 1)))
    return np.concatenate(out).astype(np.float32)


def semis(f):
    return 12 * math.log2(f / 55.0)


def write_wav(path: Path, x: np.ndarray) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())


class PitchTest(unittest.TestCase):
    def test_pitch_jump(self):
        med, rng = signals.pitch_seconds(tone([(150, 3), (300, 3)]), SR)
        self.assertEqual(len(med), 6)
        for i in (0, 1, 2):
            self.assertAlmostEqual(med[i], semis(150), delta=0.3)
        for i in (4, 5):
            self.assertAlmostEqual(med[i], semis(300), delta=0.3)
        # A steady tone has (almost) no pitch range.
        self.assertLess(rng[1], 0.3)
        self.assertLess(rng[4], 0.3)
        z, r = signals.pitch_series(med, rng)
        self.assertTrue(all(z[i] < -0.5 for i in (0, 1)) and all(z[i] > 0.5 for i in (4, 5)))

    def test_harmonic_rich_voice_no_octave_error(self):
        med, _ = signals.pitch_seconds(tone([(120, 2)], harmonics=6), SR)
        self.assertAlmostEqual(med[1], semis(120), delta=0.3)

    def test_yin_frame_values(self):
        f0 = signals.yin(tone([(200, 1)]), SR)
        self.assertGreater(len(f0), 10)
        self.assertTrue(np.all(np.abs(f0[~np.isnan(f0)] - 200) < 2))

    def test_silence_and_noise_are_unvoiced(self):
        med, rng = signals.pitch_seconds(np.zeros(SR * 2, np.float32), SR)
        self.assertTrue(np.all(np.isnan(med)))
        noise = np.random.default_rng(0).normal(0, 0.2, SR * 2).astype(np.float32)
        med, _ = signals.pitch_seconds(noise, SR)
        self.assertGreaterEqual(int(np.isnan(med).sum()), 1)
        z, r = signals.pitch_series(np.array([np.nan, 10.0, 20.0]), np.array([np.nan, 1.0, 2.0]))
        self.assertEqual(list(z), [0.0, -1.0, 1.0])  # unvoiced -> 0; voiced z over voiced only
        self.assertEqual(list(r), [0.0, 1.0, 2.0])

    def test_pitch_from_wav_blocks(self):
        # 70 s spans two 60 s blocks; the jump at 62 s must land in the right seconds.
        with tempfile.TemporaryDirectory() as d:
            wav = Path(d) / "a.wav"
            write_wav(wav, tone([(150, 62), (300, 8)]))
            z, rng = signals.pitch_from_wav(wav, 70)
        self.assertEqual(len(z), 70)
        self.assertTrue(z[30] < 0 < z[65])
        self.assertTrue(z[59] < 0 and z[60] < 0)


class SpeechRateTest(unittest.TestCase):
    @staticmethod
    def words(per_second):
        out = []
        for s, k in enumerate(per_second):
            for j in range(k):
                a = s + j / max(k, 1)
                out.append({"start": a, "end": a + 0.8 / max(k, 1), "word": "w"})
        return out

    def test_rolling_rate(self):
        # 1 word/s for seconds 0-4, then 4 words/s for 5-9 (video starts at 100 s).
        w = [{**x, "start": x["start"] + 100, "end": x["end"] + 100} for x in self.words([1] * 5 + [4] * 5)]
        rate, z = signals.speech_rate(w, 100.0, 10)
        expect = [2 / 3, 1, 1, 1, 2, 3, 4, 4, 4, 8 / 3]  # centered 3 s mean, zero beyond the ends
        np.testing.assert_allclose(rate, expect, atol=1e-9)
        self.assertTrue(z[7] > 1.0 and z[2] < -0.5)

    def test_silence_is_zero_not_negative(self):
        rate, z = signals.speech_rate(self.words([0, 0, 0, 2, 2, 2, 0, 0, 0, 0]), 0.0, 10)
        self.assertEqual(rate[8], 0.0)
        self.assertEqual(z[8], 0.0)

    def test_words_outside_window_ignored(self):
        rate, _ = signals.speech_rate([{"start": 50, "end": 50.5}, {"start": -3, "end": -2}], 0.0, 10)
        self.assertEqual(rate.sum(), 0.0)


class OtherSignalsTest(unittest.TestCase):
    def test_energy_z(self):
        z = signals.energy_z({"db": [-20, -20, -10, -30, -100]}, 6)
        # voiced: -20, -20, -10, -30 -> mean -20, std sqrt(50)
        self.assertAlmostEqual(z[2], 10 / math.sqrt(50))
        self.assertAlmostEqual(z[3], -10 / math.sqrt(50))
        self.assertEqual((z[4], z[5]), (-3.0, -3.0))  # silence and missing seconds clip to -3
        self.assertIsNone(signals.energy_z({}, 5))

    def test_per_second_and_events(self):
        p = signals.per_second(np.array([0.1, 0.9, 0.2, 0.5]), 6)
        # second i = max(window i-1, window i)
        np.testing.assert_allclose(p, [0.1, 0.9, 0.9, 0.5, 0.5, 0.0])
        ev = signals.runs_to_events(p, 100.0, "laughter", 0.5)
        self.assertEqual(ev, [{"t": 101.0, "dur": 4.0, "type": "laughter", "conf": 0.9}])

    def test_event_probs_groups(self):
        def run(batch):
            out = np.zeros((len(batch), 527))
            out[:, 18] = 0.7   # Giggle -> laughter
            out[:, 67] = 0.2   # Applause
            out[:, 63] = 0.4   # Clapping -> applause takes the max
            return out
        p = signals.event_probs(np.zeros((40, 10)), run)
        self.assertEqual(len(p["laughter"]), 40)
        self.assertAlmostEqual(p["laughter"][0], 0.7)
        self.assertAlmostEqual(p["applause"][39], 0.4)
        self.assertAlmostEqual(p["music"][0], 0.0)

    def test_parse_scdet(self):
        lines = [
            "[Parsed_metadata_2 @ 0x1] frame:0    pts:0       pts_time:0",
            "[Parsed_metadata_2 @ 0x1] lavfi.scd.mafd=2.000",
            "[Parsed_metadata_2 @ 0x1] lavfi.scd.score=0.000",
            "[Parsed_metadata_2 @ 0x1] frame:1    pts:512     pts_time:0.5",
            "[Parsed_metadata_2 @ 0x1] lavfi.scd.mafd=4.000",
            "[Parsed_metadata_2 @ 0x1] lavfi.scd.score=1.000",
            "[Parsed_metadata_2 @ 0x1] frame:2    pts:1024    pts_time:1.25",
            "[Parsed_metadata_2 @ 0x1] lavfi.scd.mafd=30.000",
            "[Parsed_metadata_2 @ 0x1] lavfi.scd.score=25.000",
            "[Parsed_metadata_2 @ 0x1] lavfi.scd.time=1.25",
        ]
        cuts, motion = signals.parse_scdet(lines, 60.0, 3, threshold=10)
        self.assertEqual(cuts, [{"t": 61.25, "type": "scene_cut", "conf": 0.5}])
        np.testing.assert_allclose(motion, [3.0, 30.0, 0.0])


class ModelDownloadTest(unittest.TestCase):
    def test_bad_checksum_is_rejected(self):
        import requests

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def raise_for_status(self):
                pass

            def iter_content(self, n):
                yield b"not the model"

        saved_get, saved_dir = requests.get, signals._data_dir
        with tempfile.TemporaryDirectory() as d:
            requests.get = lambda *a, **k: Resp()
            signals._data_dir = lambda: Path(d)
            try:
                spec = {**signals.AUDIO_MODEL, "file": "m.onnx"}
                with self.assertRaises(signals.Unavailable):
                    signals.ensure_model(spec)
                self.assertEqual(list((Path(d) / "models").iterdir()), [])
                good = {**spec, "sha256": hashlib.sha256(b"not the model").hexdigest(), "size": 13}
                path = signals.ensure_model(good)
                self.assertTrue(path.exists())
            finally:
                requests.get, signals._data_dir = saved_get, saved_dir


class BuildSignalsTest(unittest.TestCase):
    META = {"window": [10.0, 40.0], "video": None}
    WORDS = [{"start": 10 + i * 0.5, "end": 10.3 + i * 0.5, "word": "w"} for i in range(50)]
    LOUD = {"offset": 10.0, "db": [-20.0] * 30}

    def test_keys_layout_and_cache(self):
        calls = []
        saved = signals.speech_rate

        def counting(*a, **k):
            calls.append(1)
            return saved(*a, **k)

        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            wav = folder / "audio.wav"
            write_wav(wav, tone([(150, 30)]))
            cfg = {"signals": {"audio_events": False, "scene_cuts": True}, "_profile": {"name": "lite"}}
            signals.speech_rate = counting
            try:
                data = signals.build_signals(folder, self.META, cfg, self.WORDS, self.LOUD, wav)
                saved_json = json.loads((folder / "signals.json").read_text(encoding="utf-8"))
                self.assertEqual(saved_json["version"], signals.SIGNALS_VERSION)
                self.assertEqual((data["hop"], data["start"], data["seconds"]), (1.0, 10.0, 30))
                for k in ("speech_rate", "speech_rate_z", "pitch_z", "pitch_range", "energy_z"):
                    self.assertEqual(len(data["series"][k]), 30, k)
                self.assertIn("lite", data["skipped"]["audio_events"])
                self.assertIn("transcript text", data["skipped"]["audio_events"])
                self.assertEqual(data["skipped"]["scene_cuts"], "no video file")
                self.assertEqual(len(calls), 1)
                signals.build_signals(folder, self.META, cfg, self.WORDS, self.LOUD, wav)
                self.assertEqual(len(calls), 1, "same inputs -> cached")
                signals.build_signals(folder, self.META, cfg, self.WORDS[:-5], self.LOUD, wav)
                self.assertEqual(len(calls), 2, "changed transcript -> speech rate redone")
                signals.build_signals(folder, {**self.META, "window": [10.0, 35.0]}, cfg, self.WORDS, self.LOUD, wav)
                self.assertEqual(len(calls), 3, "changed window -> redone")
            finally:
                signals.speech_rate = saved

    def test_failing_signal_never_stops_prepare(self):
        saved = signals.audio_events

        def boom(*a, **k):
            raise RuntimeError("model exploded")

        signals.audio_events = boom
        try:
            with tempfile.TemporaryDirectory() as d:
                wav = Path(d) / "audio.wav"
                write_wav(wav, tone([(150, 30)]))
                data = signals.build_signals(Path(d), self.META, {"signals": {}}, self.WORDS, self.LOUD, wav)
            self.assertIn("error", data["skipped"]["audio_events"])
            self.assertIn("pitch_z", data["series"])
        finally:
            signals.audio_events = saved

    def test_disabled(self):
        with tempfile.TemporaryDirectory() as d:
            data = signals.build_signals(Path(d), self.META, {"signals": {"enabled": False}}, self.WORDS, None, None)
        self.assertEqual(data["series"], {})


def sig(n=60, start=0.0, **series):
    s = {k: list(v) for k, v in series.items()}
    return {"version": 1, "hop": 1.0, "start": start, "seconds": n, "series": s, "events": [], "skipped": {}}


class SelectionTest(unittest.TestCase):
    TRANSCRIPT = {"segments": [{"words": [
        {"start": 1.0, "end": 1.4, "word": "Hello"}, {"start": 1.5, "end": 2.0, "word": "there."},
        {"start": 20.0, "end": 20.5, "word": "Big"}, {"start": 20.6, "end": 21.0, "word": "news."},
        {"start": 40.0, "end": 40.5, "word": "Haha"}, {"start": 40.6, "end": 41.0, "word": "yes."}]}]}

    def test_marks(self):
        z = [0.0] * 60
        fast = list(z)
        fast[20] = fast[21] = 2.0
        s = sig(speech_rate_z=fast, pitch_z=fast, laughter=z)
        s["events"] = [{"t": 1.0, "dur": 1.0, "type": "laughter", "conf": 0.8},
                       {"t": 20.5, "dur": 1.0, "type": "applause", "conf": 0.9},
                       {"t": 21.0, "type": "scene_cut", "conf": 0.6}]
        lines = select.transcript_lines(self.TRANSCRIPT, {"peaks": []}, signals=s)
        marks = {round(ln["start"]): ln["marks"] for ln in lines}
        self.assertEqual(marks[1], ["😂 LAUGH"])                                  # from the model
        self.assertEqual(marks[20], ["👏 APPLAUSE", "⚡ FAST", "↑ PITCH", "✂ CUT"])
        self.assertEqual(marks[40], ["😂 LAUGH"])                                 # text fallback kept

    def test_old_marks_without_signals(self):
        lines = select.transcript_lines(self.TRANSCRIPT, {"peaks": [20.0]})
        self.assertEqual([ln["marks"] for ln in lines], [[], ["🔊 LOUD"], ["😂 LAUGH"]])

    def test_weights_dict_covers_features(self):
        sv = signals.SignalView(sig(speech_rate_z=[0] * 60, pitch_z=[0] * 60, pitch_range=[1] * 60,
                                    energy_z=[0] * 60, motion=[1] * 60, music=[0] * 60))
        for k in select.signal_features(sv, 0, 30):
            self.assertIn(k, select.HEURISTIC_WEIGHTS)

    def test_signals_move_the_heuristic(self):
        sents = []
        t = 0.0
        for i in range(30):  # 30 identical, neutral 4 s sentences
            ws = []
            for w in "this is a plain sentence about things.".split():
                ws.append({"start": round(t, 2), "end": round(t + 0.35, 2), "word": w})
                t += 0.45
            sents.append({"words": ws})
            t += 0.5
        tr = {"segments": sents}
        cfg = {"min_seconds": 20, "max_seconds": 30}
        n = int(t) + 2
        base = select.heuristic_pick(tr, {"peaks": []}, cfg, 1)
        self.assertEqual(base, select.heuristic_pick(tr, {"peaks": []}, cfg, 1, sig(n)))  # empty map = no change
        s = sig(n, pitch_z=[3.0 if 80 <= i < 100 else 0.0 for i in range(n)], laughter=[0.0] * n)
        s["events"] = [{"t": 85.0, "dur": 3.0, "type": "applause", "conf": 0.9}]
        got = select.heuristic_pick(tr, {"peaks": []}, cfg, 1, s)[0]
        self.assertTrue(got["start"] <= 85 < got["end"], got)
        self.assertIn("applause", got["reason"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
