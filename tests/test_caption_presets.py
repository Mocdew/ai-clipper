#!/usr/bin/env python3
"""Unit tests for caption presets and config layering. No ffmpeg needed.

    python3 tests/test_caption_presets.py
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper.captions import build_ass  # noqa: E402
from clipper.config import load_config  # noqa: E402
from clipper.util import ClipperError  # noqa: E402


class CaptionPresetTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_path = Path(self._tmp.name)

    def test_bold_is_the_existing_default(self):
        default = load_config(self.tmp_path)["captions"]
        got = load_config(self.tmp_path, overrides={"captions": {"preset": "bold"}})["captions"]
        self.assertEqual(build_ass([], 0, 1, default), build_ass([], 0, 1, got))

    def test_explicit_caption_values_win_across_layers(self):
        (self.tmp_path / "clipper.yaml").write_text("captions: {preset: minimal, font_size: 47, outline: 4}\n",
                                                    encoding="utf-8")
        campaigns = self.tmp_path / "campaigns"
        campaigns.mkdir()
        (campaigns / "demo.yaml").write_text("captions: {preset: boxed, outline: 5}\n", encoding="utf-8")
        style = load_config(self.tmp_path, "demo", {"captions": {"words_per_line": 2}})["captions"]
        self.assertEqual((style["font_size"], style["outline"], style["words_per_line"]), (47, 5, 2))
        self.assertIs(style["box"], True)
        self.assertIn(",100,100,0,0,3,5,", build_ass([], 0, 1, style))

    def test_minimal_and_unknown_preset(self):
        style = load_config(self.tmp_path, overrides={"captions": {"preset": "minimal"}})["captions"]
        self.assertLess(style["font_size"], 82)
        self.assertIs(style["uppercase"], False)
        with self.assertRaisesRegex(ClipperError, "captions.preset"):
            load_config(self.tmp_path, overrides={"captions": {"preset": "unknown"}})


if __name__ == "__main__":
    unittest.main(verbosity=2)
