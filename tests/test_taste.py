#!/usr/bin/env python3
"""Unit tests for learning from review edits (taste.py). No ffmpeg needed.

    python3 tests/test_taste.py          (or: python3 -m pytest tests/test_taste.py)
"""
from __future__ import annotations

import io
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import select, taste  # noqa: E402
from clipper.bench import synthetic_transcript  # noqa: E402
from clipper.transcribe import all_words  # noqa: E402

CFG = {"min_seconds": 20, "max_seconds": 60, "tighten": {}, "niche": "podcast"}


def ev(clip, t, start, end, o_start=None, o_end=None, approved=None, reason=None, niche="podcast", title=None,
       source="vid.mp4", first="So here is the thing.", note=""):
    o_start = start if o_start is None else o_start
    o_end = end if o_end is None else o_end
    return {"v": 2, "event": "edit", "time": f"2026-12-01T10:{t:02d}:00Z", "video": {"title": "V", "source": source},
            "clip": clip, "title": title or f"Clip {clip}", "niche": niche,
            "original": {"start": o_start, "end": o_end, "segments": None},
            "before": {"start": o_start, "end": o_end}, "after": {"start": start, "end": end, "segments": None},
            "approved": approved, "reject_reason": reason, "note": note, "features": {"first_line": first}}


class AggregateTest(unittest.TestCase):
    def test_typical_trim_is_the_median_of_kept_clips(self):
        events = [ev(1, 1, 9.0, 40.0, 10.0, 41.0, approved=True),     # -1 / -1
                  ev(2, 2, 49.5, 82.0, 50.0, 80.0),                   # -0.5 / +2 (edited, no decision)
                  ev(3, 3, 100.0, 130.0, approved=True),               # 0 / 0
                  ev(4, 4, 140.0, 150.0, 145.0, 175.0, approved=False, reason="boring")]   # rejected: ignored
        p = taste.aggregate(events, {"taste": {}})
        self.assertEqual(p["trim"], {"start": -0.5, "end": 0.0, "samples": 3, "enough": True})
        self.assertEqual((p["clips_reviewed"], p["approved"], p["rejected"]), (4, 2, 1))
        self.assertEqual(p["niches"]["podcast"]["reasons"], {"boring": 1})

    def test_trim_needs_samples_and_is_capped(self):
        two = [ev(1, 1, 5.0, 40.0, 10.0, 41.0, approved=True), ev(2, 2, 45.0, 80.0, 50.0, 80.0, approved=True)]
        p = taste.aggregate(two, {"taste": {}})
        self.assertEqual((p["trim"]["start"], p["trim"]["enough"]), (0.0, False))
        three = two + [ev(3, 3, 95.0, 120.0, 100.0, 120.0, approved=True)]
        self.assertEqual(taste.aggregate(three, {"taste": {}})["trim"]["start"], -1.5)   # median -5 s, capped
        self.assertEqual(taste.aggregate(three, {"taste": {"max_trim_prior": 9}})["trim"]["start"], -1.5)

    def test_last_save_per_clip_wins(self):
        events = [ev(1, 1, 10.0, 40.0, approved=True), ev(1, 5, 10.0, 40.0, approved=False, reason="weak_hook"),
                  ev(1, 3, 10.0, 40.0, approved=True)]
        p = taste.aggregate(events, {"taste": {}})
        self.assertEqual((p["clips_reviewed"], p["rejected"]), (1, 1))   # by time, not file order
        p = taste.aggregate(events + [ev(1, 6, 10.0, 40.0, approved=True, source="other.mp4")], {"taste": {}})
        self.assertEqual(p["clips_reviewed"], 2)                         # same times, other video

    def test_duration_and_niches(self):
        events = [ev(i, i, 0.0, d, approved=True, niche="gaming" if i > 3 else "podcast")
                  for i, d in enumerate([20.0, 30.0, 40.0, 50.0], 1)]
        events.append(ev(9, 9, 60.0, 90.0, approved=False, reason="needs_context", niche="gaming"))
        p = taste.aggregate(events, {"taste": {}})
        self.assertEqual((p["duration"]["median"], p["duration"]["samples"]), (35.0, 4))
        self.assertEqual(p["niches"]["gaming"], {"reviewed": 2, "approved": 1, "rejected": 1,
                                                  "reasons": {"needs_context": 1}})

    def test_examples_are_capped_mixed_and_recent_first(self):
        events = [ev(i, i, i * 10.0, i * 10.0 + 25, approved=(i % 3 != 0), reason="boring" if i % 3 == 0 else None)
                  for i in range(1, 40)]
        ex = taste.aggregate(events, {"taste": {"examples": 12}})["examples"]
        self.assertEqual(len(ex), 12)
        self.assertEqual(sum(e["verdict"] == "rejected" for e in ex), 6)
        self.assertEqual(ex[0]["title"], "Clip 38")                  # most recent approved first
        self.assertEqual(len(taste.aggregate(events, {"taste": {"examples": 99}})["examples"]), taste.MAX_EXAMPLES)
        self.assertEqual(taste.aggregate(events, {"taste": {"examples": 0}})["examples"], [])

    def test_deterministic(self):
        events = [ev(i, i, i * 10.0, i * 10.0 + 25, approved=bool(i % 2), reason=None if i % 2 else "other")
                  for i in range(1, 10)]
        self.assertEqual(taste.aggregate(events, {"taste": {}}), taste.aggregate(events[::-1], {"taste": {}}))


class TasteSectionTest(unittest.TestCase):
    def profile(self, n=30):
        events = [ev(i, i, i * 10.0 - 1.0, i * 10.0 + 31.0, i * 10.0, i * 10.0 + 30.0,
                     approved=i % 4 != 0, reason="needs_context" if i % 4 == 0 else None,
                     title=f"A long title number {i} " + "x" * 80, first="Word " * 40, note="n" * 200)
                  for i in range(1, n)]
        return taste.aggregate(events, {"taste": {"examples": 20}})

    def test_contents(self):
        text = taste.taste_section(self.profile(), "podcast")
        self.assertTrue(text.startswith("THIS USER'S TASTE"))
        self.assertIn("start earlier (~1.0s) and end later (~1.0s)", text)
        self.assertIn("Most rejected because: needs context", text)
        self.assertIn("- Approved: ", text)
        self.assertIn("- Rejected (needs context): ", text)
        self.assertIn("Clips they approve run about 32s", text)

    def test_capped_and_deterministic(self):
        p = self.profile()
        a = taste.taste_section(p, "podcast")
        self.assertEqual(a, taste.taste_section(p, "podcast"))
        self.assertLessEqual(len(a), 1500)
        self.assertLessEqual(len(taste.taste_section(p, "podcast", max_chars=400)), 400)
        self.assertTrue(all(len(line) <= 300 for line in a.splitlines()))

    def test_empty_without_data(self):
        self.assertEqual(taste.taste_section(None), "")
        self.assertEqual(taste.taste_section(taste.aggregate([], {"taste": {}})), "")


class PriorTest(unittest.TestCase):
    words = all_words(synthetic_transcript())

    def test_prior_moves_the_snap(self):
        m = {"start": 62.4, "end": 95.0, "title": "x", "score": 5}
        base, _ = select.snap_moments([m], self.words, CFG, [0, 180])
        moved, _ = select.snap_moments([m], self.words, CFG, [0, 180], prior=(-1.5, 1.5))
        self.assertLessEqual(moved[0]["start"], base[0]["start"])
        self.assertGreaterEqual(moved[0]["end"], base[0]["end"])
        self.assertNotEqual((moved[0]["start"], moved[0]["end"]), (base[0]["start"], base[0]["end"]))

    def test_prior_skips_hand_set_times(self):
        exact = {"start": 30.13, "end": 55.71, "title": "x", "keep_times": True}
        edited = {"start": 62.4, "end": 95.0, "title": "y", "original": {"start": 60, "end": 95}}
        a, _ = select.snap_moments([exact, edited], self.words, CFG, [0, 180])
        b, _ = select.snap_moments([exact, edited], self.words, CFG, [0, 180], prior=(-1.5, 1.5))
        self.assertEqual(a, b)

    def test_trim_prior_follows_settings(self):
        prof = {"version": 1, "trim": {"start": -0.8, "end": 1.2, "enough": True}}
        self.assertEqual(taste.trim_prior({"taste": {}}, prof), (-0.8, 1.2))
        self.assertEqual(taste.trim_prior({"taste": {"max_trim_prior": 0.5}}, prof), (-0.5, 0.5))
        self.assertEqual(taste.trim_prior({"taste": {"trim_prior": False}}, prof), (0.0, 0.0))
        self.assertEqual(taste.trim_prior({"taste": {"enabled": False}}, prof), (0.0, 0.0))
        self.assertEqual(taste.trim_prior({"taste": {}}, {"trim": {"start": -1, "end": 1, "enough": False}}), (0.0, 0.0))


class StoreAndCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()) / "profile (spaces)"
        os.environ["AI_CLIPPER_PROFILE_DIR"] = str(self.tmp)

    def tearDown(self):
        os.environ.pop("AI_CLIPPER_PROFILE_DIR", None)
        shutil.rmtree(self.tmp.parent, ignore_errors=True)

    def test_record_build_load_reset(self):
        self.assertFalse(taste.record(ev(1, 1, 10, 40), {"taste": {"enabled": False}}))
        self.assertFalse(self.tmp.exists())
        for i in range(1, 4):
            self.assertTrue(taste.record(ev(i, i, i * 50.0 - 1, i * 50.0 + 30, i * 50.0, i * 50.0 + 30, approved=True),
                                         {"taste": {}}))
        with open(taste.log_path(), "a", encoding="utf-8") as f:
            f.write("not json\n")
        self.assertEqual(taste.build({"taste": {}})["clips_reviewed"], 3)
        self.assertEqual(taste.load({"taste": {}})["trim"]["start"], -1.0)
        self.assertIsNone(taste.load({"taste": {"enabled": False}}))
        self.assertEqual(taste.trim_prior({"taste": {}}), (-1.0, 0.0))
        self.assertEqual(len(taste.reset()), 2)
        self.assertFalse(self.tmp.exists())

    def cli(self, *args) -> str:
        from clipper.cli import main
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(main(list(args)), 0)
        return buf.getvalue()

    def test_profile_command(self):
        self.assertIn("No review edits recorded yet", self.cli("profile"))
        for i in range(1, 5):
            taste.record(ev(i, i, i * 50.0, i * 50.0 + 30, approved=i != 4, reason="weak_hook" if i == 4 else None),
                         {"taste": {}})
        out = self.cli("profile", "--show")
        self.assertIn("Reviewed clips: 4 (approved 3, rejected 1)", out)
        self.assertIn("THIS USER'S TASTE", out)
        self.assertTrue((self.tmp / "preferences.json").exists())
        self.assertIn("Deleted your taste profile", self.cli("profile", "--reset"))
        self.assertFalse(self.tmp.exists())

    def test_prompt_gets_the_taste_section(self):
        for i in range(1, 5):
            taste.record(ev(i, i, i * 50.0, i * 50.0 + 30, approved=True, title=f"Great clip {i}"), {"taste": {}})
        taste.build({"taste": {}})
        lines = [{"start": 1.0, "end": 3.0, "text": "hello there", "marks": []}]
        prompt = select.build_prompt(lines, {**CFG, "taste": {}}, 3, False)
        self.assertIn("THIS USER'S TASTE", prompt)
        self.assertIn('Approved: "Great clip 4"', prompt)
        self.assertNotIn("THIS USER'S TASTE", select.build_prompt(lines, {**CFG, "taste": {"enabled": False}}, 3, False))


class FeaturesTest(unittest.TestCase):
    def test_clip_features(self):
        words = all_words(synthetic_transcript())
        f = taste.clip_features({"start": 10.0, "end": 40.0, "score": 8,
                                 "segments": [[10.0, 20.0], [30.0, 40.0]], "loop": True}, words)
        self.assertEqual((f["duration"], f["parts"], f["score"], f["loop"], f["cold_open"]), (20.0, 2, 8, True, False))
        self.assertTrue(f["first_line"])
        self.assertLessEqual(len(f["first_line"].split()), 25)
        self.assertNotIn("signals", f)
        sig = {"start": 0.0, "series": {"energy_z": [1.0] * 180, "speech_rate_z": [2.0] * 180}, "events": []}
        f = taste.clip_features({"start": 10.0, "end": 40.0}, words, sig)
        self.assertEqual(f["signals"]["fast_speech"], 1.0)
        self.assertEqual(f["signals"]["energy_hook"], 1.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
