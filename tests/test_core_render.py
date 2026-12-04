#!/usr/bin/env python3
"""Unit tests for the pure parts of render.py: the face-crop camera-cut expression and the
filtergraph for each reframe mode. No ffmpeg or OpenCV needed.

    python3 tests/test_core_render.py
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import render  # noqa: E402
from clipper.util import ClipperError  # noqa: E402

SRC_W, SRC_H, CROP_W = 1920, 1080, 608


def track(points):
    """points: [(t0, t1, x)] -> a face track with a sample every 0.5 s at face center x."""
    xs = []
    for t0, t1, x in points:
        t = t0
        while t < t1:
            xs.append((t, x))
            t += 0.5
    return {"ratio": 1.0, "xs": xs}


def crop_values(expr: str) -> list[int]:
    return [int(v) for v in re.findall(r"(?:\\,|^)(-?\d+)(?=\\,|\)|$)", expr)]


class EvenTest(unittest.TestCase):
    def test_even(self):
        self.assertEqual([render._even(x) for x in (4, 5, 5.6, 7.4, 0, 1)], [4, 4, 6, 6, 0, 0])


class FaceCropExprTest(unittest.TestCase):
    def expr(self, tr, dur=20.0, min_shot=2.0):
        return render.face_crop_x_expr(tr, SRC_W, CROP_W, dur, min_shot)

    def test_no_faces_centers(self):
        self.assertEqual(self.expr({"ratio": 0, "xs": []}), str((SRC_W - CROP_W) // 2))

    def test_one_shot_is_a_constant(self):
        self.assertEqual(self.expr(track([(0, 20, 960)])), str(960 - CROP_W // 2))

    def test_camera_cut(self):
        e = self.expr(track([(0, 10, 500), (10, 20, 1400)]))
        self.assertTrue(e.startswith("if(lt(t\\,10.00)\\,"), e)
        self.assertEqual(crop_values(e), [500 - CROP_W // 2, 1400 - CROP_W // 2])

    def test_short_shots_merge(self):
        # A 1 s glance to the other side is shorter than min_shot, so no camera cut.
        e = self.expr(track([(0, 10, 500), (10, 11, 1400), (11, 20, 520)]))
        self.assertNotIn("if(", e)

    def test_jitter_is_not_a_cut(self):
        e = self.expr(track([(0, 10, 900), (10, 20, 1000)]))  # moves 100 px < 15% of the width
        self.assertNotIn("if(", e)

    def test_clamped_to_the_frame(self):
        self.assertEqual(self.expr(track([(0, 20, 10)])), "0")
        self.assertEqual(self.expr(track([(0, 20, SRC_W - 5)])), str(SRC_W - CROP_W))


class BuildFilterTest(unittest.TestCase):
    CFG = {"blur_strength": 25, "split": {"facecam_share": 0.35, "facecam_box": [0.7, 0, 0.3, 0.3],
                                         "gameplay_box": [0, 0, 1, 1]}}

    def build(self, mode, zoom=1.0, crop=None, ass=None, fps=30, src="0:v"):
        return render.build_filter(mode, SRC_W, SRC_H, self.CFG, zoom, crop, ass, fps, src=src)

    def test_face(self):
        f = self.build("face", crop="if(lt(t\\,3.00)\\,100\\,700)")
        self.assertIn(f"[0:v]crop={CROP_W}:{SRC_H}:x=if(lt(t\\,3.00)\\,100\\,700):y=0", f)
        self.assertIn("scale=1080:1920", f)
        self.assertIn(f"x={(SRC_W - CROP_W) // 2}:", self.build("face"))

    def test_blur(self):
        f = self.build("blur")
        for part in ("split=2[bgsrc][fgsrc]", "boxblur=6:2", "force_original_aspect_ratio=decrease",
                     "overlay=(W-w)/2:(H-h)/2[base]"):
            self.assertIn(part, f)

    def test_split(self):
        f = self.build("split")
        top = render._even(1920 * 0.35)
        self.assertIn(f"scale=1080:{top}", f)
        self.assertIn(f"scale=1080:{1920 - top}", f)
        self.assertIn(f"crop={render._even(SRC_W * 0.3)}:{render._even(SRC_H * 0.3)}:{int(SRC_W * 0.7)}:0", f)
        self.assertIn("vstack=inputs=2[base]", f)

    def test_split_box_is_clamped(self):
        cfg = {"split": {"facecam_box": [0.9, 0.9, 0.5, 0.5]}}
        f = render.build_filter("split", SRC_W, SRC_H, cfg, 1.0, None, None, 30)
        self.assertIn(f"[cam]crop={render._even(SRC_W * 0.1)}:{render._even(SRC_H * 0.1)}:", f)

    def test_tail_zoom_and_subtitles(self):
        for mode in ("face", "blur", "split"):
            f = self.build(mode)
            self.assertTrue(f.endswith("[base]fps=30,format=yuv420p[v]"), f)
            self.assertNotIn("subtitles", f)
        f = self.build("blur", zoom=1.05, ass="clip 1.ass", fps=60)
        self.assertIn(f"[base]scale={render._even(1080 * 1.05)}:{render._even(1920 * 1.05)},crop=1080:1920[zoomed]", f)
        self.assertTrue(f.endswith("[zoomed]fps=60,format=yuv420p,subtitles=clip 1.ass[v]"), f)

    def test_custom_source_label(self):
        self.assertTrue(self.build("face", src="cv").startswith("[cv]crop="))

    def test_unknown_mode(self):
        with self.assertRaises(ClipperError):
            self.build("zoom")


if __name__ == "__main__":
    unittest.main(verbosity=2)
