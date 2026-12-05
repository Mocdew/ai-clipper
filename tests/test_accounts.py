#!/usr/bin/env python3
"""Unit tests for per-account versions. No ffmpeg needed.

    python3 tests/test_accounts.py          (or: python3 -m pytest tests/test_accounts.py)
"""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import accounts, outputs, render  # noqa: E402
from clipper.cli import build_parser  # noqa: E402
from clipper.util import ClipperError  # noqa: E402


def sentence_words(t0: float, n: int) -> list[dict]:
    """n words of 0.3 s with 0.05 s between them, and a 0.6 s pause after every 6th."""
    out, t = [], t0
    for k in range(n):
        out.append({"word": f"w{k}", "start": round(t, 3), "end": round(t + 0.3, 3)})
        t += 0.35 + (0.6 if k % 6 == 5 else 0.0)
    return out


def inside_a_word(t: float, words: list[dict]) -> bool:
    return any(w["start"] < t < w["end"] for w in words)


class AccountListTest(unittest.TestCase):
    def test_none(self):
        self.assertEqual(accounts.account_list({}), [])
        self.assertEqual(accounts.account_list({"accounts": []}), [])
        self.assertEqual(accounts.account_list({"accounts": None}), [])

    def test_list_string_commas_and_duplicates(self):
        self.assertEqual(accounts.account_list({"accounts": ["main", " alt ", "main", ""]}), ["main", "alt"])
        self.assertEqual(accounts.account_list({"accounts": "a, b,c"}), ["a", "b", "c"])
        self.assertEqual(accounts.account_list({"accounts": ["a,b", "c"]}), ["a", "b", "c"])

    def test_folder_names(self):
        self.assertEqual(accounts.account_dir("@Clips Daily"), "clips-daily")
        self.assertEqual(accounts.account_dir("best.moments"), "best-moments")

    def test_folder_clash_is_a_friendly_error(self):
        with self.assertRaises(ClipperError) as e:
            accounts.account_list({"accounts": ["Clips Daily", "clips_daily"]})
        self.assertIn("share the folder", str(e.exception))

    def test_cli_flag_is_repeatable(self):
        a = build_parser().parse_args(["render", "x", "--account", "main", "--account", "@alt"])
        self.assertEqual(a.account, ["main", "@alt"])
        a = build_parser().parse_args(["run", "x", "--account", "main"])
        self.assertEqual(a.account, ["main"])
        self.assertIsNone(build_parser().parse_args(["render", "x"]).account)


class TrimTest(unittest.TestCase):
    def setUp(self):
        self.words = sentence_words(10.0, 90)
        # A clip that starts 0.3 s before word 6 and ends 0.4 s after word 41 (both in pauses).
        self.a = self.words[6]["start"] - 0.3
        self.b = self.words[41]["end"] + 0.4

    def test_deterministic_and_different_per_account(self):
        one = accounts.trim_spans([[self.a, self.b]], self.words, "seed", "main", 0.2)
        again = accounts.trim_spans([[self.a, self.b]], self.words, "seed", "main", 0.2)
        other = accounts.trim_spans([[self.a, self.b]], self.words, "seed", "alt", 0.2)
        self.assertEqual(one, again)
        self.assertNotEqual(one, other)

    def test_never_into_a_word_and_within_amount(self):
        cases = [(self.a, self.b),
                 (self.words[6]["start"] - 0.06, self.words[41]["end"] + 0.03),  # tight edges
                 (self.words[6]["start"] - 0.5, self.words[41]["end"] + 0.6)]
        for a, b in cases:
            for acct in [f"acct{k}" for k in range(40)]:
                (na, nb), = accounts.trim_spans([[a, b]], self.words, "s", acct, 0.2)
                self.assertLessEqual(abs(na - a), 0.2 + 1e-6)
                self.assertLessEqual(abs(nb - b), 0.2 + 1e-6)
                self.assertFalse(inside_a_word(na, self.words), (a, na, acct))
                self.assertFalse(inside_a_word(nb, self.words), (b, nb, acct))
                # The first and last words of the clip stay whole.
                self.assertLessEqual(na, self.words[6]["start"])
                self.assertGreaterEqual(nb, self.words[41]["end"])
                # No word from before/after the clip sneaks in.
                self.assertGreaterEqual(na, self.words[5]["end"])
                self.assertLessEqual(nb, self.words[42]["start"])

    def test_edge_inside_a_word_is_left_alone(self):
        a = self.words[6]["start"] + 0.1  # mid-word (shouldn't happen after snapping)
        (na, _), = accounts.trim_spans([[a, self.b]], self.words, "s", "main", 0.2)
        self.assertEqual(na, round(a, 3))

    def test_window_and_length_limits(self):
        a, b = self.a, self.b
        length = b - a
        for acct in [f"acct{k}" for k in range(40)]:
            (na, nb), = accounts.trim_spans([[a, b]], self.words, "s", acct, 0.2, window=[a, b])
            self.assertGreaterEqual(na, a - 1e-6)
            self.assertLessEqual(nb, b + 1e-6)
            (na, nb), = accounts.trim_spans([[a, b]], self.words, "s", acct, 0.2,
                                            min_seconds=length, max_seconds=length)
            self.assertAlmostEqual(nb - na, length, delta=0.002)

    def test_multi_segment_moves_only_the_outer_ends(self):
        spans = [[self.a, self.words[17]["end"] + 0.3], [self.words[30]["start"] - 0.3, self.b]]
        out = accounts.trim_spans(spans, self.words, "s", "main", 0.2)
        self.assertEqual(out[0][1], spans[0][1])
        self.assertEqual(out[1][0], spans[1][0])

    def test_zero_amount_and_variation_off(self):
        self.assertEqual(accounts.trim_spans([[self.a, self.b]], self.words, "s", "main", 0),
                         [[self.a, self.b]])
        m = {"start": self.a, "end": self.b, "title": "t"}
        same, look = accounts.account_moment(m, self.words, {"variation": {"enabled": False}}, "s", "main")
        self.assertIs(same, m)
        self.assertIsNone(look)

    def test_account_moment_updates_segments(self):
        m = {"start": self.a, "end": self.b, "segments": [[self.a, 25.0], [30.0, self.b]], "title": "t"}
        new, look = accounts.account_moment(m, self.words, {}, "seed", "main")
        self.assertEqual(new["start"], new["segments"][0][0])
        self.assertEqual(new["end"], new["segments"][-1][1])
        self.assertTrue(look.startswith("hue="))
        self.assertEqual(m["segments"][0][0], self.a, "the original moment is not changed")


class LookTest(unittest.TestCase):
    def test_small_and_different(self):
        looks = {accounts.look_filter("seed", f"a{k}", 0.02) for k in range(20)}
        self.assertEqual(len(looks), 20)
        for f in looks:
            parts = dict(p.split("=") for p in f[len("hue="):].split(":"))
            self.assertLessEqual(abs(float(parts["b"])), 0.2 + 1e-9)       # 2% brightness
            self.assertLessEqual(abs(float(parts["s"]) - 1), 0.02 + 1e-9)  # 2% saturation
            self.assertLessEqual(abs(float(parts["h"])), 2.0 + 1e-9)       # 2 degrees
        self.assertIsNone(accounts.look_filter("seed", "a", 0))

    def test_goes_before_captions_in_the_filter(self):
        fg = render.build_filter("blur", 1920, 1080, {}, 1.0, None, "x.ass", 30, look="hue=h=1:s=1:b=0")
        self.assertIn("fps=30,hue=h=1:s=1:b=0,format=yuv420p,subtitles=x.ass[v]", fg)
        self.assertNotIn("hue", render.build_filter("blur", 1920, 1080, {}, 1.0, None, None, 30))


class FingerprintTest(unittest.TestCase):
    META = {"video": "/v.mp4", "width": 1920, "height": 1080}

    def test_account_changes_fingerprint_and_none_keeps_old(self):
        keeps = [(1.0, 20.0)]
        base = render.render_fingerprint(self.META, keeps, {}, 1.0, "ass")
        self.assertEqual(base, render.render_fingerprint(self.META, keeps, {}, 1.0, "ass", extra=None))
        a = render.render_fingerprint(self.META, keeps, {}, 1.0, "ass", extra={"account": "a", "look": "hue=1"})
        b = render.render_fingerprint(self.META, keeps, {}, 1.0, "ass", extra={"account": "b", "look": "hue=1"})
        c = render.render_fingerprint(self.META, keeps, {}, 1.0, "ass", extra={"account": "a", "look": "hue=2"})
        self.assertEqual(len({base, a, b, c}), 4)


def clip(n: int, account: str | None) -> dict:
    sub = f"{accounts.account_dir(account)}/" if account else ""
    c = {"file": f"clips/{sub}{n:02d}_x.mp4", "title": f"Clip {n}", "score": 8, "reason": "r",
         "start": 10.0 * n, "end": 10.0 * n + 25, "duration": 25.0,
         "captions": [f"cap A{n}", f"cap B{n}", f"cap C{n}"]}
    if account:
        c["account"] = account
    return c


class OutputsTest(unittest.TestCase):
    CFG = {"campaign": {"required_hashtags": ["#brand"], "extra_hashtags": ["#a", "#b", "#c", "#d", "#e"]},
           "schedule": {"platforms": ["tiktok", "instagram", "youtube"]}}

    def write(self, clips):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        folder = Path(d.name)
        data = outputs.write_outputs(folder, {"title": "T"}, clips, self.CFG, [])
        with open(folder / "post_queue.csv", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        for r in rows:  # cells starting with @ are written as '@ (spreadsheet formula guard)
            self.assertFalse(r["account"].startswith("@"))
            r["account"] = r["account"][1:] if r["account"].startswith("'") else r["account"]
        return folder, data, rows

    def test_rows_per_account_with_account_column(self):
        clips = [clip(1, "main"), clip(2, "main"), clip(1, "@Alt Page"), clip(2, "@Alt Page")]
        folder, data, rows = self.write(clips)
        self.assertEqual(len(rows), 12)
        self.assertEqual({r["account"] for r in rows}, {"main", "@Alt Page"})
        self.assertEqual(data["accounts"], ["main", "@Alt Page"])
        # Each account has its own schedule (same slots), and every row points at its own file.
        for acct in ("main", "@Alt Page"):
            mine = [r for r in rows if r["account"] == acct]
            self.assertEqual(len(mine), 6)
            self.assertTrue(all(("alt-page" in r["file"]) == (acct == "@Alt Page") for r in mine))
        times = lambda acct: [r["suggested_post_time"] for r in rows if r["account"] == acct]  # noqa: E731
        self.assertEqual(times("main"), times("@Alt Page"))
        # The same clip on the same platform reads differently on the two accounts.
        for n in (1, 2):
            for p in ("tiktok", "instagram", "youtube"):
                a, b = [r["caption"] for r in rows if r["title"] == f"Clip {n}" and r["platform"] == p]
                self.assertNotEqual(a, b)
        posts = [r["caption"] + r["mentions_hashtags"] for r in rows]
        self.assertEqual(len(set(posts)), len(posts))
        self.assertTrue(all("#brand" in r["mentions_hashtags"] for r in rows))
        text = (folder / "captions.txt").read_text(encoding="utf-8")
        self.assertIn("[@Alt Page]  clips/alt-page/01_x.mp4", text)

    def test_no_accounts_keeps_the_old_rows(self):
        _, data, rows = self.write([clip(1, None), clip(2, None)])
        self.assertEqual(len(rows), 6)
        self.assertTrue(all(r["account"] == "" for r in rows))
        self.assertEqual(data["accounts"], [])
        # Same caption rotation as before accounts existed.
        self.assertEqual([r["caption"] for r in rows if r["title"] == "Clip 1"], ["cap A1", "cap B1", "cap C1"])
        self.assertEqual([r["caption"] for r in rows if r["title"] == "Clip 2"], ["cap B2", "cap C2", "cap A2"])

    def test_review_page_groups_by_account(self):
        folder, _, _ = self.write([clip(1, "main"), clip(1, "alt")])
        page = (folder / "review.html").read_text(encoding="utf-8")
        payload = page.split('<script id="data" type="application/json">')[1].split("</script>")[0]
        d = json.loads(payload)
        self.assertEqual(d["accounts"], ["main", "alt"])
        self.assertEqual([c["account"] for c in d["clips"]], ["main", "alt"])
        self.assertIn("Account: ${c.account}", page)


if __name__ == "__main__":
    unittest.main(verbosity=1)
