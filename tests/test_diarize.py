#!/usr/bin/env python3
"""Unit tests for speaker diarization (diarize.py) and how the transcript and signals use it.
Fake embeddings only: no model download, ffmpeg or Whisper needed.

    python3 tests/test_diarize.py          (or: python3 -m pytest tests/test_diarize.py)
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import diarize, select, signals  # noqa: E402

SR = 16000
RNG = np.random.default_rng(7)
DIM = 256


def voices(k: int) -> np.ndarray:
    """k random, nearly orthogonal 'voice' directions."""
    return diarize._normalise(RNG.normal(size=(k, DIM)))


def noisy(v: np.ndarray, noise: float = 0.7) -> np.ndarray:
    """An embedding of voice v from a short window: cosine ~0.6-0.8 to the voice itself."""
    return v + noise * RNG.normal(size=DIM) / np.sqrt(DIM)


def words_for(script: list[tuple[int, float, float]], wps: float = 2.5) -> tuple[list[dict], list[int]]:
    """[(speaker, start, end)] -> evenly spaced fake words + the true speaker per word."""
    words, truth = [], []
    for spk, a, b in script:
        n = max(1, int((b - a) * wps))
        step = (b - a) / n
        for i in range(n):
            words.append({"start": round(a + i * step, 3), "end": round(a + (i + 0.8) * step, 3), "word": f"w{len(words)}"})
            truth.append(spk)
    return words, truth


def fake_embedder(script, vs):
    """emb_fn for diarize_words: each window gets a noisy copy of the voice that talks most in it."""
    def fn(windows):
        out = []
        for a, b in windows:
            best = max(script, key=lambda s: min(b, s[2]) - max(a, s[1]))
            out.append(noisy(vs[best[0]]))
        return np.array(out)
    return fn


class FeatureTest(unittest.TestCase):
    def test_fbank_shape_and_pitch(self):
        t = np.arange(SR // 2) / SR
        x = np.concatenate([np.sin(2 * np.pi * 300 * t), np.sin(2 * np.pi * 3000 * t)]).astype(np.float32) * 0.3
        f = diarize.fbank(x)
        self.assertEqual(f.shape, (98, 80))  # 1 + (16000 - 400) // 160 frames
        self.assertEqual(f.dtype, np.float32)
        self.assertAlmostEqual(float(np.abs(f.mean(axis=0)).max()), 0.0, places=3)  # mean-normalised
        # The strongest mel bin follows the tone: low in the first half, high in the second.
        self.assertLess(np.argmax(f[10]), 30)
        self.assertGreater(np.argmax(f[80]), 50)
        banks = diarize.mel_banks()
        self.assertEqual(banks.shape, (80, 257))
        hz = np.arange(257) * SR / 512
        self.assertLess(hz[np.argmax(banks[10])], hz[np.argmax(banks[60])])
        self.assertEqual(diarize.fbank(np.zeros(100, np.float32)).shape, (0, 80))


class RegionTest(unittest.TestCase):
    def test_regions_and_windows(self):
        ws = [{"start": 0.0, "end": 0.5}, {"start": 0.7, "end": 1.2}, {"start": 3.0, "end": 3.3},
              {"start": 5.0, "end": 9.5}]
        self.assertEqual(diarize.speech_regions(ws), [[0.0, 1.2], [3.0, 3.3], [5.0, 9.5]])
        wins = diarize.make_windows(diarize.speech_regions(ws))
        self.assertIn((0.0, 1.2), wins)                        # short region = one window
        self.assertFalse(any(a == 3.0 for a, _ in wins))       # 0.3 s island: too short
        long = [w for w in wins if w[0] >= 5.0]
        self.assertEqual(long[0], (5.0, 7.0))
        self.assertEqual(long[-1], (7.5, 9.5))                 # last window flush with the end
        self.assertTrue(all(abs((b - a) - 2.0) < 1e-9 for a, b in long))


class ClusterTest(unittest.TestCase):
    def test_finds_the_number_of_speakers(self):
        vs = voices(3)
        lab_true = RNG.integers(0, 3, 150)
        emb = np.array([noisy(vs[k]) for k in lab_true])
        lab = diarize.cluster(emb)
        self.assertEqual(len(set(lab)), 3)
        # Same partition as the truth (labels are renumbered by first appearance).
        self.assertEqual(len({(a, b) for a, b in zip(lab_true, lab)}), 3)

    def test_one_speaker_stays_one(self):
        vs = voices(1)
        emb = np.array([noisy(vs[0]) for _ in range(80)])
        self.assertEqual(set(diarize.cluster(emb)), {0})

    def test_forced_count(self):
        vs = voices(3)
        emb = np.array([noisy(vs[k % 3]) for k in range(60)])
        self.assertEqual(len(set(diarize.cluster(emb, n_speakers=2))), 2)
        self.assertEqual(len(set(diarize.agglomerative(emb, n_clusters=5))), 5)

    def test_long_videos_are_sampled_then_assigned(self):
        vs = voices(2)
        lab_true = np.array([(i // 40) % 2 for i in range(2000)])
        emb = np.array([noisy(vs[k]) for k in lab_true])
        lab = diarize.cluster(emb, max_items=200)
        self.assertEqual(len(lab), 2000)
        agree = max(np.mean(lab == lab_true), np.mean(lab == 1 - lab_true))
        self.assertGreater(agree, 0.98)

    def test_tiny_clusters_fold_into_real_speakers(self):
        vs = voices(3)
        emb = np.array([noisy(vs[k]) for k in [0] * 60 + [1] * 60 + [2] * 2])
        lab = diarize.cluster(emb)
        self.assertEqual(len(set(lab)), 2)  # the 2-window "speaker" (a cough, a laugh) is gone


class WordsTest(unittest.TestCase):
    def test_conversation(self):
        script = [(0, 0.0, 12.0), (1, 12.4, 20.0), (0, 20.3, 31.0), (2, 31.5, 40.0), (1, 40.2, 52.0)]
        words, truth = words_for(script)
        res = diarize.diarize_words(words, fake_embedder(script, voices(3)))
        self.assertEqual(res["count"], 3)
        self.assertEqual(len(res["words"]), len(words))
        names = {0: "S1", 1: "S2", 2: "S3"}  # numbered by first appearance
        acc = np.mean([names[t] == h for t, h in zip(truth, res["words"])])
        self.assertGreater(acc, 0.9)
        self.assertEqual([t["speaker"] for t in res["turns"]], ["S1", "S2", "S1", "S3", "S2"])
        self.assertAlmostEqual(res["turns"][1]["start"], 12.4, delta=1.0)

    def test_no_speech(self):
        self.assertEqual(diarize.diarize_words([], lambda w: np.zeros((0, DIM)))["count"], 0)

    def test_smoothing_and_naming(self):
        ws = [{"start": i * 0.3, "end": i * 0.3 + 0.25} for i in range(10)]
        self.assertEqual(diarize.smooth_labels(ws, [0, 0, 0, 0, 1, 0, 0, 0, 0, 0]), [0] * 10)  # one-word flip
        kept = diarize.smooth_labels(ws, [0, 0, 1, 1, 1, 1, 1, 0, 0, 0])                    # 1.4 s run: real
        self.assertEqual(kept.count(1), 5)
        self.assertEqual(diarize.name_speakers([3, 3, 0, 3, 1]), ["S1", "S1", "S2", "S1", "S3"])
        turns = diarize.to_turns(ws[:4], ["S1", "S1", "S2", "S2"])
        self.assertEqual(turns, [{"start": 0.0, "end": 0.55, "speaker": "S1"},
                                 {"start": 0.6, "end": 1.15, "speaker": "S2"}])

    def test_word_labels_without_windows(self):
        wins = [(0.0, 2.0), (1.0, 3.0), (10.0, 12.0)]
        ws = [{"start": 0.2, "end": 0.5}, {"start": 2.6, "end": 2.9}, {"start": 6.0, "end": 6.2},
              {"start": 11.0, "end": 11.3}]
        self.assertEqual(diarize.word_labels(ws, wins, [0, 0, 1]), [0, 0, 0, 1])

    def test_turn_rate(self):
        turns = [{"start": float(t), "end": t + 1.5, "speaker": "S1" if i % 2 == 0 else "S2"}
                 for i, t in enumerate(range(0, 40, 2))] + [{"start": 41.0, "end": 100.0, "speaker": "S2"}]
        r = diarize.turn_rate(turns, 0.0, 100)
        self.assertEqual(len(r), 100)
        self.assertGreater(r[20], 20)       # a change every 2 s = ~30 per minute
        self.assertEqual(r[80], 0.0)        # one long turn = no changes


class ConfigTest(unittest.TestCase):
    def test_wanted(self):
        lite, normal = {"name": "lite"}, {"name": "normal"}
        self.assertTrue(diarize.wanted({"_profile": normal})[0])                       # default auto
        self.assertFalse(diarize.wanted({"diarization": "auto", "_profile": lite})[0])
        self.assertTrue(diarize.wanted({"diarization": "on", "_profile": lite})[0])
        self.assertTrue(diarize.wanted({"diarization": True, "_profile": lite})[0])    # YAML `on`
        self.assertFalse(diarize.wanted({"diarization": False, "_profile": normal})[0])  # YAML `off`
        self.assertFalse(diarize.wanted({"diarization": "off"})[0])


def write_wav(path: Path, seconds: float) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(np.zeros(int(SR * seconds), np.int16).tobytes())


class FilesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "clip folder"
        self.dir.mkdir()
        self.script = [(0, 0.0, 10.0), (1, 10.5, 20.0), (0, 20.4, 30.0)]
        self.words, _ = words_for(self.script)
        trans = {"segments": [{"start": 0, "end": 30, "text": "x", "words": self.words}]}
        (self.dir / "transcript.json").write_text(json.dumps(trans), encoding="utf-8")
        self.wav = self.dir / "audio.wav"
        write_wav(self.wav, 31)
        self.meta = {"window": [0.0, 31.0]}
        self.calls = 0
        self.vs = voices(2)
        emb = fake_embedder(self.script, self.vs)

        def fake_embed(wav, windows, offset, threads=2, progress=None, batch=32):
            self.calls += 1
            return emb(windows)
        self._orig = diarize.embed_windows
        diarize.embed_windows = fake_embed

    def tearDown(self):
        diarize.embed_windows = self._orig
        self.tmp.cleanup()

    def test_build_cache_and_merge(self):
        cfg = {"_profile": {"name": "normal"}}
        data = diarize.build_speakers(self.dir, self.meta, cfg, self.words, self.wav)
        self.assertEqual(data["count"], 2)
        self.assertTrue((self.dir / "speakers.json").exists())
        diarize.build_speakers(self.dir, self.meta, cfg, self.words, self.wav)
        self.assertEqual(self.calls, 1)                                  # cached
        diarize.build_speakers(self.dir, self.meta, dict(cfg, speakers=3), self.words, self.wav)
        self.assertEqual(self.calls, 2)                                  # `speakers` is in the key
        diarize.build_speakers(self.dir, self.meta, cfg, self.words, self.wav)
        tr = diarize.load_transcript(self.dir)
        ws = [w for s in tr["segments"] for w in s["words"]]
        self.assertTrue(all(w.get("speaker") in ("S1", "S2") for w in ws))
        self.assertEqual(ws[0]["speaker"], "S1")
        self.assertEqual(ws[-1]["speaker"], "S1")
        raw = json.loads((self.dir / "transcript.json").read_text(encoding="utf-8"))
        self.assertNotIn("speaker", raw["segments"][0]["words"][0])     # transcript.json untouched
        # A new transcript (different word times) makes the old speakers.json stale: ignored.
        raw["segments"][0]["words"][0]["end"] += 0.1
        (self.dir / "transcript.json").write_text(json.dumps(raw), encoding="utf-8")
        tr2 = diarize.load_transcript(self.dir)
        self.assertNotIn("speaker", tr2["segments"][0]["words"][0])

    def test_off_lite_and_failures_never_raise(self):
        self.assertIsNone(diarize.build_speakers(self.dir, self.meta, {"diarization": "off"}, self.words, self.wav))
        self.assertIsNone(diarize.build_speakers(self.dir, self.meta, {"_profile": {"name": "lite"}},
                                                 self.words, self.wav))
        self.assertEqual(self.calls, 0)

        def broken(*a, **k):
            raise signals.Unavailable("onnxruntime isn't installed")
        diarize.embed_windows = broken
        self.assertIsNone(diarize.build_speakers(self.dir, self.meta, {}, self.words, self.wav))

        def crash(*a, **k):
            raise RuntimeError("boom")
        diarize.embed_windows = crash
        self.assertIsNone(diarize.build_speakers(self.dir, self.meta, {}, self.words, self.wav))
        self.assertFalse((self.dir / "speakers.json").exists())

    def test_turn_rate_signal(self):
        data = diarize.build_speakers(self.dir, self.meta, {}, self.words, self.wav)
        cfg = {"signals": {"pitch": False, "audio_events": False, "scene_cuts": False}}
        sig = signals.build_signals(self.dir, self.meta, cfg, self.words, None, None, turns=data["turns"])
        self.assertEqual(len(sig["series"]["turn_rate"]), sig["seconds"])
        self.assertGreater(max(sig["series"]["turn_rate"]), 0)
        sig = signals.build_signals(self.dir, self.meta, cfg, self.words, None, None, turns=None)
        self.assertNotIn("turn_rate", sig["series"])
        self.assertIn("turn_rate", sig["skipped"])


class TranscriptTest(unittest.TestCase):
    def test_lines_break_and_prefix_on_speaker_change(self):
        ws = [{"start": 0.0, "end": 0.3, "word": "Hello", "speaker": "S1"},
              {"start": 0.4, "end": 0.7, "word": "there.", "speaker": "S1"},
              {"start": 0.9, "end": 1.2, "word": "Hi!", "speaker": "S2"},
              {"start": 1.3, "end": 1.6, "word": "How", "speaker": "S1"},
              {"start": 1.7, "end": 2.0, "word": "are", "speaker": "S1"},
              {"start": 2.1, "end": 2.4, "word": "you?", "speaker": "S1"}]
        lines = select.transcript_lines({"segments": [{"words": ws}]}, {"peaks": []})
        self.assertEqual([ln["text"] for ln in lines], ["Hello there.", "Hi!", "How are you?"])
        out = [select.format_line(ln, False) for ln in lines]
        self.assertTrue(out[0].endswith("] S1: Hello there."))
        self.assertTrue(out[1].endswith("] S2: Hi!"))
        self.assertTrue(out[2].endswith("] S1: How are you?"))
        same = dict(lines[2], speaker_changed=False)
        self.assertNotIn("S1:", select.format_line(same, False))
        self.assertIn("S1:", select.format_line(same, False, show_speaker=True))
        # No diarization: lines and output exactly as before.
        plain = [{k: v for k, v in w.items() if k != "speaker"} for w in ws]
        lines = select.transcript_lines({"segments": [{"words": plain}]}, {"peaks": []})
        self.assertEqual(len(lines), 1)
        self.assertNotIn("speaker", lines[0])
        self.assertNotIn(":", select.format_line(lines[0], False).split("]", 1)[1])

    def test_back_and_forth_mark_and_feature(self):
        n = 60
        sig = {"start": 0.0, "seconds": n, "series": {"turn_rate": [12.0 if i < 30 else 0.0 for i in range(n)]},
               "events": [], "skipped": {}}
        ws = [{"start": 5.0, "end": 5.3, "word": "No!"}, {"start": 40.0, "end": 40.3, "word": "Yes."}]
        lines = select.transcript_lines({"segments": [{"words": ws}]}, {"peaks": []}, signals=sig)
        self.assertIn("⇄ BACK-AND-FORTH", lines[0]["marks"])
        self.assertNotIn("⇄ BACK-AND-FORTH", lines[1]["marks"])
        f = select.signal_features(signals.SignalView(sig), 0, 30)
        self.assertEqual(f["back_and_forth"], 1.0)
        self.assertIn("back_and_forth", select.HEURISTIC_WEIGHTS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
