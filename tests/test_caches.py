#!/usr/bin/env python3
"""Unit tests for the transcript and render caches. No ffmpeg or Whisper needed.

    python3 tests/test_caches.py          (or: python3 -m pytest tests/test_caches.py)
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import render, transcribe  # noqa: E402

CACHED = {"model": "small", "language": "en", "offset": 0.0, "segments": [{"words": []}]}


class TranscriptCacheTest(unittest.TestCase):
    def test_same_request_reuses(self):
        self.assertIsNone(transcribe.cache_mismatch(CACHED, 0.0, "small", None))
        self.assertIsNone(transcribe.cache_mismatch(CACHED, 0.0, "small", "en"))
        self.assertIsNone(transcribe.cache_mismatch(CACHED, 0.0, "small", "EN"))

    def test_other_model_redoes(self):
        why = transcribe.cache_mismatch(CACHED, 0.0, "medium", None)
        self.assertIn("medium", why)

    def test_other_language_redoes(self):
        self.assertIsNotNone(transcribe.cache_mismatch(CACHED, 0.0, "small", "es"))

    def test_other_range_or_missing_redoes(self):
        self.assertIsNotNone(transcribe.cache_mismatch(CACHED, 60.0, "small", None))
        self.assertIsNotNone(transcribe.cache_mismatch(None, 0.0, "small", None))
        self.assertIsNotNone(transcribe.cache_mismatch({**CACHED, "segments": None}, 0.0, "small", None))

    def test_transcribe_runs_whisper_when_model_changes(self):
        calls = []

        def fake_fw(samples, model_name, *a, **k):
            calls.append(model_name)
            return [{"start": 0, "end": 1, "text": "hi", "words": []}], "en"

        saved = (transcribe._transcribe_fw, transcribe.pick_device)
        import clipper.audio as audio
        saved_read = audio.read_wav
        transcribe._transcribe_fw = fake_fw
        transcribe.pick_device = lambda cfg: ("cpu", "int8")
        audio.read_wav = lambda wav: []
        try:
            with tempfile.TemporaryDirectory() as d:
                folder = Path(d)
                (folder / "transcript.json").write_text(json.dumps(CACHED), encoding="utf-8")
                cfg = {"whisper_model": "small"}
                transcribe.transcribe(folder / "a.wav", folder, cfg, 0.0, 10.0)
                self.assertEqual(calls, [], "same model should use the cache")
                cfg = {"whisper_model": "medium"}
                data = transcribe.transcribe(folder / "a.wav", folder, cfg, 0.0, 10.0)
                self.assertEqual(calls, ["medium"])
                self.assertEqual(data["model"], "medium")
        finally:
            transcribe._transcribe_fw, transcribe.pick_device = saved
            audio.read_wav = saved_read


class RenderFingerprintTest(unittest.TestCase):
    META = {"video": "/v/source.mp4", "width": 1920, "height": 1080}
    MOMENT = [(10.0, 40.0)]
    CFG = {"reframe": "face", "split": {"facecam_box": [0.7, 0, 0.3, 0.3]}, "face": {"sample_every": 0.5},
           "video": {"fps": 30, "crf": 20}}

    def fp(self, cfg=None, moment=None, zoom=1.02, ass="ass text"):
        return render.render_fingerprint(self.META, moment or self.MOMENT, cfg or self.CFG, zoom, ass)

    def test_stable(self):
        self.assertEqual(self.fp(), self.fp())

    def test_changes_with_settings(self):
        base = self.fp()
        self.assertNotEqual(base, self.fp(cfg={**self.CFG, "reframe": "blur"}))
        self.assertNotEqual(base, self.fp(moment=[(10.0, 41.0)]))
        self.assertNotEqual(base, self.fp(moment=[(10.0, 20.0), (20.5, 40.0)]))
        self.assertNotEqual(base, self.fp(zoom=1.03))
        self.assertNotEqual(base, self.fp(ass="other captions"))
        self.assertNotEqual(base, self.fp(ass=None))
        self.assertNotEqual(base, self.fp(cfg={**self.CFG, "video": {"fps": 60, "crf": 20}}))

    def test_facecam_box_matters_only_in_split(self):
        split = {**self.CFG, "reframe": "split"}
        moved = {**split, "split": {"facecam_box": [0.0, 0, 0.3, 0.3]}}
        self.assertNotEqual(self.fp(cfg=split), self.fp(cfg=moved))
        # In face mode the split boxes don't affect the output, so they don't bust the cache.
        self.assertEqual(self.fp(), self.fp(cfg={**self.CFG, "split": moved["split"]}))

    def test_cached_render_needs_matching_sidecar(self):
        with tempfile.TemporaryDirectory() as d:
            out, side = Path(d) / "c.mp4", Path(d) / "c.render.json"
            out.write_bytes(b"x" * 2000)
            self.assertIsNone(render._cached_render(out, side, "abc"), "no sidecar (older version) -> render")
            side.write_text(json.dumps({"fingerprint": "abc", "reframe": "blur"}), encoding="utf-8")
            self.assertEqual(render._cached_render(out, side, "abc")["reframe"], "blur")
            self.assertIsNone(render._cached_render(out, side, "def"))
            side.write_text("{broken", encoding="utf-8")
            self.assertIsNone(render._cached_render(out, side, "abc"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
