#!/usr/bin/env python3
"""Unit tests for the hook headline overlay. No ffmpeg needed.

    python3 tests/test_headline.py          (or: python3 -m pytest tests/test_headline.py)
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import select  # noqa: E402
from clipper.captions import build_ass, headline_ass, wrap_headline  # noqa: E402


class WrapTest(unittest.TestCase):
    def test_short_headline_is_one_line(self):
        self.assertEqual(wrap_headline("He quit on day one", 22), ["He quit on day one"])

    def test_long_headline_splits_evenly(self):
        lines = wrap_headline("Why nobody tells you the truth about money", 22)
        self.assertEqual(lines, ["Why nobody tells you", "the truth about money"])
        self.assertTrue(all(len(x) <= 22 for x in lines))

    def test_too_long_is_cut_with_ellipsis(self):
        lines = wrap_headline("This one sentence is way too long to fit on two short lines at all honestly", 22)
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[-1].endswith("…"))
        self.assertTrue(all(len(x) <= 22 for x in lines))

    def test_never_breaks_a_word_and_handles_empty(self):
        self.assertEqual(wrap_headline("Supercalifragilisticexpialidocious", 10), ["Supercalifragilisticexpialidocious"])
        self.assertEqual(wrap_headline("   ", 22), [])

    def test_extra_spaces_collapse(self):
        self.assertEqual(wrap_headline("  a   b  ", 22), ["a b"])


class HeadlineAssTest(unittest.TestCase):
    WORDS = [{"word": "hello", "start": 0.2, "end": 0.6}, {"word": "there.", "start": 0.7, "end": 1.0}]

    def test_event_ends_at_seconds_with_fade(self):
        style, ev = headline_ass("He quit on day one", 3.0, 30.0, {"fade_out": 0.3})
        self.assertTrue(style.startswith("Style: Headline,"))
        self.assertIn(",3,18,0,8,", style)  # BorderStyle 3 (box), padding, top-centre alignment
        self.assertRegex(ev, r"^Dialogue: 1,0:00:00\.00,0:00:03\.00,Headline,")
        self.assertIn(r"{\fad(0,300)}He quit on day one", ev)

    def test_capped_at_clip_length_and_two_lines(self):
        _, ev = headline_ass("Why nobody tells you the truth about money", 5.0, 2.5, {})
        self.assertIn(",0:00:02.50,Headline,", ev)
        self.assertEqual(ev.count(r"\N"), 1)

    def test_escapes_braces_and_uppercase(self):
        _, ev = headline_ass("a {b} c", 3.0, 10.0, {"uppercase": True})
        self.assertIn("A (B) C", ev)
        self.assertEqual(ev.count("{"), 1)  # only the fade tag

    def test_position_and_colors(self):
        style, _ = headline_ass("x", 3, 10, {"text_color": "#112233", "box_color": "#AABBCC"}, position_y=0.1)
        f = style.strip().split(",")
        self.assertEqual(f[3], "&H00332211")          # text
        self.assertEqual(f[5], "&H00CCBBAA")          # box (outline colour for BorderStyle 3)
        self.assertEqual(int(f[-2]), 192)             # MarginV = 0.1 * 1920
        square, _ = headline_ass("x", 3, 10, {}, position_y=0.1, play_h=1080)   # 1:1 output
        self.assertEqual(int(square.strip().split(",")[-2]), 108)
        ass = build_ass([], 0, 5, {}, play_res=(1080, 1080), headline=headline_ass("Hook", 3, 5, {}, play_h=1080))
        self.assertIn("PlayResY: 1080", ass)
        self.assertIn("Style: Headline,", ass)

    def test_build_ass_unchanged_without_headline(self):
        # Clips rendered before this feature keep their fingerprint (no re-render).
        plain = build_ass(self.WORDS, 0, 5, {})
        self.assertNotIn("Headline", plain)
        with_h = build_ass(self.WORDS, 0, 5, {}, headline=headline_ass("Hook", 3, 5, {}))
        self.assertTrue(with_h.startswith(plain.split("\n[Events]")[0]))
        self.assertEqual(len(re.findall(r"^Dialogue: 1,.*Headline", with_h, re.M)), 1)
        self.assertEqual(with_h.count("Dialogue: 0,"), plain.count("Dialogue: 0,"))

    def test_headline_only_without_caption_words(self):
        ass = build_ass([], 0, 5, {}, headline=headline_ass("Hook", 3, 5, {}))
        self.assertEqual(ass.count("Dialogue:"), 1)


class MomentFieldTest(unittest.TestCase):
    def test_parse_llm_json_keeps_headline(self):
        r = select.parse_llm_json('[{"start": 10, "end": 40, "title": "t", "headline": "He quit on day one"}]')
        self.assertEqual(r[0]["headline"], "He quit on day one")

    def test_snap_keeps_headline(self):
        words = []
        t = 0.0
        for s in range(20):
            for k in range(6):
                words.append({"word": f"w{s}_{k}" + ("." if k == 5 else ""), "start": round(t, 3),
                              "end": round(t + 0.3, 3)})
                t += 0.35
            t += 0.3
        cfg = {"min_seconds": 5, "max_seconds": 30}
        out, _ = select.snap_moments([{"start": 2.4, "end": 15.0, "title": "T", "score": 5,
                                       "headline": "  Wait   for it "}], words, cfg)
        self.assertEqual(out[0]["headline"], "Wait for it")
        out, _ = select.snap_moments([{"start": 2.4, "end": 15.0, "title": "T", "score": 5}], words, cfg)
        self.assertNotIn("headline", out[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
