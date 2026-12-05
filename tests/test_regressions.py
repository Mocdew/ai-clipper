#!/usr/bin/env python3
"""Regression tests for issues #19 and #23.

    python3 tests/test_regressions.py

The ffmpeg tests are skipped without ffmpeg/ffprobe on PATH; everything needs
opencv-python-headless (skipped without it).
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

try:
    import cv2
except ImportError:  # pragma: no cover
    cv2 = None

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
needs_ffmpeg = unittest.skipIf(not (FFMPEG and FFPROBE), "ffmpeg/ffprobe not on PATH")


def _tiny_video(path: Path) -> Path:
    subprocess.run(
        [FFMPEG, "-y", "-f", "lavfi", "-i", "testsrc=duration=1:size=64x64:rate=5",
         "-pix_fmt", "yuv420p", str(path)],
        check=True, capture_output=True,
    )
    return path


@unittest.skipIf(cv2 is None, "opencv-python-headless is not installed")
class RegressionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp_path = Path(tmp.name)

    @needs_ffmpeg
    def test_ffprobe_reads_dash_prefixed_filename(self):
        """Local files starting with '-' must not be parsed as ffprobe options (#23)."""
        _tiny_video(self.tmp_path / "-intro.mp4")
        cwd = os.getcwd()
        os.chdir(self.tmp_path)
        self.addCleanup(os.chdir, cwd)
        from clipper import util

        info = util.media_info(Path("-intro.mp4"))
        self.assertTrue(info["has_video"])
        self.assertGreater(info["duration"], 0)

    @needs_ffmpeg
    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                     "a read-only folder can't block writes on Windows or as root")
    def test_frame_save_failure_is_not_reported_as_success(self):
        """cmd_frame must fail loudly when the frame image cannot be saved (#19)."""
        from clipper import cli
        from clipper.util import ClipperError

        folder = self.tmp_path / "clip"
        folder.mkdir()
        video = _tiny_video(self.tmp_path / "in.mp4")
        (folder / "meta.json").write_text(
            json.dumps({"video": str(video), "window": [0.0, 1.0]}), encoding="utf-8"
        )
        args = types.SimpleNamespace(folder=str(folder), at=None)
        folder.chmod(0o555)
        try:
            with self.assertRaisesRegex(ClipperError, "Couldn't save the frame image"):
                with contextlib.redirect_stdout(io.StringIO()):
                    cli.cmd_frame(args)
        finally:
            folder.chmod(0o755)
        self.assertFalse((folder / "frame_grid.jpg").exists())

    def test_face_track_logs_when_video_cannot_be_opened(self):
        """face_track must say when the capture can't open instead of silently returning 0% (#19)."""
        # Reach the capture-open path even on OpenCV builds without a Haar detector.
        for name, value in (("CascadeClassifier", lambda *a, **k: None),
                            ("data", types.SimpleNamespace(haarcascades=""))):
            if not hasattr(cv2, name):
                setattr(cv2, name, value)
                self.addCleanup(delattr, cv2, name)
        from clipper import render

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = render.face_track(str(self.tmp_path / "missing.mp4"), 0.0, 1.0, 640, 360, {})
        self.assertEqual(result, {"ratio": 0.0, "xs": [], "ws": []})
        self.assertIn("Couldn't open the video file", out.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
