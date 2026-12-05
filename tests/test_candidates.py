#!/usr/bin/env python3
"""Unit tests for the candidate shortlist (NMS, spread limit, topic shifts). No ffmpeg, no network.

    python3 tests/test_candidates.py          (or: python3 -m pytest tests/test_candidates.py)
"""
from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import numpy as np  # noqa: E402

from clipper import select, topics  # noqa: E402
from clipper.bench import synthetic_transcript  # noqa: E402
from clipper.transcribe import all_words  # noqa: E402

CFG = {"min_seconds": 20, "max_seconds": 60, "candidates": {"topic_model": "tfidf"}}


def cand(start, end, raw):
    return {"start": start, "end": end, "raw": raw}


class NmsTest(unittest.TestCase):
    def test_iou(self):
        self.assertAlmostEqual(select.window_iou(cand(0, 10, 0), cand(5, 15, 0)), 5 / 15)
        self.assertEqual(select.window_iou(cand(0, 10, 0), cand(10, 20, 0)), 0.0)

    def test_keeps_best_of_overlapping(self):
        cs = [cand(0, 30, 1.0), cand(2, 32, 3.0), cand(4, 34, 2.0), cand(40, 70, 0.5)]
        kept = select.nms(cs, iou=0.35)
        self.assertEqual([c["raw"] for c in kept], [3.0, 0.5])

    def test_small_overlap_survives(self):
        # IoU of (0,30) and (25,55) = 5/55 < 0.35: both stay, best first.
        kept = select.nms([cand(0, 30, 1.0), cand(25, 55, 2.0)], iou=0.35)
        self.assertEqual([c["start"] for c in kept], [25, 0])

    def test_threshold_is_inclusive(self):
        # IoU of (0,20) and (5,25) = 15/25 = 0.6: dropped just below that threshold, kept at it.
        kept = select.nms([cand(0, 20, 2.0), cand(5, 25, 1.0)], iou=0.6 - 1e-9)
        self.assertEqual(len(kept), 1)
        kept = select.nms([cand(0, 20, 2.0), cand(5, 25, 1.0)], iou=0.6 + 1e-9)
        self.assertEqual(len(kept), 2)


class SpreadTest(unittest.TestCase):
    def max_in_any_window(self, chosen, width):
        ts = sorted(c["start"] for c in chosen)
        return max((sum(1 for q in ts if p <= q <= p + width) for p in ts), default=0)

    def test_hot_section_capped(self):
        # 20 strong candidates in the first 5% of a 1000 s video, 20 weak ones spread out.
        hot = [cand(i * 2.0, i * 2.0 + 30, 10 - i * 0.01) for i in range(20)]
        rest = [cand(100 + i * 45.0, 130 + i * 45.0, 1 - i * 0.01) for i in range(20)]
        k = 10
        chosen = select.spread_limit(hot + rest, k, 0, 1000)
        self.assertEqual(len(chosen), k)
        cap = math.ceil(0.3 * k)
        self.assertLessEqual(self.max_in_any_window(chosen, 100), cap)
        self.assertEqual(sum(1 for c in chosen if c["start"] < 50), cap, "the hot section still gets its share")
        self.assertEqual(chosen[0]["raw"], 10, "best first")

    def test_sliding_not_fixed_bins(self):
        # 3 candidates straddling a fixed bin edge (95, 100, 105) are within one 10% stretch.
        cs = [cand(95, 120, 3), cand(100, 125, 2), cand(105, 130, 1), cand(500, 530, 0.5)]
        chosen = select.spread_limit(cs, 4, 0, 1000, max_share=0.5)   # cap = 2
        self.assertEqual([c["start"] for c in chosen], [95, 100, 500])

    def test_short_list_not_padded(self):
        cs = [cand(0, 30, 2), cand(5, 35, 1)]
        self.assertEqual(len(select.spread_limit(cs, 30, 0, 100)), 2)


class TopicsTest(unittest.TestCase):
    def test_tfidf_unit_vectors_and_stopwords(self):
        vs = topics.tfidf_vectors(["The money was gone.", "We made money and money.", "Cats sleep a lot."])
        for v in vs:
            self.assertAlmostEqual(math.sqrt(sum(x * x for x in v.values())), 1.0, places=6)
        self.assertNotIn("the", vs[0])
        self.assertIn("money", vs[1])

    def test_depth_finds_the_dip(self):
        sims = np.array([0.8, 0.7, 0.75, 0.1, 0.7, 0.8, 0.75])
        d = topics.depth_scores(sims)
        self.assertEqual(int(np.argmax(d)), 3)
        # Climbing left stops at the first drop (0.75), climbing right reaches 0.8.
        self.assertAlmostEqual(d[3], (0.75 - 0.1) + (0.8 - 0.1))

    def test_shift_between_two_subjects(self):
        a = ["We cooked pasta with garlic and tomato sauce.", "The pasta needs salted boiling water.",
             "Fresh tomato sauce beats the jar.", "Garlic burns fast in hot oil.", "Taste the sauce before serving."]
        b = ["The rocket engine failed during launch.", "Engineers studied the rocket telemetry.",
             "Launch windows depend on orbit.", "The engine nozzle cracked under heat.", "Orbit insertion needs speed."]
        texts = a + b
        times = [float(i * 5 + 4) for i in range(len(texts))]
        data = topics.build_topics(texts, times, CFG, method="tfidf")
        z = np.array(data["depth_z"])
        self.assertEqual(int(np.argmax(z)), 4, "the gap after the last cooking sentence")
        tv = topics.TopicView(data)
        tv.SHIFT_Z = 1.0
        self.assertGreater(tv.shift_in(10, 40), 0, "a window centred on the change is flagged")
        self.assertEqual(tv.shift_in(21, 60), 0, "the change near the window's start is fine")

    def test_off_and_too_short(self):
        self.assertEqual(topics.build_topics(["a b c"] * 3, [1, 2, 3], CFG)["method"], "off")
        cfg = dict(CFG, candidates={"topic_model": "off"})
        self.assertEqual(topics.wanted_method(cfg), "off")
        self.assertEqual(topics.wanted_method({"_profile": {"name": "lite"}}), "tfidf")
        self.assertEqual(topics.wanted_method({}), "minilm")


class GenerateTest(unittest.TestCase):
    def setUp(self):
        self.trans = synthetic_transcript(600)
        self.words = all_words(self.trans)
        self.loud = {"peaks": [float(t) for t in range(300, 310)]}

    def test_shortlist_properties(self):
        k = 12
        cs = select.generate_candidates(self.trans, self.loud, None, CFG, k=k)
        self.assertTrue(1 <= len(cs) <= k)
        self.assertEqual([c["id"] for c in cs], list(range(1, len(cs) + 1)))
        self.assertEqual(cs, sorted(cs, key=lambda c: -c["raw"]))
        for c in cs:
            self.assertTrue(20 <= c["end"] - c["start"] <= 60)
            self.assertTrue(1 <= c["score"] <= 10)
        for i, c in enumerate(cs):
            for d in cs[i + 1:]:
                self.assertLessEqual(select.window_iou(c, d), select.CANDIDATE_NMS_IOU)
        width = (self.words[-1]["end"] - self.words[0]["start"]) * 0.1
        ts = sorted(c["start"] for c in cs)
        self.assertLessEqual(max(sum(1 for q in ts if p <= q <= p + width) for p in ts), math.ceil(0.3 * k))
        self.assertTrue(any("LOUD" in f for c in cs for f in c["fired"]), "the loud section is labelled")

    def test_banned_words_and_ads(self):
        cfg = dict(CFG, campaign={"banned_words": ["fired"]})
        cs = select.generate_candidates(self.trans, self.loud, None, cfg, k=30)
        self.assertFalse(any("fired" in c["text"].lower() for c in cs))
        cs = select.generate_candidates(self.trans, self.loud, None, CFG, k=None)
        ads = [c for c in cs if c["features"].get("ad")]
        self.assertTrue(ads and all("-AD READ?" in c["fired"] for c in ads))

    def test_record_has_context_and_sentences(self):
        c = select.generate_candidates(self.trans, self.loud, None, CFG, k=5)[0]
        r = select.candidate_record(c, self.words, before=15, after=10)
        self.assertEqual(r["text"], " ".join(s["text"] for s in r["sentences"]))
        self.assertAlmostEqual(r["sentences"][0]["t"], r["start"], places=2)
        if r["start"] > 16:
            self.assertTrue(r["context_before"])
        self.assertTrue(all(r["start"] - 15 <= s["t"] < r["start"] for s in r["context_before"]))
        self.assertTrue(all(r["end"] < s["t"] <= r["end"] + 10 for s in r["context_after"]))

    def test_heuristic_still_picks_spread_non_overlapping(self):
        picks = select.heuristic_pick(self.trans, self.loud, CFG, 5)
        self.assertEqual(len(picks), 5)
        for i, p in enumerate(picks):
            for q in picks[i + 1:]:
                self.assertFalse(p["start"] < q["end"] + 1 and q["start"] < p["end"] + 1)
            self.assertEqual(len(p["captions"]), 3)


if __name__ == "__main__":
    unittest.main(verbosity=1)
