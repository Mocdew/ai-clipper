#!/usr/bin/env python3
"""Unit tests for analytics import (parse, match, store, report). No ffmpeg needed.

    python3 tests/test_analytics.py          (or: python3 -m pytest tests/test_analytics.py)

The fixture exports in tests/fixtures/analytics are synthetic, shaped like each platform's
export as documented (see docs/GUIDE.md "Analytics import"); they are not real user files.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import random
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import analytics as an  # noqa: E402
from clipper.util import ClipperError  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "analytics"
CFG = {"analytics": {}}

CLIPS = {
    "podcast-ep-12": [
        {"title": "We made a million", "start": 62.4, "end": 95.0, "duration": 31.2, "source_seconds": 32.6,
         "tightened_seconds": 1.4, "reframe": "face", "score": 9,
         "captions": ["They made a MILLION in a week", "Then we lost it all", "Would you risk it all?"]},
        {"title": "Fired on day one", "start": 10.0, "end": 76.0, "segments": [[10.0, 22.0], [62.4, 76.0]],
         "duration": 25.6, "source_seconds": 25.6, "tightened_seconds": 0.0, "reframe": "blur", "score": 8,
         "captions": ["Fired on day one??", "The worst first day ever", "Has this happened to you?"]},
    ],
    "stream-vod": [
        {"title": "Insane clutch", "start": 300.0, "end": 330.0, "duration": 30.0, "source_seconds": 30.0,
         "tightened_seconds": 0.0, "reframe": "split", "score": 7,
         "captions": ["Insane clutch at the end", "1 HP and still won", "Could you pull this off?"]},
        {"title": "Chat goes wild", "start": 400.0, "end": 441.0, "duration": 41.0, "source_seconds": 41.0,
         "tightened_seconds": 0.0, "reframe": "split", "score": 6,
         "captions": ["Chat goes wild when the boss drops", "Nobody expected that", "Best drop ever?"]},
    ],
}
PLATFORMS = ["tiktok", "instagram", "youtube"]
MADE = dt.datetime(2026, 11, 1, 9, 0)


def make_clips(root: Path, made: dt.datetime = MADE) -> None:
    """Clip folders like render writes them: clips.json, post_queue.csv, meta.json, signals.json."""
    from clipper.util import slugify
    for name, clips in CLIPS.items():
        folder = root / name
        (folder / "clips").mkdir(parents=True)
        rows, out = [], []
        for i, c in enumerate(clips, 1):
            c = dict(c)
            c["file"] = f"clips/{i:02d}_{slugify(c['title'], 40)}.mp4"
            (folder / c["file"]).write_bytes(b"fake")
            c["posts"] = [{"platform": p, "caption": c["captions"][(i + k) % 3], "tags": "#x"}
                          for k, p in enumerate(PLATFORMS)]
            for k, p in enumerate(PLATFORMS):
                rows.append({"file": c["file"], "title": c["title"], "caption": c["captions"][(i + k) % 3],
                             "mentions_hashtags": "#x", "platform": p,
                             "suggested_post_time": f"2026-11-0{2 + i} 10:00"})
            out.append(c)
        (folder / "clips.json").write_text(json.dumps({"title": name, "campaign": None, "clips": out}),
                                           encoding="utf-8")
        (folder / "meta.json").write_text(json.dumps({"title": name.replace("-", " "), "window": [0, 600]}),
                                          encoding="utf-8")
        with open(folder / "post_queue.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        series = {"speech_rate_z": [0.0] * 600, "pitch_z": [0.0] * 600, "energy_z": [0.0] * 600,
                  "pitch_range": [1.0] * 600}
        for t in range(62, 70):
            series["pitch_z"][t] = 2.0
        events = [{"t": 15.0, "type": "applause", "conf": 0.9}, {"t": 65.0, "type": "cheer", "conf": 0.8}]
        (folder / "signals.json").write_text(json.dumps({"version": 1, "hop": 1.0, "start": 0.0, "seconds": 600,
                                                         "series": series, "events": events, "skipped": {}}),
                                             encoding="utf-8")
        ts = made.timestamp()
        for p in folder.rglob("*"):
            os.utime(p, (ts, ts))


class Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()) / "analytics test (spaces)"
        self.tmp.mkdir(parents=True)
        self.root = self.tmp / "clips-output"
        self._env = os.environ.get("AI_CLIPPER_HOME")
        os.environ["AI_CLIPPER_HOME"] = str(self.tmp / "data")

    def tearDown(self):
        if self._env is None:
            os.environ.pop("AI_CLIPPER_HOME", None)
        else:
            os.environ["AI_CLIPPER_HOME"] = self._env
        shutil.rmtree(self.tmp.parent, ignore_errors=True)


class ValuesTest(unittest.TestCase):
    def test_numbers(self):
        cases = {"1,234": 1234, "1.2K": 1200, "3M": 3e6, "12%": 12, "12,5": 12.5, "1.234,5": 1234.5,
                 "3 400": 3400, " 7": 7, "": None, "-": None, "n/a": None, "abc": None}
        for s, want in cases.items():
            self.assertEqual(an.parse_number(s), want, s)

    def test_seconds(self):
        for s, want in {"0:00:23": 23, "1:05": 65, "23s": 23, "8.4s": 8.4, "1m 5s": 65, "23.4": 23.4,
                        "": None}.items():
            self.assertAlmostEqual(an.parse_seconds(s) or 0, want or 0, places=3, msg=s)
        self.assertIsNone(an.parse_seconds(""))

    def test_dates(self):
        d = dt.datetime
        self.assertEqual(an.parse_date("Nov 3, 2026"), d(2026, 11, 3))
        self.assertEqual(an.parse_date("2026-11-03 18:02:11"), d(2026, 11, 3, 18, 2, 11))
        self.assertEqual(an.parse_date("2026-11-03T18:02:11Z"), d(2026, 11, 3, 18, 2, 11))
        self.assertEqual(an.parse_date("11/03/2026 19:15"), d(2026, 11, 3, 19, 15))
        self.assertEqual(an.parse_date("03/11/2026 19:15", dayfirst=True), d(2026, 11, 3, 19, 15))
        self.assertTrue(an._dayfirst(["01/02/2026", "25/02/2026"]))
        self.assertFalse(an._dayfirst(["01/02/2026", "02/25/2026"]))
        self.assertEqual(an.parse_date("1793728800").year, 2026)          # unix seconds
        self.assertEqual(an.parse_date("46329").date(), dt.date(2026, 11, 3))  # spreadsheet serial
        self.assertIsNone(an.parse_date("Lifetime"))


class ParseTest(unittest.TestCase):
    def test_youtube(self):
        p, rows = an.parse_export(FIX / "youtube_table_data.csv", None, CFG)
        self.assertEqual(p, "youtube")
        self.assertEqual(len(rows), 3, "the Total row is skipped")
        r = rows[0]
        self.assertEqual(r["post_id"], "dQw4w9WgXcQ")
        self.assertEqual(r["published"], "2026-11-03T00:00")
        m = r["metrics"]
        self.assertEqual(m["views"], 9812)
        self.assertEqual(m["avg_watch_seconds"], 22)
        self.assertAlmostEqual(m["avg_pct_viewed"], 0.6471)
        self.assertEqual((m["likes"], m["shares"], m["comments"]), (603, 71, 28))
        self.assertAlmostEqual(rows[1]["metrics"]["avg_pct_viewed"], 1.124, msg="Shorts loop past 100%")
        self.assertEqual(r["post_duration"], 34)

    def test_youtube_zip(self):
        with tempfile.TemporaryDirectory() as d:
            z = Path(d) / "Content 2026-11-01_2026-12-01 Some Channel.zip"
            with zipfile.ZipFile(z, "w") as zf:
                zf.writestr("Chart data.csv", "Date,Views\n2026-11-03,5\n")
                zf.writestr("Table data.csv", (FIX / "youtube_table_data.csv").read_text(encoding="utf-8"))
                zf.writestr("Totals.csv", "Date,Views\n")
            p, rows = an.parse_export(z, None, CFG)
        self.assertEqual((p, len(rows)), ("youtube", 3))

    def test_tiktok_csv(self):
        p, rows = an.parse_export(FIX / "tiktok_content.csv", None, CFG)
        self.assertEqual(p, "tiktok")
        self.assertEqual(len(rows), 3)
        m = rows[0]["metrics"]
        self.assertEqual(m["views"], 1200)
        self.assertAlmostEqual(m["avg_watch_seconds"], 8.4)
        self.assertAlmostEqual(m["completion_rate"], 0.125)
        self.assertEqual(m["follows"], 3)
        self.assertEqual(rows[1]["metrics"]["views"], 25600)
        self.assertTrue(rows[0]["url"].endswith("0001"))

    def test_tiktok_xlsx_utf16_and_semicolons(self):
        rows = list(csv.reader(io.StringIO((FIX / "tiktok_content.csv").read_text(encoding="utf-8"))))
        with tempfile.TemporaryDirectory() as d:
            x = Path(d) / "Content.xlsx"
            write_xlsx(x, [["TikTok analytics export"], []] + rows)   # a title row above the header
            p, got = an.parse_export(x, None, CFG)
            self.assertEqual((p, len(got)), ("tiktok", 3))
            self.assertEqual(got[1]["metrics"]["shares"], 388)
            u = Path(d) / "content utf16.csv"
            u.write_bytes("\n".join("\t".join(r) for r in rows).encode("utf-16"))
            self.assertEqual(len(an.parse_export(u, None, CFG)[1]), 3)
            s = Path(d) / "content-semicolon.csv"
            s.write_text("\n".join(";".join(c.replace(",", "") for c in r) for r in rows), encoding="utf-8")
            self.assertEqual(an.parse_export(s, None, CFG)[1][1]["metrics"]["views"], 25600)

    def test_tiktok_json(self):
        p, rows = an.parse_export(FIX / "tiktok_user_data.json", None, CFG)
        self.assertEqual(p, "tiktok")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["metrics"], {"likes": 2310})
        self.assertEqual(rows[0]["published"], "2026-11-03T18:02")

    def test_instagram(self):
        p, rows = an.parse_export(FIX / "instagram_content.csv", None, CFG)
        self.assertEqual(p, "instagram")
        self.assertEqual(len(rows), 2)
        r = rows[0]
        self.assertEqual(r["published"], "2026-11-03T19:15")
        self.assertEqual(r["url"], "https://www.instagram.com/reel/AbC123/")
        self.assertEqual(r["metrics"], {"views": 7421, "reach": 5910, "likes": 402, "shares": 61, "follows": 12,
                                        "comments": 19, "saves": 88})
        self.assertEqual(r["post_duration"], 33)

    def test_platform_flag_and_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "x.csv"
            f.write_text("Title,Views,Likes\nhello there,5,1\n", encoding="utf-8")
            with self.assertRaises(ClipperError) as e:
                an.parse_export(f, None, CFG)
            self.assertIn("--platform", str(e.exception))
            p, rows = an.parse_export(f, "youtube", CFG)
            self.assertEqual((p, rows[0]["metrics"]), ("youtube", {"views": 5, "likes": 1}))

    def test_column_override(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "renamed.csv"
            f.write_text("Clip caption,Video link,Plays (total),Full watch rate\nhello there,https://t/1,5,40%\n",
                         encoding="utf-8")
            with self.assertRaises(ClipperError):
                an.parse_export(f, "tiktok", CFG)
            cfg = {"analytics": {"columns": {"tiktok": {"title": "Clip caption", "views": ["Plays (total)"],
                                                        "completion_rate": "Full watch rate"}}}}
            p, rows = an.parse_export(f, "tiktok", cfg)
            self.assertEqual(rows[0]["metrics"], {"views": 5, "completion_rate": 0.4})
            self.assertEqual(rows[0]["title"], "hello there")
            with self.assertRaises(ClipperError):
                an.parse_export(f, "tiktok", {"analytics": {"columns": {"tiktok": {"vews": "x"}}}})

    def test_row_ids_stable(self):
        _, a = an.parse_export(FIX / "tiktok_content.csv", None, CFG)
        _, b = an.parse_export(FIX / "tiktok_content.csv", None, CFG)
        self.assertEqual([an.row_id("tiktok", r) for r in a], [an.row_id("tiktok", r) for r in b])
        self.assertEqual(len({an.row_id("tiktok", r) for r in a}), 3)
        self.assertTrue(an.row_id("tiktok", a[0]).startswith("tt-"))


def write_xlsx(path: Path, rows: list[list[str]]) -> None:
    """A minimal .xlsx (shared strings for text, numbers as values)."""
    strings: list[str] = []
    xml_rows = []
    for i, row in enumerate(rows, 1):
        cells = []
        for j, v in enumerate(row):
            ref = chr(65 + j) + str(i)
            try:
                float(v)
                cells.append(f'<c r="{ref}"><v>{v}</v></c>')
            except ValueError:
                strings.append(v)
                cells.append(f'<c r="{ref}" t="s"><v>{len(strings) - 1}</v></c>')
        xml_rows.append(f'<row r="{i}">{"".join(cells)}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    from xml.sax.saxutils import escape
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", f'<worksheet {ns}><sheetData>{"".join(xml_rows)}</sheetData></worksheet>')
        z.writestr("xl/sharedStrings.xml",
                   f'<sst {ns}>' + "".join(f"<si><t>{escape(s)}</t></si>" for s in strings) + "</sst>")


class MatchTest(Temp):
    def test_matches_each_platform(self):
        make_clips(self.root)
        clips = an.find_clips(self.root)
        self.assertEqual(len(clips), 4)
        want = {"youtube_table_data.csv": ["We made a million", "We made a million", None],
                "tiktok_content.csv": ["Fired on day one", "Insane clutch", None],
                "instagram_content.csv": ["We made a million", "Chat goes wild"],
                "tiktok_user_data.json": ["Fired on day one", "Insane clutch"]}
        for name, titles in want.items():
            p, rows = an.parse_export(FIX / name, None, CFG)
            got = [m["clip"]["title"] if m["clip"] else None for m in an.match_rows(rows, p, clips, CFG)]
            self.assertEqual(got, titles, name)

    def test_posted_before_clip_existed_is_penalised(self):
        make_clips(self.root, made=dt.datetime(2026, 11, 20))
        clips = an.find_clips(self.root)
        row = {"title": "Insane clutch at the end", "published": "2026-11-04T12:30"}
        late = {"title": "Insane clutch at the end", "published": "2026-11-21T12:30"}
        c = next(x for x in clips if x["title"] == "Insane clutch")
        self.assertLess(an.score_clip(row, "tiktok", c), an.score_clip(late, "tiktok", c))

    def test_ambiguous_row_left_unmatched(self):
        make_clips(self.root)
        clips = an.find_clips(self.root)
        # Same caption on two clips -> no clear winner.
        clips[1]["texts"]["any"].append(an._norm("They made a MILLION in a week"))
        m = an.match_rows([{"title": "They made a MILLION in a week", "published": None}], "youtube", clips, CFG)
        self.assertIsNone(m[0]["clip"])
        self.assertGreaterEqual(len(m[0]["candidates"]), 2)

    def test_similarity(self):
        n = an._norm
        self.assertEqual(n("Fired on day one?? 😳 #storytime @me https://x.y/z"), "fired on day one")
        self.assertGreater(an.text_similarity(n("Would you risk it all? #shorts"), n("Would you risk it all?")), 0.95)
        self.assertGreater(an.text_similarity(n("Insane clutch at the end, 1 HP left and the whole chat lost it"),
                                              n("Insane clutch at the end")), 0.9)
        self.assertLess(an.text_similarity(n("My cat reviews sushi"), n("We made a million")), 0.5)


class ImportTest(Temp):
    def test_import_link_reimport_report(self):
        make_clips(self.root)
        s = an.import_export(FIX / "tiktok_content.csv", None, self.root, CFG)
        self.assertEqual((s["platform"], s["rows"], s["new"], s["matched"]), ("tiktok", 3, 3, 2))
        self.assertEqual(len(s["unmatched"]), 1)
        store = an.load_store()
        self.assertTrue(Path(s["store"]).is_file())
        self.assertEqual(Path(s["store"]), Path(os.environ["AI_CLIPPER_HOME"]) / "profile" / "analytics.json")
        recs = store["records"]
        fired = next(r for r in recs.values() if r["clip"] and r["clip"]["title"] == "Fired on day one")
        f = fired["features"]
        self.assertEqual((f["joined"], f["segments"], f["reframe"], f["duration"]), (True, 2, "blur", 25.6))
        self.assertEqual(f["campaign"], None)
        self.assertEqual(f["source_title"], "podcast ep 12")
        sig = f["signals"]
        self.assertEqual(sig["applause"], 2, "applause counts add up across the joined parts")
        self.assertAlmostEqual(sig["pitch_jump"], 8 / (12 + 14), places=2, msg="length-weighted over both parts")
        self.assertEqual(fired["clip"]["how"], "text")

        # Link the unmatched row by hand, then re-import: the manual link stays, nothing is duplicated.
        lost = s["unmatched"][0]["row_id"]
        clip_file = self.root / "stream-vod" / "clips" / "02_chat-goes-wild.mp4"
        rec = an.link(lost, str(clip_file))
        self.assertEqual((rec["clip"]["how"], rec["clip"]["title"]), ("manual", "Chat goes wild"))
        self.assertEqual(rec["features"]["reframe"], "split")
        s2 = an.import_export(FIX / "tiktok_content.csv", None, self.root, CFG)
        self.assertEqual((s2["new"], s2["updated"], s2["matched"]), (0, 3, 3))
        recs = an.load_store()["records"]
        self.assertEqual(len(recs), 3)
        self.assertEqual(recs[lost]["clip"]["how"], "manual")

        with self.assertRaises(ClipperError):
            an.link("tt-nothere", str(clip_file))
        with self.assertRaises(ClipperError):
            an.link(lost, str(self.tmp / "nowhere" / "clip.mp4"))

        # More platforms, then the report: too few posts for correlations.
        an.import_export(FIX / "youtube_table_data.csv", None, self.root, CFG)
        an.import_export(FIX / "instagram_content.csv", None, self.root, CFG)
        rep = an.build_report(an.load_store(), CFG)
        self.assertIn("8 imported posts", rep)
        self.assertIn("Not enough data yet", rep)
        self.assertIn("UNMATCHED", rep)
        self.assertIn("My cat reviews sushi", rep)
        tt = rep.split("TIKTOK TOP 1 of 3")[1].splitlines()
        self.assertIn("Insane clutch", tt[1], "31% completion is the best TikTok post")
        self.assertIn("31% completion", tt[1])
        self.assertIn("TIKTOK BOTTOM 1", tt[2])
        self.assertIn("Chat goes wild", tt[3], "the hand-linked 4% post is last")
        self.assertIn("YOUTUBE TOP 1 of 2", rep)
        self.assertIn("112% avg % viewed", rep)
        self.assertNotIn("INSTAGRAM TOP", rep, "Instagram exports have no retention column")

    def test_moved_folder_keeps_old_match(self):
        make_clips(self.root)
        an.import_export(FIX / "instagram_content.csv", None, self.root, CFG)
        other = self.tmp / "elsewhere"
        other.mkdir()
        s = an.import_export(FIX / "instagram_content.csv", None, other, CFG)
        self.assertEqual(s["matched"], 2)

    def test_no_clips_stores_unmatched(self):
        s = an.import_export(FIX / "youtube_table_data.csv", None, self.tmp / "missing", CFG)
        self.assertEqual((s["matched"], len(s["unmatched"])), (0, 3))


class ReportTest(unittest.TestCase):
    def test_spearman(self):
        self.assertAlmostEqual(an.spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0)
        self.assertAlmostEqual(an.spearman([1, 2, 3, 4], [4, 3, 2, 1]), -1.0)
        self.assertIsNone(an.spearman([1, 1, 1, 1], [1, 2, 3, 4]))
        self.assertEqual(list(an._rankdata([10, 20, 20, 30])), [1.0, 2.5, 2.5, 4.0])

    def synthetic(self, n: int, seed: int = 1) -> dict:
        rng = random.Random(seed)
        recs = {}
        for i in range(n):
            dur = rng.uniform(15, 60)
            platform = PLATFORMS[i % 3]
            base = {"tiktok": 0.3, "instagram": 0.5, "youtube": 0.8}[platform]  # platforms differ a lot
            ret = base - 0.006 * dur + rng.gauss(0, 0.03)
            views = rng.randint(500, 50000)
            recs[f"r{i}"] = {"row_id": f"r{i}", "platform": platform, "title": f"clip {i}", "published": None,
                             "metrics": {"views": views, "completion_rate": ret,
                                         "shares": int(views * rng.uniform(0.001, 0.02))},
                             "clip": {"id": f"c{i}", "title": f"clip {i}", "file": f"clips/{i:02d}.mp4"},
                             "features": {"duration": dur, "tightened_seconds": rng.uniform(0, 3),
                                          "joined": rng.random() < 0.3, "segments": 1, "reframe": "face",
                                          "score": rng.randint(5, 10),
                                          "signals": {"pitch_jump": rng.random(), "applause": rng.randint(0, 3)}}}
        return {"records": recs}

    def test_known_feature_recovered(self):
        rep = an.build_report(self.synthetic(60), CFG)
        block = rep.split("WHAT GOES WITH COMPLETION")[1].split("WHAT GOES WITH SHARES")[0]
        first = block.splitlines()[1]
        self.assertTrue(first.strip().startswith("duration"), block)
        self.assertIn("clear", first)
        self.assertIn("rho -", first)
        self.assertIn("n=60", block)
        self.assertNotIn("reframe=face", block, "a feature that never varies is left out")

    def test_not_enough_data(self):
        rep = an.build_report(self.synthetic(20), CFG)
        self.assertEqual(rep.count("Not enough data yet: 20 posts"), 2)
        self.assertNotIn("rho", rep)
        rep = an.build_report(self.synthetic(20), {"analytics": {"min_samples": 10}})
        self.assertIn("rho", rep)

    def test_retention_fallbacks(self):
        r = {"metrics": {"avg_pct_viewed": 0.5}, "features": {"duration": 30}}
        self.assertEqual(an.retention(r), (0.5, "avg % viewed"))
        r = {"metrics": {"avg_watch_seconds": 15}, "features": {"duration": 30}}
        self.assertEqual(an.retention(r), (0.5, "watch time / length"))
        r = {"metrics": {"completion_rate": 0.2, "avg_pct_viewed": 0.5}}
        self.assertEqual(an.retention(r)[1], "completion")
        self.assertEqual(an.retention({"metrics": {"views": 3}}), (None, ""))
        self.assertIsNone(an.shares_per_view({"metrics": {"shares": 3, "views": 0}}))


if __name__ == "__main__":
    unittest.main(verbosity=1)
