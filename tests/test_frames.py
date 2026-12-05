#!/usr/bin/env python3
"""Unit tests for contact sheets (frames.py): layout math, time parsing, and a real sheet
from a tiny generated video (OpenCV only, no ffmpeg).

    python3 tests/test_frames.py          (or: python3 -m pytest tests/test_frames.py)
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import frames  # noqa: E402
from clipper.util import ClipperError  # noqa: E402


class LayoutTest(unittest.TestCase):
    def test_frame_times_are_slice_middles(self):
        self.assertEqual(frames.frame_times(0, 60), [5.0, 15.0, 25.0, 35.0, 45.0, 55.0])
        self.assertEqual(frames.frame_times(10, 10), [10] * 6)

    def test_landscape_fits_1600(self):
        tw, th = frames.tile_size(1920, 1080)
        W, H = frames.sheet_size((tw, th))
        self.assertLessEqual(W, 1600)
        self.assertGreater(W, 1550)
        self.assertAlmostEqual(tw / th, 16 / 9, places=1)
        self.assertEqual(H, 2 * th + 3 * frames.GAP)

    def test_vertical_is_capped_in_height(self):
        tw, th = frames.tile_size(1080, 1920)
        self.assertLessEqual(th, frames.TILE_MAX_H)
        self.assertAlmostEqual(tw / th, 9 / 16, places=2)

    def test_small_source_not_upscaled(self):
        self.assertEqual(frames.tile_size(320, 180), (320, 180))

    def test_bad_size(self):
        with self.assertRaises(ValueError):
            frames.tile_size(0, 100)


class RangesTest(unittest.TestCase):
    def test_single_and_range(self):
        self.assertEqual(frames.parse_ranges("12:30, 45:10-46:00"), [(735.0, 765.0), (2710.0, 2760.0)])

    def test_clamped_at_zero(self):
        self.assertEqual(frames.parse_ranges("0:05"), [(0.0, 20.0)])

    def test_errors(self):
        for bad in ("", "abc", "2:00-1:00"):
            with self.assertRaises(ClipperError):
                frames.parse_ranges(bad)


class SheetTest(unittest.TestCase):
    def test_real_sheet_and_cache(self):
        import cv2
        import numpy as np
        with tempfile.TemporaryDirectory() as d:
            d = Path(d) / "a folder with spaces"
            d.mkdir()
            vid = d / "v.mp4"
            w = cv2.VideoWriter(str(vid), cv2.VideoWriter_fourcc(*"mp4v"), 10, (640, 360))
            if not w.isOpened():
                self.skipTest("no mp4v encoder in this OpenCV build")
            for i in range(100):   # 10 s: black for the first 3 s, then grey
                w.write(np.full((360, 640, 3), 0 if i < 30 else 128, np.uint8))
            w.release()
            jobs = [{"name": "cand_1", "video": vid, "start": 0.0, "end": 9.0, "label": "#1"}]
            r = frames.make_sheets(d, jobs)[0]
            img = cv2.imread(r["path"])
            self.assertEqual([img.shape[1], img.shape[0]], r["size"])
            self.assertEqual(r["size"], list(frames.sheet_size(frames.tile_size(640, 360))))
            self.assertEqual(r["black"], [True, True, False, False, False, False])
            self.assertFalse(r["cached"])
            self.assertTrue(frames.make_sheets(d, jobs)[0]["cached"])
            jobs[0]["end"] = 8.0
            self.assertFalse(frames.make_sheets(d, jobs)[0]["cached"], "a new window redraws the sheet")


if __name__ == "__main__":
    unittest.main(verbosity=1)
