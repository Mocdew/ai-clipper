#!/usr/bin/env python3
"""Unit tests for the moment-selection benchmark metrics. No ffmpeg or Whisper needed.

    python3 tests/test_bench.py          (or: python3 -m pytest tests/test_bench.py)

Every expected number below is worked out by hand in the comment next to it.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import bench  # noqa: E402
from clipper.util import ClipperError  # noqa: E402


def m(s, e, **kw):
    return {"start": s, "end": e, **kw}


class IoUTest(unittest.TestCase):
    def test_identical(self):
        self.assertEqual(bench.iou((10, 40), (10, 40)), 1.0)

    def test_partial(self):
        # overlap 20-40 = 20 s, union 10-50 = 40 s -> 0.5
        self.assertAlmostEqual(bench.iou((10, 40), (20, 50)), 0.5)
        # overlap 30-40 = 10, union 0-60 = 60 -> 1/6
        self.assertAlmostEqual(bench.iou((0, 40), (30, 60)), 10 / 60)

    def test_contained(self):
        # 20-30 inside 0-40: overlap 10, union 40 -> 0.25
        self.assertAlmostEqual(bench.iou((0, 40), (20, 30)), 0.25)

    def test_disjoint_or_touching(self):
        self.assertEqual(bench.iou((0, 10), (20, 30)), 0.0)
        self.assertEqual(bench.iou((0, 10), (10, 20)), 0.0)

    def test_symmetric(self):
        self.assertEqual(bench.iou((5, 25), (15, 45)), bench.iou((15, 45), (5, 25)))


class MatchTest(unittest.TestCase):
    GOLD = [m(0, 30), m(100, 130)]

    def test_best_of_several(self):
        # vs gold 0: overlap 20-30 = 10, union 0-50 = 50 -> 0.2; vs gold 1: none
        self.assertEqual(bench.best_match(m(20, 50), self.GOLD), (0, 0.2))
        # vs gold 1: overlap 100-120 = 20, union 95-130 = 35
        gi, v = bench.best_match(m(95, 120), self.GOLD)
        self.assertEqual(gi, 1)
        self.assertAlmostEqual(v, 20 / 35)

    def test_no_overlap(self):
        self.assertEqual(bench.best_match(m(50, 80), self.GOLD), (None, 0.0))


class ScoreCaseTest(unittest.TestCase):
    GOLD = [m(10, 40, hook_at=12), m(100, 130, hook_at=100), m(200, 230, hook_at=205)]

    def test_hand_computed(self):
        picks = [
            m(12, 42),    # gold 0: overlap 12-40 = 28, union 10-42 = 32 -> 0.875 hit; hook |12-12| = 0
            m(104, 130),  # gold 1: overlap 26, union 30 -> 0.867 hit; hook |104-100| = 4
            m(300, 340),  # nothing -> miss
            m(195, 205),  # gold 2: overlap 5, union 195-230 = 35 -> 0.14 miss; 10 s long
        ]
        sc = bench.score_case(picks, self.GOLD, k=5, min_s=20, max_s=60)
        self.assertEqual(sc["picks"], 4)
        self.assertEqual(sc["precision"], 0.5)          # 2 of 4 picks hit
        self.assertAlmostEqual(sc["recall"], 0.6667)    # gold 0 and 1 of 3
        self.assertEqual(sc["hook_error"], 2.0)         # median(0, 4)
        self.assertEqual(sc["length_ok"], 0.75)         # 30, 26, 40 ok; 10 too short
        self.assertEqual(sc["matched"], [0, 1, None, None])

    def test_top_k_only(self):
        picks = [m(300, 330), m(10, 40)]  # the hit is 2nd, so k=1 sees only the miss
        sc = bench.score_case(picks, self.GOLD, k=1, min_s=20, max_s=60)
        self.assertEqual((sc["picks"], sc["precision"], sc["recall"], sc["hook_error"]), (1, 0.0, 0.0, None))
        sc = bench.score_case(picks, self.GOLD, k=2, min_s=20, max_s=60)
        self.assertEqual((sc["precision"], sc["recall"]), (0.5, round(1 / 3, 4)))

    def test_threshold_boundary(self):
        # overlap 10-25 = 15, union 10-60 = 50 -> IoU 0.3 exactly: counts as a hit
        gold = [m(10, 60)]
        self.assertEqual(bench.score_case([m(10, 25)], gold, 5, 0, 100)["precision"], 1.0)
        # overlap 10-24 = 14, union 50 -> 0.28: miss
        self.assertEqual(bench.score_case([m(10, 24)], gold, 5, 0, 100)["precision"], 0.0)

    def test_two_picks_one_gold(self):
        # Both picks overlap gold 1 enough: both count for precision, gold 1 counts once for recall.
        picks = [m(100, 118), m(118, 135)]  # IoU 18/30 = 0.6 and 12/35 = 0.34
        sc = bench.score_case(picks, self.GOLD, 5, 0, 100)
        self.assertEqual(sc["precision"], 1.0)
        self.assertAlmostEqual(sc["recall"], 0.3333)
        self.assertEqual(sc["hook_error"], 9.0)  # median(|100-100|, |118-100|)

    def test_no_picks(self):
        sc = bench.score_case([], self.GOLD, 5, 20, 60)
        self.assertEqual((sc["precision"], sc["recall"], sc["hook_error"], sc["length_ok"]), (0.0, 0.0, None, None))


class AverageCompareTest(unittest.TestCase):
    def test_average_skips_missing(self):
        av = bench.average([{"precision": 1.0, "recall": 0.5, "hook_error": 2.0, "length_ok": 1.0},
                            {"precision": 0.5, "recall": 0.0, "hook_error": None, "length_ok": 0.5}])
        self.assertEqual(av, {"precision": 0.75, "recall": 0.25, "hook_error": 2.0, "length_ok": 0.75, "cases": 2})

    def test_regressions(self):
        old = {"average": {"precision": 0.8, "recall": 0.5, "hook_error": 1.0, "length_ok": 1.0},
               "cases": {"a": {"precision": 0.8, "recall": 0.5, "hook_error": 1.0, "length_ok": 1.0},
                         "gone": {"precision": 1.0}}}
        new = {"average": {"precision": 0.6, "recall": 0.75, "hook_error": 1.02, "length_ok": 1.0},
               "cases": {"a": {"precision": 0.6, "recall": 0.75, "hook_error": 3.0, "length_ok": 1.0},
                         "b": {"error": "skipped"}}}
        rows = bench.compare_results(new, old)
        worse = {(r["case"], r["metric"]) for r in rows if r["worse"]}
        # precision dropped; hook error rose 2 s on case a (0.02 s on average is noise); recall improved
        self.assertEqual(worse, {("AVERAGE", "precision"), ("a", "precision"), ("a", "hook_error")})
        self.assertEqual({r["case"] for r in rows}, {"AVERAGE", "a"})
        self.assertIn("3 regression(s)", bench.format_compare(rows, {"settings": {}}, {"settings": {}}))


class LabelsTest(unittest.TestCase):
    def write(self, d: Path, data) -> Path:
        case = d / "case one"
        case.mkdir()
        (case / "labels.json").write_text(json.dumps(data), encoding="utf-8")
        return case

    def test_time_strings_and_default_hook(self):
        with tempfile.TemporaryDirectory() as d:
            case = bench.load_case(self.write(Path(d), {"source": "x.mp4", "gold": [
                {"start": "1:00", "end": "1:30"}, {"start": 5, "end": 30, "hook_at": 7}]}))
        self.assertEqual(case["gold"][0]["start"], 60.0)
        self.assertEqual(case["gold"][0]["hook_at"], 60.0)
        self.assertEqual(case["gold"][1]["hook_at"], 7.0)
        self.assertEqual(case["name"], "case one")

    def test_bad_labels(self):
        for data in ({"gold": [{"start": 1, "end": 30}]}, {"source": "x", "gold": []},
                     {"source": "x", "gold": [{"start": 30, "end": 10}]}):
            with tempfile.TemporaryDirectory() as d, self.assertRaises(ClipperError):
                bench.load_case(self.write(Path(d), data))

    def test_synthetic_window(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / "work"
            bench.prepare_synthetic({"name": "s", "start": 100, "end": 150,
                                     "synthetic": {"seconds": 180, "loud": [[90, 103.5]]}}, folder)
            tr = json.loads((folder / "transcript.json").read_text(encoding="utf-8"))
            loud = json.loads((folder / "loudness.json").read_text(encoding="utf-8"))
            words = [w for s in tr["segments"] for w in s["words"]]
        self.assertTrue(words and all(100 <= w["start"] and w["end"] <= 150 for w in words))
        self.assertEqual(loud["peaks"], [100.0, 101.0, 102.0, 103.0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
