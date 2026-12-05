#!/usr/bin/env python3
"""Unit tests for speaker-aware face framing (faces.py): track association, choosing who
talks (fake mouth energies + word timings), the camera path (smoothing, max speed, cut on a
speaker switch), two-shot spans and the ffmpeg crop expression. No video or model needed.

    python3 tests/test_faces.py          (or: python3 -m pytest tests/test_faces.py)
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import faces  # noqa: E402

SRC_W, SRC_H, CROP_W = 1920, 1080, 608
LEFT = [400, 300, 160, 160]    # a face on the left of a 1920x1080 frame
RIGHT = [1400, 320, 150, 150]  # a face on the right


def det(box, energy=0.0, jitter=0.0):
    x, y, w, h = box
    return {"box": [x + jitter, y + jitter, w, h], "score": 0.9, "energy": energy}


def two_people(seconds: float, talker, every: float = 0.5, rng=None):
    """Samples of a two-person shot. talker(t) -> 'L', 'R' or None; the talker's mouth moves."""
    rng = rng or np.random.default_rng(3)
    out = []
    for i in range(int(seconds / every)):
        t = i * every
        who = talker(t)
        el = (6.0 if who == "L" else 1.0) + rng.normal(0, 0.5)
        er = (6.0 if who == "R" else 1.0) + rng.normal(0, 0.5)
        out.append({"t": t, "dets": [det(LEFT, max(0, el), rng.normal(0, 3)),
                                     det(RIGHT, max(0, er), rng.normal(0, 3))]})
    return out


def words_for(turns, speakers=True):
    """[(start, end, 'S1')] -> fake words every 0.4 s, with speaker labels when asked."""
    out = []
    for a, b, s in turns:
        t = a
        while t + 0.3 <= b:
            w = {"start": round(t, 2), "end": round(t + 0.3, 2), "word": "w"}
            if speakers:
                w["speaker"] = s
            out.append(w)
            t += 0.4
    return out


class TrackTest(unittest.TestCase):
    def test_iou(self):
        self.assertAlmostEqual(faces.iou([0, 0, 10, 10], [0, 0, 10, 10]), 1.0)
        self.assertAlmostEqual(faces.iou([0, 0, 10, 10], [5, 0, 10, 10]), 50 / 150)
        self.assertEqual(faces.iou([0, 0, 10, 10], [20, 20, 5, 5]), 0.0)

    def test_two_faces_keep_their_ids(self):
        s = two_people(10, lambda t: "L")
        # The detector lists the faces in a different order on odd samples.
        for i, x in enumerate(s):
            if i % 2:
                x["dets"].reverse()
        self.assertEqual(faces.associate(s), 2)
        left_ids = {d["track"] for x in s for d in x["dets"] if d["box"][0] < 1000}
        right_ids = {d["track"] for x in s for d in x["dets"] if d["box"][0] > 1000}
        self.assertEqual(len(left_ids), 1)
        self.assertEqual(len(right_ids), 1)
        self.assertNotEqual(left_ids, right_ids)

    def test_moving_face_and_gaps(self):
        s = [{"t": i * 0.5, "dets": [det([300 + 20 * i, 300, 160, 160])]} for i in range(20)]
        s[5]["dets"] = []   # missed for one sample
        self.assertEqual(faces.associate(s), 1)
        s2 = [{"t": 0.0, "dets": [det(LEFT)]}, {"t": 5.0, "dets": [det(LEFT)]}]
        self.assertEqual(faces.associate(s2), 2)  # gone for longer than max_gap: a new track
        s3 = [{"t": 0.0, "dets": [det(LEFT)]}, {"t": 0.5, "dets": [det(RIGHT)]}]
        self.assertEqual(faces.associate(s3), 2)  # far away: not the same face


class ActiveSpeakerTest(unittest.TestCase):
    def setUp(self):
        # L talks 0-10 s, R 10-20 s, L again 20-30 s.
        self.turns = [(0.0, 10.0, "S1"), (10.0, 20.0, "S2"), (20.0, 30.0, "S1")]
        self.talker = lambda t: "L" if t < 10 or t >= 20 else "R"

    def _sides(self, samples, active):
        boxes = faces.track_boxes(samples)
        side = {k: ("L" if next(iter(b.values()))[0] < 1000 else "R") for k, b in boxes.items()}
        return [side.get(k) for k in active]

    def test_mouth_energy_picks_the_talker(self):
        s = two_people(30, self.talker)
        faces.associate(s)
        ch = faces.choose_active(s, words_for(self.turns, speakers=False), min_shot=2.0)
        sides = self._sides(s, ch["active"])
        times = [x["t"] for x in s]
        right = [sd == self.talker(t) for sd, t in zip(sides, times) if abs(t - 10) > 1.5 and abs(t - 20) > 1.5]
        self.assertGreater(np.mean(right), 0.95)

    def test_diarization_maps_speakers_to_faces(self):
        s = two_people(30, self.talker)
        faces.associate(s)
        ch = faces.choose_active(s, words_for(self.turns), min_shot=2.0)
        boxes = faces.track_boxes(s)
        left = next(k for k, b in boxes.items() if next(iter(b.values()))[0] < 1000)
        self.assertEqual(ch["mapping"].get("S1"), left)
        self.assertNotEqual(ch["mapping"].get("S2"), left)
        # With labels the switch lands within one sample of the real turn change.
        sides = self._sides(s, ch["active"])
        first_r = next(t for sd, t in zip(sides, [x["t"] for x in s]) if sd == "R")
        self.assertAlmostEqual(first_r, 10.0, delta=0.6)

    def test_flicker_is_held_for_min_shot(self):
        times = [i * 0.5 for i in range(20)]
        raw = ["A"] * 8 + ["B"] + ["A"] * 5 + ["B"] * 6
        held = faces.collapse_short_runs(raw, times, 2.0)
        self.assertEqual(held, ["A"] * 14 + ["B"] * 6)
        self.assertEqual(faces.collapse_short_runs([None, None, "A", None, "B", "B", "B", "B"],
                                                   [i * 0.5 for i in range(8)], 1.0),
                         ["A", "A", "A", "A", "B", "B", "B", "B"])

    def test_silence_keeps_the_last_speaker(self):
        turns = [(0.0, 8.0, "S1"), (14.0, 22.0, "S2")]   # 8-14 s nobody talks
        s = two_people(22, lambda t: "L" if t < 8 else ("R" if t >= 14 else None))
        faces.associate(s)
        ch = faces.choose_active(s, words_for(turns), min_shot=2.0)
        sides = self._sides(s, ch["active"])
        times = [x["t"] for x in s]
        self.assertTrue(all(sd == "L" for sd, t in zip(sides, times) if t < 13.5))

    def test_one_face_is_always_framed(self):
        s = [{"t": i * 0.5, "dets": [det(LEFT, 1.0)]} for i in range(10)]
        faces.associate(s)
        ch = faces.choose_active(s, [], 2.0)
        self.assertEqual(set(ch["active"]), {0})


class CameraTest(unittest.TestCase):
    def test_static_face_holds_still(self):
        times = [i * 0.5 for i in range(20)]
        targets = [960 + (5 if i % 2 else -5) for i in range(20)]   # jitter inside the dead zone
        p = faces.camera_pieces(times, targets, [0] * 20, CROP_W, SRC_W, 0.6, 10.0)
        xs = {faces.eval_pieces(p, t) for t in np.arange(0, 10, 0.1)}
        self.assertLess(max(xs) - min(xs), 1.0)
        self.assertLessEqual(len(p), 2)

    def test_max_pan_speed(self):
        times = [i * 0.5 for i in range(40)]
        targets = [500 if t < 5 else 1300 for t in times]   # the same person walks across
        p = faces.camera_pieces(times, targets, [0] * 40, CROP_W, SRC_W, 0.6, 20.0)
        xs = [faces.eval_pieces(p, t) for t in np.arange(0, 20, 0.05)]
        speed = max(abs(b - a) for a, b in zip(xs, xs[1:])) / 0.05
        self.assertLessEqual(speed, 0.6 * CROP_W * 1.05)       # never faster than max_pan_speed
        self.assertAlmostEqual(xs[-1], 1300 - CROP_W / 2, delta=CROP_W * 0.07)  # but gets there

    def test_cut_on_speaker_switch(self):
        times = [i * 0.5 for i in range(40)]
        targets = [480 if t < 10 else 1475 for t in times]
        active = [0 if t < 10 else 1 for t in times]
        p = faces.camera_pieces(times, targets, active, CROP_W, SRC_W, 0.6, 20.0)
        before, after = faces.eval_pieces(p, 9.99), faces.eval_pieces(p, 10.0)
        self.assertAlmostEqual(before, 480 - CROP_W / 2, delta=2)
        self.assertAlmostEqual(after, 1475 - CROP_W / 2, delta=2)   # a cut, not a pan

    def test_near_switch_pans(self):
        times = [i * 0.5 for i in range(40)]
        targets = [900 if t < 10 else 1000 for t in times]   # next speaker sits close by
        active = [0 if t < 10 else 1 for t in times]
        p = faces.camera_pieces(times, targets, active, CROP_W, SRC_W, 0.6, 20.0)
        self.assertLess(abs(faces.eval_pieces(p, 10.0) - faces.eval_pieces(p, 9.99)), 5)

    def test_clamped_to_the_frame(self):
        times = [0.0, 0.5, 1.0]
        p = faces.camera_pieces(times, [10, 10, 10], [0, 0, 0], CROP_W, SRC_W, 0.6, 1.5)
        self.assertEqual(faces.eval_pieces(p, 1.0), 0.0)
        p = faces.camera_pieces(times, [1915] * 3, [0] * 3, CROP_W, SRC_W, 0.6, 1.5)
        self.assertEqual(faces.eval_pieces(p, 1.0), SRC_W - CROP_W)

    def test_expression_and_simplify(self):
        pieces = [(0.0, 2.0, 100.0, 100.0), (2.0, 4.0, 100.0, 300.0), (4.0, 4.0001, 300.0, 300.0),
                  (4.0001, 6.0, 900.0, 900.0)]
        e = faces.crop_x_expr(pieces)
        self.assertTrue(e.startswith("if(lt(t\\,2.000)\\,100.0\\,"))
        self.assertEqual(e.count("if("), 3)
        # A long, gently curving path is simplified below MAX_PIECES.
        many = [(i * 0.1, (i + 1) * 0.1, 100 + i * 0.5, 100 + (i + 1) * 0.5) for i in range(1000)]
        self.assertEqual(len(faces.simplify(many)), 1)
        wiggly = [(i * 0.1, (i + 1) * 0.1, 100 + 50 * (i % 2), 100 + 50 * ((i + 1) % 2)) for i in range(1000)]
        self.assertLessEqual(len(faces.simplify(wiggly)), faces.MAX_PIECES)


class TwoShotTest(unittest.TestCase):
    def test_rapid_back_and_forth(self):
        times = [i * 0.5 for i in range(80)]
        # 0-12 s A alone; 12-30 s A and B swap every 3 s; 30-40 s B alone.
        raw = []
        for t in times:
            if t < 12:
                raw.append("A")
            elif t < 30:
                raw.append("A" if int((t - 12) // 3) % 2 else "B")
            else:
                raw.append("B")
        spans = faces.two_shot_spans(times, raw, 40.0)
        self.assertEqual(len(spans), 1)
        self.assertEqual(spans[0]["tracks"], ["A", "B"])
        self.assertAlmostEqual(spans[0]["start"], 10.5, delta=0.6)
        self.assertGreaterEqual(spans[0]["end"], 28.0)

    def test_slow_turns_stay_single(self):
        times = [i * 0.5 for i in range(80)]
        raw = ["A" if t < 15 else ("B" if t < 30 else "A") for t in times]   # 15 s apart
        self.assertEqual(faces.two_shot_spans(times, raw, 40.0), [])

    def test_panel_box(self):
        b = faces.panel_box([LEFT] * 5, SRC_W, SRC_H, 1080 / 960)
        x, y, w, h = b
        self.assertAlmostEqual(w / h, 1080 / 960, delta=0.02)
        self.assertTrue(0 <= x and x + w <= SRC_W and 0 <= y and y + h <= SRC_H)
        self.assertTrue(x <= LEFT[0] and LEFT[0] + LEFT[2] <= x + w)        # the face is inside
        face_cy = LEFT[1] + LEFT[3] / 2
        self.assertLess((face_cy - y) / h, 0.45)                              # in the upper part


class PlanTest(unittest.TestCase):
    def test_plan_two_people(self):
        turns = [(0, 6, "S1"), (6, 9, "S2"), (9, 12, "S1"), (12, 15, "S2"), (15, 18, "S1"), (18, 30, "S2")]
        talk = {"S1": "L", "S2": "R"}

        def talker(t):
            return next((talk[s] for a, b, s in turns if a <= t < b), None)

        s = two_people(30, talker)
        cfg = {"face": {"min_shot_seconds": 2.0, "max_pan_speed": 0.6, "two_speaker": "auto"}}
        plan = faces.plan_faces(s, words_for(turns), SRC_W, SRC_H, CROP_W, 30.0, 1080, 1920, cfg)
        self.assertEqual(plan["ratio"], 1.0)
        self.assertIn("2 faces framed", plan["note"])
        self.assertTrue(plan["two_shot"])
        sp = plan["two_shot"][0]
        self.assertEqual(len(sp["boxes"]), 2)
        self.assertLess(sp["boxes"][0][0], 1000)   # S1 (left) spoke first -> top panel
        # Square output: no stacking.
        plan = faces.plan_faces(two_people(30, talker), words_for(turns), SRC_W, SRC_H, 1080, 30.0, 1080, 1080, cfg)
        self.assertIsNone(plan["two_shot"])
        off = {"face": dict(cfg["face"], two_speaker="off")}
        self.assertIsNone(faces.plan_faces(two_people(30, talker), words_for(turns), SRC_W, SRC_H, CROP_W, 30.0,
                                           1080, 1920, off)["two_shot"])

    def test_no_faces(self):
        plan = faces.plan_faces([{"t": 0.0, "dets": []}], [], SRC_W, SRC_H, CROP_W, 1.0, 1080, 1920, {})
        self.assertEqual(plan["ratio"], 0.0)
        self.assertIsNone(plan["expr"])
        self.assertEqual(plan["cutoff"], 0.0)

    def test_cutoff_share(self):
        # Crop window fixed at x 0-600. Face boxes are [x, y, w, h] in source pixels.
        times, pieces = [0.0, 1.0, 2.0, 3.0], [(0.0, 4.0, 0.0, 0.0)]
        boxes = {0: {0: [100, 0, 200, 200], 1: [900, 0, 200, 200], 2: [500, 0, 200, 200]}}
        active = [0, 0, 0, None]   # inside, outside, sticking out on the right, no face
        self.assertAlmostEqual(faces.cutoff_share(times, boxes, active, pieces, 600), 2 / 3)
        two = [{"start": 0.5, "end": 1.5}]   # a two-shot shows both faces in panels: not counted
        self.assertAlmostEqual(faces.cutoff_share(times, boxes, active, pieces, 600, two), 1 / 2)
        self.assertEqual(faces.cutoff_share(times, boxes, active, [], 600), 0.0)
        # One person talks the whole time: the camera frames them, so nothing is cut off.
        plan = faces.plan_faces(two_people(30, lambda t: "L"), words_for([(0, 30, "S1")]), SRC_W, SRC_H, CROP_W,
                                30.0, 1080, 1920, {})
        self.assertEqual(plan["cutoff"], 0.0)

    def test_engine_and_fingerprint(self):
        self.assertEqual(faces.engine({}), "yunet")
        self.assertEqual(faces.engine({"face": {"detector": "haar"}}), "haar")
        self.assertIsNone(faces.fingerprint_key({"face": {"detector": "haar"}}, []))
        a = faces.fingerprint_key({}, [{"start": 1.0, "speaker": "S1"}])
        b = faces.fingerprint_key({}, [{"start": 1.0, "speaker": "S2"}])
        self.assertNotEqual(a, b)   # new speaker labels re-render face clips

    def test_mouth_energy(self):
        g0 = np.zeros((200, 200), np.uint8)
        g1 = g0.copy()
        d = {"box": [50, 50, 100, 100], "mouth": [80, 130, 120, 130]}
        g1[118:150, 70:130] = 120        # the mouth opens
        self.assertGreater(faces.mouth_energy(g0, g1, d), 20)
        g2 = np.full((200, 200), 120, np.uint8)  # everything changes (a cut / flash)
        self.assertEqual(faces.mouth_energy(g0, g2, d), 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
