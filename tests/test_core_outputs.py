#!/usr/bin/env python3
"""Unit tests for outputs.py: post tags and the posting schedule. No ffmpeg needed.

    python3 tests/test_core_outputs.py
"""
from __future__ import annotations

import datetime as dt
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import outputs  # noqa: E402

CAMP = {"campaign": {"required_mentions": ["acme", "@AcmeHQ", " "],
                     "required_hashtags": ["#ad", "Partner"],
                     "extra_hashtags": ["fun", "#Fun", "wow", "#ad", "a", "b", "c", "d", "e"]}}


class TagsForTest(unittest.TestCase):
    def test_required_tags_always_present(self):
        for seed in range(30):
            text, required = outputs.tags_for(seed, "tiktok", CAMP, random.Random(seed))
            parts = text.split()
            self.assertEqual(parts[:2], ["@acme", "@AcmeHQ"])  # mentions first, in order
            self.assertIn("#ad", parts)
            self.assertIn("#Partner", parts)
            self.assertEqual(required, ["@acme", "@AcmeHQ", "#ad", "#Partner"])

    def test_dedupe_and_limit(self):
        for seed in range(30):
            text, _ = outputs.tags_for(seed, "youtube", CAMP, random.Random(seed))
            tags = [t for t in text.split() if t.startswith("#")]
            self.assertEqual(len(tags), len({t.lower() for t in tags}), text)
            self.assertIn("#shorts", tags)
            self.assertLessEqual(len(tags), 2 + 4 + 1)  # required + up to 4 extras + platform tag

    def test_platform_tags(self):
        self.assertIn("#reels", outputs.tags_for(0, "instagram", {}, random.Random(0))[0])
        self.assertEqual(outputs.tags_for(0, "tiktok", {}, random.Random(0)), ("", []))

    def test_same_seed_same_tags(self):
        a = outputs.tags_for(1, "tiktok", CAMP, random.Random(7))
        b = outputs.tags_for(1, "tiktok", CAMP, random.Random(7))
        self.assertEqual(a, b)

    def test_norm_tag(self):
        self.assertEqual(outputs._norm_tag("#x", "@"), "@x")
        self.assertEqual(outputs._norm_tag("  @x ", "@"), "@x")
        self.assertEqual(outputs._norm_tag("", "#"), "")


class ScheduleTimesTest(unittest.TestCase):
    def test_posts_per_day(self):
        cfg = {"schedule": {"posts_per_day": 2, "first_post_hour": 10, "hours_between_posts": 4}}
        got = outputs.schedule_times(5, cfg)
        d = dt.date.today() + dt.timedelta(days=1)
        days = [(d + dt.timedelta(days=i)).isoformat() for i in range(3)]
        self.assertEqual(got, [f"{days[0]} 10:00", f"{days[0]} 14:00", f"{days[1]} 10:00",
                               f"{days[1]} 14:00", f"{days[2]} 10:00"])

    def test_defaults_and_fractional_gap(self):
        self.assertEqual(len(outputs.schedule_times(4, {})), 4)
        got = outputs.schedule_times(2, {"schedule": {"posts_per_day": 0, "first_post_hour": 9,
                                                      "hours_between_posts": 1.5}})
        self.assertTrue(got[0].endswith(" 09:00") and got[1].endswith(" 09:00"))  # posts_per_day floors at 1
        got = outputs.schedule_times(2, {"schedule": {"posts_per_day": 3, "first_post_hour": 9,
                                                      "hours_between_posts": 1.5}})
        self.assertTrue(got[1].endswith(" 10:30"))

    def test_none(self):
        self.assertEqual(outputs.schedule_times(0, {}), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
