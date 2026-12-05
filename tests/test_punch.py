#!/usr/bin/env python3
"""Unit tests for auto zoom punch-ins (planning, spacing, mapping onto tightened clips). No ffmpeg needed.

    python3 tests/test_punch.py          (or: python3 -m pytest tests/test_punch.py)
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import punch, render  # noqa: E402
from clipper.punch import (LEAD, LENGTH, emphasis_candidates, plan_punches, punch_mode,  # noqa: E402
                           punches_for, zoom_at, zoom_expr)


def W(word, a, b):
    return {"word": word, "start": a, "end": b}


def cand(t, s=1.0):
    return {"t": t, "strength": s, "why": "test"}


def signals(start, energy=None, pitch=None, events=None):
    series = {}
    if energy is not None:
        series["energy_z"] = energy
    if pitch is not None:
        series["pitch_z"] = pitch
    return {"start": start, "series": series, "events": events or []}


class PlanTest(unittest.TestCase):
    def test_spacing_and_first_second(self):
        cands = [cand(0.5, 9), cand(2.0, 1), cand(3.0, 2), cand(5.0, 1), cand(7.5, 3), cand(12.0, 1)]
        got = plan_punches(cands, 30.0)
        self.assertNotIn(0.5, got)                       # nothing in the first second
        self.assertTrue(all(b - a >= 4.0 for a, b in zip(got, got[1:])), got)
        self.assertEqual(got, [3.0, 7.5, 12.0])          # strongest first, then spacing

    def test_strongest_wins_a_conflict(self):
        self.assertEqual(plan_punches([cand(5.0, 1), cand(6.0, 2)], 30.0), [6.0])

    def test_exactly_min_gap_allowed(self):
        self.assertEqual(plan_punches([cand(2.0), cand(6.0), cand(10.0)], 30.0), [2.0, 6.0, 10.0])

    def test_must_finish_before_the_end(self):
        self.assertEqual(plan_punches([cand(29.0, 5), cand(20.0)], 30.0), [20.0])
        self.assertEqual(plan_punches([cand(30.0 - LENGTH)], 30.0), [round(30.0 - LENGTH, 2)])

    def test_at_most_one_per_window_with_dense_cues(self):
        cands = [cand(1 + i * 0.5, (i * 7) % 5) for i in range(100)]
        got = plan_punches(cands, 51.0)
        self.assertTrue(all(b - a >= 4.0 for a, b in zip(got, got[1:])))
        self.assertLessEqual(len(got), 51 // 4 + 1)

    def test_mode(self):
        self.assertEqual(punch_mode({}), "auto")
        for off in (False, "off", "OFF", None, "no"):
            self.assertEqual(punch_mode({"zoom_punch": off}), "off", off)
        self.assertEqual(punch_mode({"zoom_punch": True}), "auto")
        self.assertEqual(punches_for([W("NEVER!", 5, 5.4)], None, [(0, 20)], 20, {"zoom_punch": "off"}), [])


class CandidateTest(unittest.TestCase):
    def test_words(self):
        ws = [W("so", 1.0, 1.2), W("never", 2.0, 2.3), W("WOW", 3.0, 3.3), W("stop!", 4.0, 4.3),
              W("I", 5.0, 5.1), W("ok", 6.0, 6.2)]
        got = {round(c["t"] + LEAD, 2): c["why"] for c in emphasis_candidates(ws, None, [(0.0, 10.0)])}
        self.assertEqual(got, {2.0: "word:hot", 3.0: "word:caps", 4.0: "word:exclaim"})

    def test_signal_peaks_snap_to_word_onsets(self):
        # energy peak at video second 102 (series starts at 100); first word in it starts at 102.4
        ws = [W("and", 101.5, 101.8), W("then", 102.4, 102.7), W("boom", 102.8, 103.0)]
        sig = signals(100.0, energy=[0, 0.5, 2.5, 1.0, 0, 0], pitch=[0, 0, 0, 0, 1.6, 1.7])
        c = emphasis_candidates(ws, sig, [(100.0, 106.0)])
        loud = [x for x in c if x["why"] == "loud"]
        pitch = [x for x in c if x["why"] == "pitch"]
        self.assertEqual(len(loud), 1)
        self.assertAlmostEqual(loud[0]["t"], 2.4 - LEAD, places=3)
        self.assertEqual(loud[0]["strength"], 2.5)
        self.assertEqual(len(pitch), 1)                      # only the local peak (second 105), not 104
        self.assertAlmostEqual(pitch[0]["t"], 5.0 - LEAD, places=3)

    def test_events(self):
        sig = signals(0.0, events=[{"t": 7.0, "dur": 2, "type": "laughter", "conf": 0.6},
                                   {"t": 9.0, "dur": 1, "type": "scene_cut", "conf": 1.0},
                                   {"t": 12.0, "dur": 3, "type": "music", "conf": 0.9}])
        c = emphasis_candidates([], sig, [(0.0, 20.0)])
        self.assertEqual([(x["why"], x["strength"]) for x in c], [("laughter", 3.1)])

    def test_mapping_onto_a_tightened_timeline(self):
        # Kept pieces 10-14 and 16-20 (a 2 s pause cut) -> clip time 0-4 and 4-8.
        keeps = [(10.0, 14.0), (16.0, 20.0)]
        ws = [W("never", 12.0, 12.3), W("insane", 15.0, 15.3), W("biggest", 17.0, 17.4)]
        got = sorted(round(c["t"] + LEAD, 3) for c in emphasis_candidates(ws, None, keeps))
        self.assertEqual(got, [2.0, 5.0])   # 12 -> 2.0, 15 is cut, 17 -> 4 + 1 = 5.0

    def test_mapping_onto_joined_segments(self):
        keeps = [(100.0, 110.0), (300.0, 310.0)]
        sig = signals(95.0, energy=[0] * 210 + [3.0] + [0] * 10)   # peak at video second 305
        c = [x for x in emphasis_candidates([], sig, keeps) if x["why"] == "loud"]
        self.assertEqual(len(c), 1)
        self.assertAlmostEqual(c[0]["t"], 10.0 + 5.0 - LEAD, places=3)

    def test_end_to_end_plan_on_tightened_clip(self):
        keeps = [(0.0, 3.0), (5.0, 12.0), (20.0, 30.0)]   # clip is 20 s long
        ws = [W("WOW", 0.5, 0.8),        # clip 0.5: too early
              W("never", 6.0, 6.3),      # clip 4.0
              W("crazy!", 7.0, 7.4),     # clip 5.0: stronger, within 4 s of 4.0
              W("money", 15.0, 15.2),    # cut out
              W("insane", 21.0, 21.3),   # clip 11.0
              W("best", 29.5, 29.8)]     # clip 19.5: too close to the end
        got = punches_for(ws, None, keeps, 20.0, {})
        self.assertEqual(got, [round(5.0 - LEAD, 2), round(11.0 - LEAD, 2)])


class ExprTest(unittest.TestCase):
    def test_shape(self):
        p = [2.0]
        self.assertAlmostEqual(zoom_at(p, 1.9), 1.0)
        self.assertAlmostEqual(zoom_at(p, 2.0 + punch.RAMP_IN), 1.0 + punch.AMOUNT)
        self.assertAlmostEqual(zoom_at(p, 2.0 + punch.RAMP_IN + punch.HOLD / 2), 1.12)
        self.assertAlmostEqual(zoom_at(p, 2.0 + LENGTH + 0.01), 1.0)
        mid = zoom_at(p, 2.0 + punch.RAMP_IN / 2)
        self.assertTrue(1.0 < mid < 1.12)
        self.assertAlmostEqual(zoom_at(p, 2.5, base=1.03), 1.03 * 1.12)

    def test_expr_matches_python_curve(self):
        punches = [2.0, 7.5]
        expr = zoom_expr(punches, 1.02, 30)
        env = {"clip": lambda x, a, b: min(b, max(a, x))}
        for frame in (0, 60, 63, 70, 80, 100, 228, 240, 300):
            got = eval(expr.replace("^", "**"), env, {"on": frame})  # noqa: S307 - our own expression
            self.assertAlmostEqual(got, zoom_at(punches, frame / 30, 1.02), places=6)
        self.assertEqual(zoom_expr([], 1.0), "1.0000")


class FilterTest(unittest.TestCase):
    def test_build_filter_all_modes(self):
        cfg = {"split": {}, "blur_strength": 25}
        for mode in ("face", "blur", "split"):
            fg = render.build_filter(mode, 1920, 1080, cfg, 1.03, None, "a.ass", 30, punches=[2.0, 8.0])
            self.assertIn("zoompan=z='", fg, mode)
            self.assertTrue(fg.startswith("[0:v]fps=30[srcf]"), mode)
            self.assertIn(":d=1:", fg)
            plain = render.build_filter(mode, 1920, 1080, cfg, 1.03, None, "a.ass", 30)
            self.assertNotIn("zoompan", plain)
        split = render.build_filter("split", 1920, 1080, cfg, 1.03, None, None, 30, punches=[2.0])
        self.assertIn("[topz][bot]vstack", split)       # only the facecam zooms
        self.assertIn("s=1080x672", split)               # 35% of 1920, even

    def test_fingerprint_includes_punches(self):
        meta = {"video": "v.mp4", "width": 1920, "height": 1080}
        cfg = {"reframe": "blur", "video": {}}
        base = render.render_fingerprint(meta, [(0, 10)], cfg, 1.0, "ass")
        self.assertEqual(base, render.render_fingerprint(meta, [(0, 10)], cfg, 1.0, "ass", punches=[]))
        a = render.render_fingerprint(meta, [(0, 10)], cfg, 1.0, "ass", punches=[2.0])
        b = render.render_fingerprint(meta, [(0, 10)], cfg, 1.0, "ass", punches=[2.5])
        self.assertEqual(len({base, a, b}), 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
