#!/usr/bin/env python3
"""Unit tests for filler/pause removal and multi-segment moments. No ffmpeg needed.

    python3 tests/test_tighten.py          (or: python3 -m pytest tests/test_tighten.py)
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import render, select, tighten  # noqa: E402
from clipper.captions import build_ass  # noqa: E402


def words_from(spec):
    """spec: [(word, start, end), ...] -> transcript words."""
    return [{"word": w, "start": a, "end": b} for w, a, b in spec]


def sentence_words(t0: float, n_sentences: int, gap: float = 0.3) -> list[dict]:
    """n sentences of 6 words each (0.3 s per word, 0.05 s between words), `gap` s apart."""
    out, t = [], t0
    for s in range(n_sentences):
        for k in range(6):
            w = f"w{s}_{k}" + ("." if k == 5 else "")
            out.append({"word": w, "start": round(t, 3), "end": round(t + 0.3, 3)})
            t += 0.35
        t += gap
    return out


CFG = {"tighten": {}}
OFF = {"tighten": {"enabled": False}}


class PlanCutsTest(unittest.TestCase):
    def test_nothing_to_cut(self):
        ws = sentence_words(0.0, 3)
        self.assertEqual(tighten.plan_cuts(ws, 0.0, ws[-1]["end"], CFG), [(0.0, ws[-1]["end"])])

    def test_disabled(self):
        ws = words_from([("So", 0, 0.3), ("um", 0.4, 0.8), ("yes.", 0.9, 1.2)])
        self.assertEqual(tighten.plan_cuts(ws, 0, 1.2, OFF), [(0, 1.2)])

    def test_single_filler_cut_with_handles(self):
        ws = words_from([("So", 0, 0.3), ("um,", 0.4, 0.9), ("yes.", 1.0, 1.3)])
        keeps = tighten.plan_cuts(ws, 0, 1.3, CFG)
        self.assertEqual(len(keeps), 2)
        self.assertAlmostEqual(keeps[0][1], 0.44, places=3)
        self.assertAlmostEqual(keeps[1][0], 0.86, places=3)
        # Never inside a kept word.
        for w in (ws[0], ws[2]):
            self.assertTrue(any(a <= w["start"] and w["end"] <= b for a, b in keeps))

    def test_phrase_filler_needs_pauses(self):
        kept = words_from([("you", 0, 0.2), ("know", 0.25, 0.45), ("what", 0.5, 0.7), ("happened?", 0.75, 1.2)])
        self.assertEqual(tighten.plan_cuts(kept, 0, 1.2, CFG), [(0, 1.2)], "'you know what happened' stays")
        cut = words_from([("It", 0, 0.2), ("was,", 0.25, 0.6), ("you", 0.9, 1.1), ("know,", 1.15, 1.4),
                          ("huge.", 1.8, 2.2)])
        keeps = tighten.plan_cuts(cut, 0, 2.2, CFG)
        self.assertEqual(len(keeps), 2)
        self.assertLess(keeps[0][1], 0.95)
        self.assertGreater(keeps[1][0], 1.35)

    def test_long_pause_shortened_to_max_pause(self):
        ws = words_from([("One.", 0, 0.4), ("Two.", 2.4, 2.8)])
        keeps = tighten.plan_cuts(ws, 0, 2.8, CFG)
        self.assertEqual(len(keeps), 2)
        gap_kept = (keeps[0][1] - 0.4) + (2.4 - keeps[1][0])
        self.assertAlmostEqual(gap_kept, 0.45 + 2 * tighten.HANDLE, places=3)

    def test_filler_and_pauses_merge_into_one_cut(self):
        ws = words_from([("Well.", 0, 0.4), ("um", 1.0, 1.3), ("okay.", 2.0, 2.4)])
        keeps = tighten.plan_cuts(ws, 0, 2.4, CFG)
        self.assertEqual(len(keeps), 2, "adjacent cuts merge")

    def test_min_keep(self):
        # "uh I uh": the word "I" alone between two cuts is shorter than min_keep -> one cut is undone.
        ws = words_from([("So", 0, 0.3), ("uh", 0.35, 0.7), ("I", 0.72, 0.82), ("uh", 0.85, 1.2),
                         ("left.", 1.25, 1.6)])
        keeps = tighten.plan_cuts(ws, 0, 1.6, CFG)
        self.assertTrue(all(b - a >= 0.25 for a, b in keeps), keeps)
        self.assertTrue(any(a <= 0.72 and 0.82 <= b for a, b in keeps), "the word 'I' is kept")

    def test_protect_first_seconds(self):
        ws = words_from([("um", 0.1, 0.5), ("hello.", 0.6, 1.0), ("uh", 1.5, 1.9), ("bye.", 2.0, 2.4)])
        keeps = tighten.plan_cuts(ws, 0, 2.4, {"tighten": {"protect_first_seconds": 1.0}})
        self.assertLessEqual(keeps[0][0], 0.1)
        self.assertGreaterEqual(keeps[0][1], 1.0)
        self.assertEqual(len(keeps), 2, "the later 'uh' is still cut")


class RemapTest(unittest.TestCase):
    def test_remap_drops_cut_words_and_shifts(self):
        ws = words_from([("So", 0, 0.3), ("um", 0.4, 0.9), ("yes.", 1.0, 1.3)])
        keeps = [(0, 0.44), (0.86, 1.3)]
        out = tighten.remap_words(ws, keeps)
        self.assertEqual([w["word"] for w in out], ["So", "yes."])
        self.assertAlmostEqual(out[1]["start"], 0.44 + 0.14, places=3)
        self.assertAlmostEqual(tighten.out_time(1.0, keeps), 0.58, places=3)
        self.assertIsNone(tighten.out_time(0.6, keeps))

    def test_captions_stay_in_sync_after_cuts(self):
        ws = words_from([("So", 0, 0.3), ("um", 0.4, 0.9), ("yes.", 1.0, 1.3)])
        keeps = tighten.plan_cuts(ws, 0, 1.3, CFG)
        dur = tighten.kept_seconds(keeps)
        ass = build_ass(tighten.remap_words(ws, keeps), 0.0, dur, {"uppercase": True, "karaoke": False})
        self.assertNotIn("UM", ass)
        # The line with YES starts at the remapped time of "yes." (0.58 s -> 0:00:00.58).
        self.assertIn("SO YES.", ass)
        self.assertIn("0:00:00.00", ass)

    def test_snap_keeps_whole_frames(self):
        for a, b in render.snap_keeps([(1.0, 2.013), (3.3, 3.31)], 30):
            self.assertAlmostEqual(round((b - a) * 30), (b - a) * 30, places=2)
            self.assertGreater(b, a)

    def test_join_filter_shape(self):
        fg = render.join_filter([[(10.0, 12.0), (12.5, 14.0)], [(40.0, 45.0)]], 30)
        self.assertIn("concat=n=3:v=1:a=1[cv][ca]", fg)
        self.assertIn("[0:v]fps=30", fg)
        self.assertIn("[1:a:0]", fg)
        self.assertIn("trim=start_frame=75:end_frame=120", fg)
        self.assertIn("atrim=start=2.500000:end=4.000000", fg)


class SegmentSnapTest(unittest.TestCase):
    CFG = {"min_seconds": 8, "max_seconds": 20}

    def setUp(self):
        self.words = sentence_words(0.0, 40)   # 6 words x 0.35 + 0.3 = 2.4 s per sentence, 96 s

    def snap(self, moments):
        return select.snap_moments(moments, self.words, self.CFG)

    def test_two_segments_snap_to_sentences(self):
        m = {"start": 2.5, "end": 60.0, "segments": [[2.5, 7.1], [50.5, 57.0]], "title": "Joined", "score": 8}
        out, warns = self.snap([m])
        self.assertEqual(len(out), 1)
        segs = out[0]["segments"]
        self.assertEqual(len(segs), 2)
        starts = {round(w["start"], 2) for w in self.words}
        for a, _b in segs:
            self.assertTrue(any(abs(a + 0.3 - s) < 0.05 for s in starts) or a == 0, a)
        self.assertAlmostEqual(out[0]["duration"], sum(b - a for a, b in segs), places=1)
        self.assertEqual(out[0]["start"], segs[0][0])
        self.assertEqual(out[0]["end"], segs[-1][1])
        self.assertIn(" … ", out[0]["text"])

    def test_touching_segments_merge_into_plain_clip(self):
        m = {"start": 2.4, "end": 14.0, "segments": [[2.4, 7.1], [7.2, 14.0]], "title": "Touch", "score": 5}
        out, _ = self.snap([m])
        self.assertNotIn("segments", out[0])

    def test_max_three_and_out_of_order(self):
        segs = [[60.0, 62.3], [2.4, 4.7], [24.0, 26.3], [40.8, 43.1]]
        out, warns = self.snap([{"start": 0, "end": 0, "segments": segs, "title": "Many", "score": 5}])
        self.assertEqual(len(out[0]["segments"]), 3)
        self.assertEqual(out[0]["segments"], sorted(out[0]["segments"]))
        self.assertTrue(any("only the first 3" in w for w in warns))

    def test_total_too_long_shortens_last(self):
        segs = [[2.4, 14.3], [40.8, 57.5]]
        out, warns = self.snap([{"start": 2.4, "end": 57.5, "segments": segs, "title": "Long", "score": 5}])
        self.assertLessEqual(out[0]["duration"], 20.0 + 0.01)
        self.assertTrue(any("longer than" in w for w in warns))

    def test_overlap_uses_segments_not_outer_bounds(self):
        joined = {"start": 2.4, "end": 60.0, "segments": [[2.4, 9.5], [52.8, 60.0]], "title": "A", "score": 9}
        inside_gap = {"start": 24.0, "end": 33.5, "title": "B", "score": 8}
        clash = {"start": 4.8, "end": 14.3, "title": "C", "score": 7}
        out, warns = self.snap([joined, inside_gap, clash])
        self.assertEqual([m["title"] for m in out], ["A", "B"])
        self.assertTrue(any("'C' overlaps 'A'" in w for w in warns))

    def test_parse_llm_json_keeps_segments(self):
        r = select.parse_llm_json('[{"segments": [[10, 20], {"start": "1:00", "end": "1:10"}], "title": "x"}]')
        self.assertEqual(r[0]["segments"], [[10.0, 20.0], [60.0, 70.0]])
        self.assertEqual((r[0]["start"], r[0]["end"]), (10.0, 70.0))


if __name__ == "__main__":
    unittest.main(verbosity=2)
