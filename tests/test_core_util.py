#!/usr/bin/env python3
"""Unit tests for util.py: time parsing/formatting and folder-name slugs.

    python3 tests/test_core_util.py
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper.util import fmt_time, is_url, parse_time, slugify  # noqa: E402


class ParseTimeTest(unittest.TestCase):
    def test_formats(self):
        for value, want in (("1:02:03", 3723.0), ("62:03", 3723.0), ("3723", 3723.0), ("90s", 90.0),
                            (3723, 3723.0), (1.5, 1.5), (" 1:30 ", 90.0), ("1.5", 1.5), ("0:00:07.25", 7.25),
                            ("45S", 45.0), (0, 0.0)):
            self.assertEqual(parse_time(value), want, repr(value))
            self.assertIsInstance(parse_time(value), float)

    def test_empty(self):
        for value in (None, "", "s", "  "):
            self.assertIsNone(parse_time(value), repr(value))

    def test_garbage_raises(self):
        for value in ("abc", "1:xx", "1::2:3:"):
            with self.assertRaises(ValueError, msg=repr(value)):
                parse_time(value)


class FmtTimeTest(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(fmt_time(0), "00:00")
        self.assertEqual(fmt_time(59.6), "01:00")
        self.assertEqual(fmt_time(605), "10:05")
        self.assertEqual(fmt_time(3723), "1:02:03")
        self.assertEqual(fmt_time(65, force_hours=True), "0:01:05")
        self.assertEqual(fmt_time(-5), "00:00")

    def test_round_trip(self):
        for sec in (0, 59, 61, 3599, 3600, 86399):
            self.assertEqual(parse_time(fmt_time(sec)), sec)


class SlugifyTest(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(slugify("Hello, World!"), "hello-world")
        self.assertEqual(slugify("  my video (final) v2.mp4 "), "my-video-final-v2-mp4")

    def test_unicode(self):
        self.assertEqual(slugify("Café Olé – Ñandú"), "cafe-ole-nandu")
        self.assertEqual(slugify("日本語のビデオ"), "video")  # nothing ASCII left
        self.assertEqual(slugify("Podcast 日本 #12"), "podcast-12")

    def test_empty(self):
        self.assertEqual(slugify(""), "video")
        self.assertEqual(slugify("!!!"), "video")
        self.assertEqual(slugify(None), "none")

    def test_long(self):
        s = slugify("word " * 40)
        self.assertLessEqual(len(s), 50)
        self.assertFalse(s.endswith("-"))
        self.assertEqual(slugify("abcdefghij" * 3, max_len=12), "abcdefghijab")
        self.assertEqual(slugify("abc def ghi", max_len=4), "abc")  # no trailing dash after the cut


class IsUrlTest(unittest.TestCase):
    def test_is_url(self):
        self.assertTrue(is_url("https://youtu.be/x"))
        self.assertTrue(is_url("  HTTP://example.com "))
        self.assertFalse(is_url("/Users/me/my video.mp4"))
        self.assertFalse(is_url("C:\\videos\\a.mp4"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
