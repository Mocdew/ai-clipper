#!/usr/bin/env python3
"""Unit tests for cold opens and loop endings. No ffmpeg needed.

    python3 tests/test_cold_open.py          (or: python3 -m pytest tests/test_cold_open.py)
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import render, select, tighten  # noqa: E402
from clipper.bench import synthetic_transcript  # noqa: E402
from clipper.captions import group_lines  # noqa: E402

WORDS = [w for s in synthetic_transcript()["segments"] for w in s["words"]]
ON = {"min_seconds": 20, "max_seconds": 60, "cold_open": "auto", "loop_endings": "auto"}
OFF = {"min_seconds": 20, "max_seconds": 60}


def sentences(spec, t0=0.0):
    """spec: [(text, pause_after), ...] -> words, 0.3 s per word with 0.05 s between words."""
    out, t = [], t0
    for text, pause in spec:
        toks = text.split()
        for k, w in enumerate(toks):
            out.append({"word": w, "start": round(t, 3), "end": round(t + 0.3, 3)})
            t += 0.3 + (pause if k == len(toks) - 1 else 0.05)
    return out


# A long sentence to put after test words, so the transcript's last word (always a clean end:
# nothing follows it) is out of loop_end's reach.
TRAIL = ("and then a very long sentence follows here that never seems to stop at all.", 0.5)


def snap(moments, cfg=ON, words=WORDS):
    return select.snap_moments(moments, words, cfg)


class SettingsTest(unittest.TestCase):
    def test_feature_mode(self):
        for v in (None, False, "off", "OFF", "no", ""):
            self.assertEqual(select.feature_mode({"cold_open": v}, "cold_open"), "off", v)
        for v in (True, "auto", "on", " Auto "):
            self.assertEqual(select.feature_mode({"cold_open": v}, "cold_open"), "auto", v)
        self.assertEqual(select.feature_mode({}, "loop_endings"), "off")

    def test_rules_only_when_on(self):
        off = select.selection_rules(OFF)
        self.assertNotIn("cold_open", off)
        self.assertNotIn('"loop"', off)
        on = select.selection_rules(ON)
        self.assertIn('"cold_open": [start, end]', on)
        self.assertIn('"loop": true', on)
        self.assertTrue(on.startswith(off))

    def test_parse_llm_json_keeps_fields(self):
        got = select.parse_llm_json('[{"start": 10, "end": 40, "title": "t", "cold_open": [30, 26], "loop": true},'
                                    ' {"start": 50, "end": 80, "title": "u", "loop": "no", "cold_open": "later"}]')
        self.assertEqual(got[0]["cold_open"], [26.0, 30.0])
        self.assertTrue(got[0]["loop"])
        self.assertNotIn("cold_open", got[1])
        self.assertNotIn("loop", got[1])


class ColdOpenSnapTest(unittest.TestCase):
    def test_snapped_inside_clip_and_counted_in_duration(self):
        clean, warns = snap([{"start": 10, "end": 41, "title": "a", "cold_open": [24.0, 28.5]}])
        m = clean[0]
        a, b = m["cold_open"]
        self.assertTrue(m["start"] <= a < b <= m["end"])
        self.assertTrue(select.COLD_OPEN_MIN <= b - a <= select.COLD_OPEN_MAX)
        # Snapped to words: starts just before "Nobody" (24.29), ends just after "company." (28.83).
        self.assertAlmostEqual(a, 24.19, places=2)
        self.assertTrue(28.83 < b <= 29.1)
        self.assertAlmostEqual(m["duration"], m["end"] - m["start"] + (b - a), places=1)
        self.assertEqual(warns, [])

    def test_too_long_is_cut_at_a_sentence_end(self):
        clean, _ = snap([{"start": 10, "end": 41, "title": "a", "cold_open": [24.0, 33.0]}])
        a, b = clean[0]["cold_open"]
        self.assertLessEqual(b - a, select.COLD_OPEN_MAX + 0.01)
        self.assertTrue(28.83 < b <= 29.1, "ends after 'company.' (the last sentence end that fits)")

    def test_too_short_is_extended(self):
        clean, _ = snap([{"start": 10, "end": 41, "title": "a", "cold_open": [24.2, 24.9]}])
        a, b = clean[0]["cold_open"]
        self.assertGreaterEqual(b - a, select.COLD_OPEN_MIN - 0.01)

    def test_outside_or_at_the_start_is_ignored(self):
        clean, warns = snap([{"start": 10, "end": 41, "title": "a", "cold_open": [70, 74]},
                             {"start": 100, "end": 125, "title": "b", "cold_open": [100.5, 104]}])
        self.assertTrue(all("cold_open" not in m for m in clean))
        self.assertTrue(any("isn't inside the clip" in w for w in warns))
        self.assertTrue(any("already opens" in w for w in warns))

    def test_bad_value_is_ignored(self):
        clean, warns = snap([{"start": 10, "end": 41, "title": "a", "cold_open": "the bit about money"}])
        self.assertNotIn("cold_open", clean[0])
        self.assertTrue(any("[start, end]" in w for w in warns))

    def test_off_ignores_with_one_warning(self):
        clean, warns = snap([{"start": 10, "end": 41, "title": "a", "cold_open": [24, 28.5]},
                             {"start": 100, "end": 125, "title": "b", "cold_open": [110, 113]}], cfg=OFF)
        self.assertTrue(all("cold_open" not in m for m in clean))
        self.assertEqual(sum("cold_open is off" in w for w in warns), 1)
        self.assertTrue(any(w.startswith("2 moment(s)") for w in warns))

    def test_inside_a_later_segment(self):
        clean, warns = snap([{"start": 10, "end": 76, "segments": [[10, 22], [62.4, 76]], "title": "j",
                              "cold_open": [66.5, 70.0]}])
        m = clean[0]
        a, b = m["cold_open"]
        s2 = m["segments"][1]
        self.assertTrue(s2[0] <= a < b <= s2[1], (m["segments"], m["cold_open"]))
        seg_total = sum(y - x for x, y in m["segments"])
        self.assertAlmostEqual(m["duration"], seg_total + b - a, places=1)

    def test_overlap_rules_unchanged(self):
        # The cold open is inside its clip, so it can't create overlaps of its own.
        clean, _ = snap([{"start": 10, "end": 41, "title": "a", "score": 9, "cold_open": [24, 28.5]},
                         {"start": 45, "end": 70, "title": "b", "score": 8}])
        self.assertEqual(len(clean), 2)


class ColdOpenRenderPlanTest(unittest.TestCase):
    def setUp(self):
        clean, _ = snap([{"start": 10, "end": 41, "title": "a", "cold_open": [24.0, 28.5]}])
        self.m = clean[0]
        self.cfg = {"tighten": {"enabled": False}}

    def test_cold_open_is_the_first_group(self):
        groups = tighten.plan_keeps(WORDS, self.m, self.cfg)
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0], [tuple(self.m["cold_open"])])
        self.assertEqual(groups[1], [(self.m["start"], self.m["end"])])
        keeps = [k for g in groups for k in g]
        self.assertAlmostEqual(tighten.kept_seconds(keeps), self.m["duration"], places=1)

    def test_repeated_line_is_captioned_twice(self):
        groups = [render.snap_keeps(g, 30) for g in tighten.plan_keeps(WORDS, self.m, self.cfg)]
        keeps = [k for g in groups for k in g]
        remapped = tighten.remap_words(WORDS, keeps)
        co_dur = tighten.kept_seconds(groups[0])
        nobody = [w for w in remapped if w["word"] == "Nobody"]
        self.assertEqual(len(nobody), 2)
        self.assertLess(nobody[0]["start"], 0.2)
        self.assertGreater(nobody[1]["start"], co_dur)
        self.assertEqual([w["start"] for w in remapped], sorted(w["start"] for w in remapped),
                         "clip times only go forward")

    def test_tightening_applies_inside_the_cold_open(self):
        ws = sentences([("Setup line one here.", 0.3), ("More setup words now.", 0.3), ("And more context.", 0.3),
                        ("This is um the best.", 0.3), ("Then the story goes on.", 0.3)])
        um = next(w for w in ws if w["word"] == "um")
        m = {"start": 0.0, "end": ws[-1]["end"] + 0.2, "cold_open": [um["start"] - 0.7, um["end"] + 0.7]}
        groups = tighten.plan_keeps(ws, m, {"tighten": {}})
        self.assertGreater(len(groups[0]), 1, "the filler is cut from the cold open too")

    def test_face_samples_map_per_group(self):
        calls = []

        def fake_track(video, a, b, w, h, cfg):
            calls.append((a, b))
            return {"ratio": 1.0, "xs": [(0.5, 100.0 + a)]}

        groups = [[(24.0, 28.0)], [(10.0, 30.0)]]
        orig = render.face_track
        render.face_track = fake_track
        try:
            tr = render.track_keeps("v.mp4", groups, 1920, 1080, {})
        finally:
            render.face_track = orig
        self.assertEqual(calls, [(24.0, 28.0), (10.0, 30.0)])
        # Main-clip sample at source 10.5 lands at 4.0 + 0.5, not inside the cold open.
        self.assertEqual(tr["xs"], [(0.5, 124.0), (4.5, 110.0)])

    def test_caption_line_break_flag(self):
        ws = [{"word": "end", "start": 0.0, "end": 0.3}, {"word": "start", "start": 0.35, "end": 0.6,
                                                         "line_break": True}, {"word": "more", "start": 0.65, "end": 0.9}]
        self.assertEqual([[w["word"] for w in ln] for ln in group_lines(ws, 3, 0.6)], [["end"], ["start", "more"]])


class LoopEndTest(unittest.TestCase):
    def test_picks_a_sentence_end_before_a_pause(self):
        ws = sentences([("One two three four.", 0.4), ("Five six seven eight", 0.1), ("nine ten.", 0.05),
                        ("Eleven twelve.", 0.6), ("Thirteen fourteen.", 0.1), ("Fifteen", 0.1), TRAIL])
        ei = next(i for i, w in enumerate(ws) if w["word"] == "ten.")
        j = select.loop_end(ws, 0, ei, 0.0, 100.0)
        self.assertEqual(ws[j]["word"], "twelve.", "'ten.' has no pause after it; 'twelve.' does")

    def test_prefers_an_ending_that_leads_back_in(self):
        ws = sentences([("Start here now.", 0.5), ("That was wild.", 0.5), ("And you know what he said?", 0.5),
                        ("Nothing.", 0.5)])
        ei = next(i for i, w in enumerate(ws) if w["word"] == "wild.")
        j = select.loop_end(ws, 0, ei, 0.0, 100.0)
        self.assertEqual(ws[j]["word"], "said?")

    def test_respects_time_limits_and_returns_none(self):
        ws = sentences([("A b c d.", 0.05), ("E f g h.", 0.05), ("I j k l.", 0.05), TRAIL])
        self.assertIsNone(select.loop_end(ws, 0, 7, 0.0, 100.0), "no pause anywhere -> no loop point")
        ws = sentences([("A b c d.", 0.5), ("E f g h.", 0.5)])
        self.assertEqual(select.loop_end(ws, 0, 7, 0.0, ws[3]["end"] + 0.01), 3, "hi_t limits the end")

    def test_snap_trims_padding(self):
        clean, warns = snap([{"start": 10, "end": 41, "title": "a", "loop": True}])
        m = clean[0]
        self.assertTrue(m.get("loop"))
        last = max((w for w in WORDS if w["end"] <= m["end"]), key=lambda w: w["end"])
        first = min((w for w in WORDS if w["start"] >= m["start"]), key=lambda w: w["start"])
        self.assertAlmostEqual(m["end"] - last["end"], select.LOOP_TAIL, places=2)
        self.assertAlmostEqual(first["start"] - m["start"], select.LOOP_PAD_BEFORE, places=2)
        self.assertTrue(last["word"].endswith((".", "?", "!")))
        self.assertEqual(warns, [])

    def test_no_clean_point_keeps_normal_ending(self):
        ws = sentences([(f"w{i} a b c.", 0.05) for i in range(30)])
        clean, warns = snap([{"start": 0, "end": 25, "title": "a", "loop": True}], words=ws)
        self.assertNotIn("loop", clean[0])
        self.assertTrue(any("no clean loop point" in w for w in warns))

    def test_stays_within_max_seconds(self):
        cfg = {**ON, "min_seconds": 10, "max_seconds": 20}
        clean, _ = snap([{"start": 10, "end": 30, "title": "a", "loop": True}], cfg=cfg)
        m = clean[0]
        self.assertLessEqual(m["end"] - m["start"], 20.0 + 0.01)

    def test_joined_clip_loops_on_its_last_part(self):
        clean, _ = snap([{"start": 10, "end": 76, "segments": [[10, 22], [62.4, 76]], "title": "j", "loop": True}])
        m = clean[0]
        self.assertTrue(m.get("loop"))
        last = max((w for w in WORDS if w["end"] <= m["segments"][-1][1]), key=lambda w: w["end"])
        self.assertAlmostEqual(m["segments"][-1][1] - last["end"], select.LOOP_TAIL, places=2)
        self.assertEqual(m["end"], m["segments"][-1][1])

    def test_off_ignores_with_one_warning(self):
        clean, warns = snap([{"start": 10, "end": 41, "title": "a", "loop": True}], cfg=OFF)
        self.assertNotIn("loop", clean[0])
        self.assertTrue(any("loop_endings is off" in w for w in warns))

    def test_fingerprint_changes_with_loop(self):
        meta = {"video": "v.mp4", "width": 1920, "height": 1080}
        keeps = [(10.0, 30.0)]
        plain = render.render_fingerprint(meta, keeps, {}, 1.0, "ass")
        self.assertEqual(plain, render.render_fingerprint(meta, keeps, {}, 1.0, "ass", loop=False))
        self.assertNotEqual(plain, render.render_fingerprint(meta, keeps, {}, 1.0, "ass", loop=True))


if __name__ == "__main__":
    unittest.main(verbosity=2)
