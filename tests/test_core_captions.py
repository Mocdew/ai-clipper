#!/usr/bin/env python3
"""Unit tests for captions.py: line grouping and the .ass file (karaoke timing, gaps,
uppercase, escaping). No ffmpeg needed.

    python3 tests/test_core_captions.py
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import captions  # noqa: E402

STYLE = {"words_per_line": 3, "pause_break": 0.6, "uppercase": True, "karaoke": True}


def w(word, a, b):
    return {"word": word, "start": a, "end": b}


def ts(t: str) -> float:
    h, m, s = t.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def events(ass: str) -> list[tuple[float, float, str]]:
    """(start, end, text) of every Dialogue line."""
    out = []
    for line in ass.splitlines():
        if line.startswith("Dialogue:"):
            parts = line.split(",", 9)
            out.append((ts(parts[1]), ts(parts[2]), parts[9]))
    return out


def plain(text: str) -> str:
    return re.sub(r"\{[^}]*\}", "", text)


class GroupLinesTest(unittest.TestCase):
    def test_words_per_line(self):
        words = [w(f"w{i}", i * 0.3, i * 0.3 + 0.25) for i in range(7)]
        self.assertEqual([len(ln) for ln in captions.group_lines(words, 3, 0.6)], [3, 3, 1])

    def test_pause_and_sentence_end_break(self):
        words = [w("one", 0, 0.2), w("two.", 0.3, 0.5), w("three", 0.6, 0.8), w("four", 2.0, 2.2)]
        lines = captions.group_lines(words, 5, 0.6)
        self.assertEqual([[x["word"] for x in ln] for ln in lines], [["one", "two."], ["three"], ["four"]])

    def test_empty(self):
        self.assertEqual(captions.group_lines([], 3, 0.6), [])


class BuildAssTest(unittest.TestCase):
    def test_karaoke_one_event_per_word(self):
        words = [w("hey", 10.0, 10.3), w("there", 10.4, 10.7), w("friend", 10.8, 11.2)]
        ev = events(captions.build_ass(words, 10.0, 20.0, STYLE))
        self.assertEqual(len(ev), 3)
        # Times are relative to the clip start and the word events tile the line with no gaps.
        self.assertAlmostEqual(ev[0][0], 0.0)
        self.assertAlmostEqual(ev[0][1], ev[1][0])
        self.assertAlmostEqual(ev[1][1], ev[2][0])
        self.assertAlmostEqual(ev[1][0], 0.4)
        self.assertAlmostEqual(ev[2][1], 1.35)  # last word end + 0.15 (no next line close by)
        for i, (_, _, text) in enumerate(ev):
            self.assertEqual(plain(text), "HEY THERE FRIEND")
            highlighted = re.findall(r"\\fscx108\\fscy108\}([^{]+)\{", text)
            self.assertEqual(highlighted, [["HEY", "THERE", "FRIEND"][i]])

    def test_small_gaps_are_closed(self):
        words = [w("a", 0.0, 0.3), w("b", 0.4, 0.7), w("c", 0.8, 1.0),  # line 1
                 w("d", 1.2, 1.5)]                                       # line 2, 0.2 s later
        ev = events(captions.build_ass(words, 0.0, 5.0, {**STYLE, "karaoke": False}))
        self.assertEqual(len(ev), 2)
        self.assertAlmostEqual(ev[0][1], ev[1][0])  # no flicker between lines

    def test_big_gaps_stay_open(self):
        words = [w("a", 0.0, 0.3), w("b", 0.4, 0.7), w("c", 0.8, 1.0), w("d", 3.0, 3.3)]
        ev = events(captions.build_ass(words, 0.0, 5.0, {**STYLE, "karaoke": False}))
        self.assertAlmostEqual(ev[0][1], 1.15)
        self.assertAlmostEqual(ev[1][0], 3.0)

    def test_clip_bounds(self):
        words = [w("before", 1.0, 1.5), w("inside", 5.0, 5.5), w("after", 12.0, 12.5)]
        ev = events(captions.build_ass(words, 4.0, 10.0, STYLE))
        self.assertEqual([plain(t) for _, _, t in ev], ["INSIDE"])
        self.assertTrue(all(0 <= a < b <= 6.0 for a, b, _ in ev))

    def test_uppercase_off(self):
        words = [w("Hello", 0, 0.4), w("world", 0.5, 0.9)]
        ev = events(captions.build_ass(words, 0, 3, {**STYLE, "uppercase": False, "karaoke": False}))
        self.assertEqual(ev[0][2], "Hello world")

    def test_braces_and_backslashes_are_escaped(self):
        words = [w("{evil}", 0, 0.4), w("back\\slash", 0.5, 0.9), w("\\N", 1.0, 1.4)]
        ev = events(captions.build_ass(words, 0, 3, {**STYLE, "karaoke": False, "uppercase": False}))
        self.assertEqual(ev[0][2], "(evil) backslash N")
        ev = events(captions.build_ass(words, 0, 3, {**STYLE, "uppercase": False}))
        for _, _, text in ev:
            self.assertNotIn("{evil}", text)
            self.assertEqual(plain(text), "(evil) backslash N")

    def test_style_header(self):
        ass = captions.build_ass([], 0, 1, {"font": "Inter", "font_size": 70, "color": "#112233",
                                            "position_y": 0.8})
        style = next(ln for ln in ass.splitlines() if ln.startswith("Style: Cap,"))
        self.assertIn("Style: Cap,Inter,70,&H00332211,", style)
        self.assertTrue(style.endswith(f",{round(0.2 * captions.H)},1"))
        self.assertEqual(events(ass), [])

    def test_timestamp_format(self):
        self.assertEqual(captions._ts(3725.456), "1:02:05.46")
        self.assertEqual(captions._ts(-1), "0:00:00.00")


if __name__ == "__main__":
    unittest.main(verbosity=2)
