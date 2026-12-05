#!/usr/bin/env python3
"""Unit tests for the review editor (`review` command). No ffmpeg or browser needed: the API
handlers are called directly, and one test talks to the real HTTP server on 127.0.0.1.

    python3 tests/test_review.py          (or: python3 -m pytest tests/test_review.py)
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import review, select  # noqa: E402
from clipper.bench import synthetic_transcript  # noqa: E402
from clipper.outputs import write_outputs  # noqa: E402
from clipper.transcribe import all_words  # noqa: E402

CFG = {"min_seconds": 20, "max_seconds": 60, "tighten": {}, "niche": "podcast"}
MOMENTS = [
    {"start": 62.4, "end": 95.0, "title": "We made a million", "score": 9, "reason": "loud",
     "captions": ["a", "b", "c"]},
    {"start": 10.0, "end": 76.0, "segments": [[10.0, 22.0], [130.0, 146.0]], "title": "Joined parts",
     "score": 8, "captions": ["d", "e", "f"]},
]


def fake_render(folder: Path, words: list[dict]):
    """Stands in for the real render: snaps the moments and writes the outputs."""
    calls = []

    def render(moments):
        calls.append(moments)
        clean, warns = select.snap_moments(moments, words, CFG, [0.0, 180.0])
        clips = [{**m, "file": f"clips/{i:02d}_clip.mp4", "duration": m["duration"], "reframe": "blur"}
                 for i, m in enumerate(clean, 1)]
        return write_outputs(folder, {"title": "Test video"}, clips, CFG, warns)
    render.calls = calls
    return render


class ReviewTestBase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp()) / "clip folder (spaces)"
        (self.dir / "clips").mkdir(parents=True)
        trans = synthetic_transcript()
        self.words = all_words(trans)
        (self.dir / "transcript.json").write_text(json.dumps(trans), encoding="utf-8")
        (self.dir / "meta.json").write_text(json.dumps(
            {"title": "Test video", "source": "test.mp4", "video": str(self.dir / "missing.mkv"),
             "window": [0.0, 180.0]}), encoding="utf-8")
        (self.dir / "moments.json").write_text(json.dumps(MOMENTS), encoding="utf-8")
        self.render = fake_render(self.dir, self.words)
        data = self.render(MOMENTS)
        for c in data["clips"]:
            (self.dir / c["file"]).write_bytes(b"\0" * 5000)
        self.render.calls.clear()
        os.environ["AI_CLIPPER_PROFILE_DIR"] = str(self.dir.parent / "profile")   # never the real profile
        self.cwd = os.getcwd()
        os.chdir(self.dir)   # no clipper.yaml here: plain defaults
        self.app = review.ReviewApp(self.dir, render_fn=self.render)
        self.app.cfg.update(CFG)

    def tearDown(self):
        os.environ.pop("AI_CLIPPER_PROFILE_DIR", None)
        os.chdir(self.cwd)
        shutil.rmtree(self.dir.parent, ignore_errors=True)

    def edits(self) -> list[dict]:
        p = self.dir / "edits.jsonl"
        return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []

    def wait_job(self):
        for _ in range(200):
            if not self.app.job["running"]:
                return
            time.sleep(0.02)
        self.fail("render job didn't finish")


class ApiTest(ReviewTestBase):
    def test_clips_lists_editable_state(self):
        d = self.app.api_clips()
        self.assertEqual(len(d["clips"]), 2)
        self.assertEqual(d["window"], [0.0, 180.0])
        self.assertFalse(d["source_preview"])          # .mkv that doesn't exist
        self.assertIn("weak_hook", d["reasons"])
        c0, c1 = d["clips"]
        self.assertFalse(c0["snap"])                    # rendered times are kept as they are
        self.assertEqual(c0["changed"], [])
        self.assertEqual(len(c1["segments"]), 2)
        self.assertTrue(c0["keeps"] and c0["will_render"]["seconds"] > 0)

    def test_transcript_range(self):
        d = self.app.api_transcript({"start": ["20"], "end": ["30"]})
        self.assertTrue(d["words"])
        self.assertTrue(all(w["end"] >= 20 and w["start"] <= 30 for w in d["words"]))
        self.assertEqual(set(d["words"][0]), {"word", "start", "end"})
        with self.assertRaises(review.ApiError):
            self.app.api_transcript({"start": ["30"], "end": ["20"]})
        with self.assertRaises(review.ApiError):
            self.app.api_transcript({})
        big = self.app.api_transcript({"start": ["0"], "end": ["99999"]})
        self.assertLessEqual(big["end"], review.MAX_TRANSCRIPT_SPAN)

    def test_nudge_end_writes_moments_prev_and_log(self):
        before = json.loads((self.dir / "moments.json").read_text(encoding="utf-8"))
        c0 = self.app.api_clips()["clips"][0]
        r = self.app.api_moment(0, {"end": c0["end"] - 5})
        self.assertEqual(r["changed"], ["times"])
        self.assertAlmostEqual(r["clip"]["end"], round(c0["end"] - 5, 2))
        self.assertIn("times", r["clip"]["changed"])
        saved = json.loads((self.dir / "moments.json").read_text(encoding="utf-8"))
        self.assertTrue(saved[0]["keep_times"])
        self.assertAlmostEqual(saved[0]["end"], round(c0["end"] - 5, 2))
        self.assertEqual(saved[0]["original"]["end"], c0["end"])
        self.assertEqual(json.loads((self.dir / "moments.prev.json").read_text(encoding="utf-8")), before)
        ev = self.edits()
        self.assertEqual(len(ev), 1)
        e = ev[0]
        self.assertEqual((e["v"], e["event"], e["clip"], e["changed"]), (2, "edit", 1, ["times"]))
        f = e["features"]
        self.assertAlmostEqual(f["duration"], round(c0["end"] - 5 - c0["start"], 2), places=1)
        self.assertTrue(f["first_line"] and f["parts"] == 1 and f["words_per_second"] > 0)
        # ...and the same event went to the (isolated) taste profile, which was rebuilt.
        prof_dir = Path(os.environ["AI_CLIPPER_PROFILE_DIR"])
        self.assertEqual(len((prof_dir / "edits.jsonl").read_text(encoding="utf-8").splitlines()), 1)
        self.assertEqual(json.loads((prof_dir / "preferences.json").read_text(encoding="utf-8"))["clips_reviewed"], 1)
        self.assertEqual(e["before"]["end"], c0["end"])
        self.assertEqual(e["after"]["end"], round(c0["end"] - 5, 2))
        self.assertEqual(e["video"]["title"], "Test video")
        self.assertEqual(e["niche"], "podcast")
        # A second edit keeps moments.prev.json as the pre-session version and the first original.
        self.app.api_moment(0, {"start": c0["start"] + 0.5})
        self.assertEqual(json.loads((self.dir / "moments.prev.json").read_text(encoding="utf-8")), before)
        self.assertEqual(self.edits()[1]["original"]["end"], c0["end"])

    def test_unchanged_save_logs_nothing(self):
        c0 = self.app.api_clips()["clips"][0]
        r = self.app.api_moment(0, {"start": c0["start"], "end": c0["end"], "captions": c0["captions"]})
        self.assertEqual(r["changed"], [])
        self.assertEqual(self.edits(), [])
        self.assertFalse((self.dir / "moments.prev.json").exists())

    def test_reject_with_reason_and_approve_clears_it(self):
        r = self.app.api_moment(1, {"approved": False, "reject_reason": "needs_context", "note": "too abrupt"})
        self.assertEqual(r["clip"]["approved"], False)
        self.assertEqual(r["clip"]["reject_reason"], "needs_context")
        self.assertIn("approved", r["clip"]["changed"])
        e = self.edits()[-1]
        self.assertEqual((e["approved"], e["reject_reason"], e["note"]), (False, "needs_context", "too abrupt"))
        r = self.app.api_moment(1, {"approved": True})
        self.assertIsNone(r["clip"]["reject_reason"])
        with self.assertRaises(review.ApiError):
            self.app.api_moment(1, {"approved": False, "reject_reason": "../../etc/passwd"})
        with self.assertRaises(review.ApiError):
            self.app.api_moment(1, {"approved": "yes"})

    def test_segments_adjust_and_remove_part(self):
        c1 = self.app.api_clips()["clips"][1]
        segs = c1["segments"]
        r = self.app.api_moment(1, {"segments": [[segs[0][0], segs[0][1] - 1], segs[1]]})
        self.assertEqual(r["clip"]["segments"][0][1], round(segs[0][1] - 1, 2))
        # start/end on a joined clip move the first part's start and the last part's end
        r = self.app.api_moment(1, {"end": segs[1][1] - 2})
        self.assertEqual(r["clip"]["segments"][1][1], round(segs[1][1] - 2, 2))
        self.assertEqual(r["clip"]["end"], round(segs[1][1] - 2, 2))
        # removing a part leaves a plain clip
        r = self.app.api_moment(1, {"segments": None, "start": segs[1][0], "end": segs[1][1]})
        self.assertIsNone(r["clip"]["segments"])
        self.assertEqual((r["clip"]["start"], r["clip"]["end"]), (segs[1][0], segs[1][1]))
        saved = json.loads((self.dir / "moments.json").read_text(encoding="utf-8"))
        self.assertNotIn("segments", saved[1])
        self.assertEqual(len(self.edits()[0]["original"]["segments"]), 2)

    def test_snap_toggle_previews_snapped_times(self):
        c0 = self.app.api_clips()["clips"][0]
        r = self.app.api_moment(0, {"start": c0["start"] + 1.0, "snap": True})
        self.assertTrue(r["clip"]["snap"])
        self.assertEqual(r["changed"], ["times", "snap"])
        wr = r["clip"]["will_render"]
        starts = [w["start"] for w in self.words]
        self.assertTrue(any(abs(wr["start"] + 0.3 - s) < 0.05 for s in starts) or
                        any(abs(wr["start"] - (w["end"] + 0.02)) < 0.05 for w in self.words),
                        "snapped start lands on a word boundary")

    def test_bad_input_rejected(self):
        for body in ({"start": "abc"}, {"start": 50, "end": 40}, {"end": 999}, {"segments": [[1, 2, 3], "x"]},
                     {"segments": [[0, 10], [20, 30], [40, 50], [60, 70]]}, {"captions": "text"},
                     {"title": 5}, []):
            with self.assertRaises(review.ApiError, msg=str(body)):
                self.app.api_moment(0, body)
        with self.assertRaises(review.ApiError) as cm:
            self.app.api_moment(7, {"title": "x"})
        self.assertEqual(cm.exception.status, 404)
        self.assertEqual(self.edits(), [])

    def test_text_fields_and_overlap_warning(self):
        r = self.app.api_moment(0, {"captions": [" one ", "", "two", "three", "four"], "headline": "Big news",
                                    "title": "New title"})
        self.assertEqual(r["clip"]["captions"], ["one", "two", "three"])
        self.assertEqual(set(r["changed"]), {"captions", "headline", "title"})
        c1 = self.app.api_clips()["clips"][1]
        r = self.app.api_moment(0, {"start": c1["segments"][0][0] + 1, "end": c1["segments"][0][0] + 25})
        self.assertTrue(any("overlaps clip 2" in w for w in r["warnings"]))

    def test_render_job_rerenders_edited_moments(self):
        c0 = self.app.api_clips()["clips"][0]
        self.app.api_moment(0, {"end": c0["end"] - 5, "headline": "Hi", "approved": False,
                                "reject_reason": "boring"})
        self.assertEqual(self.app.api_render(), {"started": True})
        self.wait_job()
        st = self.app.api_status()
        self.assertTrue(st["done"], st)
        self.assertIsNone(st["error"])
        got = self.render.calls[0]
        self.assertAlmostEqual(got[0]["end"], round(c0["end"] - 5, 2))
        self.assertTrue(got[1]["keep_times"])           # the unedited clip keeps its exact times
        d = self.app.api_clips()
        self.assertEqual(d["clips"][0]["changed"], [])
        self.assertEqual(d["clips"][0]["headline"], "Hi")
        clips = json.loads((self.dir / "clips.json").read_text(encoding="utf-8"))["clips"]
        self.assertEqual(clips[0]["approved"], False)
        self.assertEqual(clips[0]["reject_reason"], "boring")
        rows = (self.dir / "post_queue.csv").read_text(encoding="utf-8-sig")
        self.assertNotIn(clips[0]["file"], rows)       # rejected clips aren't queued for posting
        self.assertIn(clips[1]["file"], rows)

    def test_render_error_is_reported(self):
        def boom(moments):
            raise review.ClipperError("ffmpeg exploded")
        self.app.render_fn = boom
        self.app.api_render()
        self.wait_job()
        self.assertEqual(self.app.api_status()["error"], "ffmpeg exploded")

    def test_no_edits_while_rendering(self):
        self.app.job["running"] = True
        with self.assertRaises(review.ApiError) as cm:
            self.app.api_moment(0, {"title": "x"})
        self.assertEqual(cm.exception.status, 409)
        with self.assertRaises(review.ApiError):
            self.app.api_render()

    def test_unedited_moments_survive_snap_unchanged(self):
        """Re-snapping the rendered clips with keep_times gives identical times (cache hits)."""
        clips = json.loads((self.dir / "clips.json").read_text(encoding="utf-8"))["clips"]
        clean, _ = select.snap_moments([review.moment_from_clip(c) for c in clips], self.words, CFG, [0, 180])
        self.assertEqual([select.moment_spans(m) for m in clean], [select.moment_spans(c) for c in clips])


class NewClipFieldsTest(unittest.TestCase):
    """Cold open, loop ending, headline and output size survive the review round trip."""
    words = all_words(synthetic_transcript())
    cfg = {**CFG, "cold_open": "auto", "loop_endings": "auto"}

    def snapped(self):
        clean, warns = select.snap_moments([
            {"start": 10.0, "end": 41.0, "cold_open": [24.0, 28.5], "title": "Cold", "score": 9},
            {"start": 128.0, "end": 158.0, "loop": True, "title": "Loop", "score": 8, "headline": "Big  news"},
        ], self.words, self.cfg, [0, 180])
        return clean

    def test_keep_times_keeps_cold_open_and_loop(self):
        clean = self.snapped()
        co, lp = clean
        self.assertTrue(co.get("cold_open") and lp.get("loop"))
        rendered = [{**m, "file": f"clips/0{i}.mp4", "srt": "x.srt", "width": 1080, "height": 1350, "punches": [2.0],
                     "cold_open_seconds": 4.0} for i, m in enumerate(clean, 1)]
        moments = [review.moment_from_clip(c) for c in rendered]
        self.assertFalse({"srt", "width", "height", "punches", "cold_open_seconds"} & set(moments[0]))
        again, warns = select.snap_moments(moments, self.words, self.cfg, [0, 180])
        self.assertEqual(again[0]["cold_open"], co["cold_open"])
        self.assertAlmostEqual(again[0]["duration"], co["duration"], places=2)
        self.assertTrue(again[1]["loop"])
        self.assertEqual(again[1]["headline"], "Big news")
        self.assertEqual([select.moment_spans(m) for m in again], [select.moment_spans(m) for m in clean])

    def test_cold_open_outside_the_edited_clip_is_dropped(self):
        co = self.snapped()[0]
        m = {**review.moment_from_clip(co), "start": co["cold_open"][1] + 0.5}
        again, warns = select.snap_moments([m], self.words, self.cfg, [0, 180])
        self.assertNotIn("cold_open", again[0])
        self.assertTrue(any("cold_open" in w for w in warns))


class ApiNewFieldsTest(ReviewTestBase):
    def setUp(self):
        super().setUp()
        self.app.cfg.update({"cold_open": "auto", "loop_endings": "auto", "headline": {"enabled": True},
                             "aspect": "4:5"})

    def test_cold_open_and_loop_edits(self):
        d = self.app.api_clips()
        self.assertEqual(d["features"], {"headline": True, "cold_open": True, "loop_endings": True, "aspect": "4:5"})
        c0 = d["clips"][0]
        r = self.app.api_moment(0, {"cold_open": [c0["start"] + 12.0, c0["start"] + 16.0], "loop": True})
        self.assertEqual(set(r["changed"]), {"cold_open", "loop"})
        self.assertTrue(r["clip"]["will_render"]["cold_open"])
        self.assertIn("cold_open", r["clip"]["changed"])
        e = self.edits()[-1]
        self.assertTrue(e["after"]["cold_open"] and e["after"]["loop"])
        r = self.app.api_moment(0, {"cold_open": None, "loop": False})
        self.assertIsNone(r["clip"]["cold_open"])
        self.assertFalse(r["clip"]["loop"])
        for bad in ({"cold_open": "soon"}, {"loop": "yes"}):
            with self.assertRaises(review.ApiError):
                self.app.api_moment(0, bad)


class SecurityTest(ReviewTestBase):
    def test_token_and_host_checks(self):
        app = self.app
        app.port = 5555
        host = "127.0.0.1:5555"
        self.assertEqual(app.check_request(f"/{app.token}/api/clips", host), "api/clips")
        self.assertEqual(app.check_request(f"/{app.token}/", "localhost:5555"), "")
        self.assertIsNone(app.check_request("/api/clips", host))
        wrong = app.token[:-1] + ("y" if app.token.endswith("x") else "x")   # always differs from the token
        self.assertIsNone(app.check_request(f"/{wrong}/api/clips", host))
        self.assertIsNone(app.check_request(f"/{app.token}/api/clips", "evil.example:5555"))
        self.assertIsNone(app.check_request(f"/{app.token}/api/clips", None))

    def test_clip_files_only_from_clips_json(self):
        name = Path(self.app.data["clips"][0]["file"]).name
        self.assertIsNotNone(self.app.clip_file(name))
        (self.dir / "clips" / "other.mp4").write_bytes(b"x")
        for bad in ("other.mp4", "../meta.json", "..\\meta.json", "../clips/" + name, "", ".hidden"):
            self.assertIsNone(self.app.clip_file(bad), bad)

    def test_http_server(self):
        import threading
        httpd = review.make_server(self.app, 0)
        self.assertEqual(httpd.server_address[0], "127.0.0.1")
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{self.app.port}/{self.app.token}/"

        def req(url, data=None, ctype="application/json", headers=None):
            r = urllib.request.Request(url, data=data, headers={**({"Content-Type": ctype} if data else {}),
                                                                 **(headers or {})})
            try:
                with urllib.request.urlopen(r, timeout=10) as resp:
                    return resp.status, resp.read(), resp.headers
            except urllib.error.HTTPError as e:
                return e.code, e.read(), e.headers
        try:
            st, body, hd = req(base)
            self.assertEqual(st, 200)
            self.assertIn(b'src="editor.js"', body)
            self.assertIn("no-store", hd["Cache-Control"])
            self.assertEqual(req(base + "editor.js")[0], 200)
            st, body, _ = req(base + "api/clips")
            self.assertEqual((st, len(json.loads(body)["clips"])), (200, 2))
            self.assertEqual(req(f"http://127.0.0.1:{self.app.port}/api/clips")[0], 404)
            self.assertEqual(req(f"http://127.0.0.1:{self.app.port}/wrongtoken/api/clips")[0], 404)
            self.assertEqual(req(base + "api/clips", headers={"Host": "attacker.test"})[0], 404)
            st, body, _ = req(base + "api/moment/0", json.dumps({"title": "Via HTTP"}).encode())
            self.assertEqual((st, json.loads(body)["clip"]["title"]), (200, "Via HTTP"))
            self.assertEqual(req(base + "api/moment/0", b"title=x", "application/x-www-form-urlencoded")[0], 415)
            self.assertEqual(req(base + "api/moment/0", b"{not json")[0], 400)
            self.assertEqual(req(base + "api/moment/0", json.dumps({"start": "x"}).encode())[0], 400)
            name = Path(self.app.data["clips"][0]["file"]).name
            st, body, hd = req(base + "clips/" + name, headers={"Range": "bytes=10-19"})
            self.assertEqual((st, len(body), hd["Content-Range"]), (206, 10, "bytes 10-19/5000"))
            self.assertEqual(req(base + "clips/" + name, headers={"Range": "bytes=9000-"})[0], 416)
            self.assertEqual(req(base + "clips/..%2Fmeta.json")[0], 404)
            self.assertEqual(req(base + "source")[0], 404)      # .mkv can't be previewed
            self.assertEqual(req(base + "api/transcript?start=10&end=20")[0], 200)
        finally:
            httpd.shutdown()
            httpd.server_close()


class SelectExactTimesTest(unittest.TestCase):
    words = all_words(synthetic_transcript())

    def test_keep_times_is_not_snapped(self):
        m = {"start": 30.13, "end": 55.71, "title": "x", "score": 5, "keep_times": True, "headline": "H"}
        clean, warns = select.snap_moments([m], self.words, CFG, [0, 180])
        self.assertEqual((clean[0]["start"], clean[0]["end"]), (30.13, 55.71))
        self.assertTrue(clean[0]["keep_times"])
        self.assertEqual(clean[0]["headline"], "H")
        self.assertEqual(warns, [])

    def test_keep_times_segments_and_limits(self):
        m = {"start": 10, "end": 60, "segments": [[40, 50], [10, 20.5], [19, 22], [60, 60.5]], "title": "x",
             "keep_times": True}
        clean, warns = select.snap_moments([m], self.words, CFG, [0, 180])
        self.assertEqual(clean[0]["segments"], [[10, 22], [40, 50]])   # overlaps merged, tiny part dropped
        self.assertEqual(clean[0]["duration"], 22)
        short = {"start": 10, "end": 15, "title": "short", "keep_times": True}
        clean, warns = select.snap_moments([short], self.words, CFG, [0, 180])
        self.assertEqual(clean[0]["duration"], 5)
        self.assertTrue(any("kept as you set it" in w for w in warns))


if __name__ == "__main__":
    unittest.main(verbosity=2)
