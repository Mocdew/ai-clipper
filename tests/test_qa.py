#!/usr/bin/env python3
"""Unit tests for the post-render self-check (qa.py): ffmpeg log parsing, caption checks,
media/face/campaign checks, and one real check of a generated clip (skipped without ffmpeg).

    python3 tests/test_qa.py          (or: python3 -m pytest tests/test_qa.py)
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import qa  # noqa: E402
from clipper.captions import build_ass, build_srt  # noqa: E402
from clipper.util import _bin  # noqa: E402

Q = qa.qcfg({})

LOG = """\
[Parsed_ebur128_1 @ 0x1] t: 0.1  TARGET:-23 LUFS    M:-120.7 S:-120.7     I: -70.0 LUFS       LRA:   0.0 LU
[Parsed_freezedetect_2 @ 0x2] lavfi.freezedetect.freeze_start: 3
[Parsed_blackdetect_1 @ 0x3] black_start:3 black_end:5.033333 black_duration:2.033333
[Parsed_freezedetect_2 @ 0x2] lavfi.freezedetect.freeze_duration: 2.033333
[Parsed_freezedetect_2 @ 0x2] lavfi.freezedetect.freeze_end: 5.033333
[Parsed_silencedetect_0 @ 0x4] silence_start: 5.018073
[Parsed_silencedetect_0 @ 0x4] silence_end: 7.500045 | silence_duration: 2.481973
[Parsed_freezedetect_2 @ 0x2] lavfi.freezedetect.freeze_start: 9.5
[Parsed_silencedetect_0 @ 0x4] silence_start: -0.002
[Parsed_astats_2 @ 0x5] Peak level dB: -0.050000
[Parsed_ebur128_1 @ 0x1] Summary:

  Integrated loudness:
    I:         -22.0 LUFS
    Threshold: -32.1 LUFS

  True peak:
    Peak:      -1.2 dBFS
"""


def words(*spec):
    """("hello", 0.0, 0.4), ... -> word dicts."""
    return [{"word": w, "start": a, "end": b} for w, a, b in spec]


def clip(**kw):
    c = {"file": "clips/01_x.mp4", "srt": "clips/01_x.srt", "duration": 12.0, "width": 1080, "height": 1920,
         "reframe": "blur"}
    c.update(kw)
    return c


class ParseTest(unittest.TestCase):
    def test_parse_log(self):
        a = qa.parse_analysis(LOG, 12.0)
        self.assertEqual(a["black"], [[3.0, 5.033333]])
        self.assertEqual(a["frozen"], [[3.0, 5.033333], [9.5, 12.0]], "an open freeze runs to the end")
        self.assertEqual(a["silence"], [[5.018073, 7.500045], [0.0, 12.0]])
        self.assertEqual(a["lufs"], -22.0, "the summary's I:, not the running one")
        self.assertEqual(a["true_peak"], -1.2)
        self.assertEqual(a["peak_db"], -0.05)

    def test_empty_log(self):
        a = qa.parse_analysis("", 10)
        self.assertEqual((a["black"], a["lufs"], a["peak_db"]), ([], None, None))

    def test_srt_and_ass_parsing(self):
        w = words(("hello", 0.0, 0.4), ("there", 0.45, 0.9), ("friend", 0.95, 1.4))
        cues = qa.srt_cues(build_srt(w, 2.0))
        self.assertEqual(cues[0][0], 0.0)
        self.assertIn("hello", cues[0][2].lower())
        ass = build_ass(w, 0.0, 2.0, {"words_per_line": 3}, play_res=(1080, 1350))
        ev = qa.caption_events(ass)
        self.assertEqual(ev[0][0], 0.0)
        self.assertNotIn("{", ev[0][2], "override tags are stripped")
        st = qa.ass_style(ass)
        self.assertEqual((st["play_w"], st["size"], st["margin_l"], st["margin_r"]), (1080, 82.0, 60, 60))


class CaptionTest(unittest.TestCase):
    def ass(self, w, dur, **style):
        return build_ass(w, 0.0, dur, {"words_per_line": 3, **style})

    def test_good_captions_pass(self):
        w = words(("we", 0.1, 0.3), ("found", 0.35, 0.7), ("it", 0.75, 1.0), ("today", 1.1, 1.6))
        self.assertEqual(qa.check_captions(clip(duration=2.0), self.ass(w, 2.0), build_srt(w, 2.0), Q), [])

    def test_late_first_caption(self):
        w = words(("finally", 2.0, 2.5), ("talking", 2.6, 3.0))
        p = qa.check_captions(clip(duration=4.0), self.ass(w, 4.0), None, Q)
        self.assertEqual([x["check"] for x in p], ["first_caption"])
        self.assertIn("2.0 s", p[0]["problem"])

    def test_too_many_lines(self):
        w = words(("internationalization", 0.0, 0.5), ("responsibilities", 0.5, 1.0), ("extraordinarily", 1.0, 1.5))
        p = qa.check_captions(clip(duration=2.0), self.ass(w, 2.0), None, Q)
        self.assertIn("caption_lines", [x["check"] for x in p])
        self.assertIn("words_per_line", p[0]["fix"])
        self.assertEqual(qa.check_captions(clip(duration=2.0), self.ass(w, 2.0, words_per_line=1), None, Q), [])

    def test_estimate_lines(self):
        self.assertEqual(qa.estimate_lines("HI THERE", 82, 960), 1)
        self.assertEqual(qa.estimate_lines(r"ONE\NTWO", 82, 960), 2)
        self.assertEqual(qa.estimate_lines("X" * 40, 82, 960), 3)

    def test_overlap_and_past_end(self):
        ass = self.ass(words(("a", 0.0, 0.3)), 1.0)
        ass += "Dialogue: 0,0:00:00.20,0:00:01.50,Cap,,0,0,0,,LATE\n"
        checks = [x["check"] for x in qa.check_captions(clip(duration=1.0), ass, None, Q)]
        self.assertIn("caption_lines", checks, "overlapping events stack into extra lines")
        self.assertIn("caption_sync", checks)

    def test_srt_disagrees(self):
        w = words(("hi", 0.0, 0.3), ("you", 0.35, 0.6))
        srt = build_srt(words(("hi", 0.5, 0.8), ("you", 0.85, 1.1)), 2.0)
        p = qa.check_captions(clip(duration=2.0), self.ass(w, 2.0), srt, Q)
        self.assertEqual([x["check"] for x in p], ["caption_sync"])

    def test_cold_open_restart(self):
        # 3 s cold open, then the clip proper starts with speech at 3.0 s
        w = words(("boom", 0.0, 0.4), ("then", 3.0, 3.3), ("this", 3.4, 3.7))
        self.assertEqual(qa.check_captions(clip(duration=5.0, cold_open_seconds=3.0), self.ass(w, 5.0), None, Q), [])
        p = qa.check_captions(clip(duration=8.0, cold_open_seconds=6.0), self.ass(w, 8.0), None, Q)
        self.assertIn("cold open", p[0]["problem"])

    def test_no_burned_captions(self):
        self.assertEqual(qa.check_captions(clip(), None, None, Q), [])


class MediaTest(unittest.TestCase):
    def info(self, **kw):
        i = {"duration": 12.0, "has_audio": True, "width": 1080, "height": 1920,
             "video_seconds": 12.0, "audio_seconds": 12.02}
        i.update(kw)
        return i

    def analysis(self, **kw):
        a = {"black": [], "frozen": [], "silence": [], "lufs": -16.2, "true_peak": -1.5, "peak_db": -1.6}
        a.update(kw)
        return a

    def test_clean_clip(self):
        self.assertEqual(qa.check_media(clip(), self.info(), self.analysis(), Q, {}), [])

    def test_black_not_double_reported_as_frozen(self):
        p = qa.check_media(clip(), self.info(), self.analysis(black=[[3, 5]], frozen=[[3, 5], [8, 10]]), Q, {})
        self.assertEqual([x["check"] for x in p], ["black", "frozen"])
        self.assertIn("2.0 s", p[1]["problem"], "only the 8-10 s freeze counts")
        p = qa.check_media(clip(), self.info(), self.analysis(black=[[3, 5]], frozen=[[3, 5]]), Q, {})
        self.assertEqual([x["check"] for x in p], ["black"])

    def test_short_stretches_ignored(self):
        a = self.analysis(black=[[1, 1.5]], silence=[[2, 3]])
        self.assertEqual(qa.check_media(clip(), self.info(), a, Q, {}), [])

    def test_av_length_and_size(self):
        p = qa.check_media(clip(), self.info(audio_seconds=11.5, width=1080, height=1350), self.analysis(), Q, {})
        self.assertEqual(sorted(x["check"] for x in p), ["av_length", "size"])

    def test_length_vs_expected(self):
        p = qa.check_media(clip(duration=15.0), self.info(), self.analysis(), Q, {})
        self.assertEqual([x["check"] for x in p], ["length"])

    def test_loudness_and_clipping(self):
        p = qa.check_media(clip(), self.info(), self.analysis(lufs=-25.0, peak_db=0.0), Q,
                           {"video": {"normalize_audio": False}})
        self.assertEqual([x["check"] for x in p], ["loudness", "clipping"])
        self.assertIn("normalize_audio", p[0]["fix"])

    def test_no_audio(self):
        p = qa.check_media(clip(), self.info(has_audio=False, audio_seconds=None), self.analysis(lufs=None), Q, {})
        self.assertEqual([x["check"] for x in p], ["no_audio"])


class FaceCampaignTest(unittest.TestCase):
    def test_face_cutoff(self):
        self.assertEqual(qa.check_face(clip(reframe="face", face_cutoff=0.1), Q), [])
        p = qa.check_face(clip(reframe="face", face_cutoff=0.4), Q)
        self.assertIn("40%", p[0]["problem"])
        self.assertIn("--reframe blur", p[0]["fix"])
        self.assertEqual(qa.check_face(clip(reframe="blur", face_cutoff=0.9), Q), [])

    def test_banned_and_required(self):
        srt = build_srt(words(("this", 0.0, 0.3), ("damn", 0.35, 0.6), ("Acme", 0.7, 1.0), ("Cloud", 1.05, 1.4)), 2.0)
        cfg = {"campaign": {"banned_words": ["damn", "heck"], "required_terms": ["Acme Cloud", "Widget"]}}
        p = qa.check_campaign(clip(), srt, cfg)
        self.assertEqual([x["check"] for x in p], ["banned_words", "required_terms"])
        self.assertIn("damn", p[0]["problem"])
        self.assertNotIn("heck", p[0]["problem"])
        self.assertIn("Widget", p[1]["problem"])
        self.assertNotIn("Acme", p[1]["problem"])
        self.assertEqual(qa.check_campaign(clip(), srt, {}), [])

    def test_summary(self):
        cs = [clip(qa={"ok": True, "problems": []}),
              clip(file="clips/02_y.mp4", qa={"ok": False, "problems": [{"check": "black", "problem": "black screen",
                                                                          "fix": "move it"}]})]
        self.assertEqual(qa.summary_lines(cs), ["Clip 2 (02_y.mp4): black screen. Try: move it."])
        self.assertEqual(qa.summary_lines(cs[:1]), ["QA: all 1 clips passed the automatic checks."])


@unittest.skipUnless(_bin("ffmpeg") and _bin("ffprobe"), "needs ffmpeg")
class RealClipTest(unittest.TestCase):
    def make(self, path: Path, black: bool):
        draw = "drawbox=x=0:y=0:w=iw:h=ih:color=black:t=fill:enable='between(t,3,5)'" if black else "null"
        subprocess.run([_bin("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
                        "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=8", "-f", "lavfi", "-i", "sine=f=440:d=8",
                        "-vf", draw, "-af", "loudnorm=I=-16", "-ar", "48000", "-c:v", "libx264",
                        "-c:a", "aac", "-shortest", str(path)], check=True)

    def test_black_section_flagged_and_cached(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d) / "a folder with spaces"
            (d / "clips").mkdir(parents=True)
            self.make(d / "clips" / "01_bad.mp4", black=True)
            self.make(d / "clips" / "02_good.mp4", black=False)
            clips = [clip(file="clips/01_bad.mp4", srt=None, duration=8.0, width=360, height=640),
                     clip(file="clips/02_good.mp4", srt=None, duration=8.0, width=360, height=640)]
            out = qa.run_qa(d, clips, {})
            self.assertEqual([x["check"] for x in clips[0]["qa"]["problems"]], ["black"])
            self.assertTrue(clips[1]["qa"]["ok"], clips[1]["qa"])
            self.assertTrue((d / "qa.json").exists())
            self.assertEqual(out["clips"]["clips/01_bad.mp4"]["result"]["measured"]["black"][0][0], 3.0)
            again = [dict(c) for c in clips]
            for c in again:
                c.pop("qa")
            qa.run_qa(d, again, {})
            self.assertEqual(again[0]["qa"], clips[0]["qa"], "cached result reused")


if __name__ == "__main__":
    unittest.main(verbosity=1)
