#!/usr/bin/env python3
"""Unit tests for the pure helpers in select.py: transcript lines, chunking, moment
snapping, the no-AI heuristic and LLM reply parsing. No ffmpeg, Whisper or network.

    python3 tests/test_core_select.py
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import select  # noqa: E402
from clipper.util import ClipperError  # noqa: E402

PLAIN = "this is a plain sentence about some ordinary things."


def make_words(sentences: list[str], t0: float = 0.0, step: float = 0.4, word_s: float = 0.3,
               gap: float = 0.3) -> list[dict]:
    """Words for the given sentences: each word word_s long, `step` apart, `gap` between sentences."""
    out, t = [], t0
    for sent in sentences:
        for w in sent.split():
            out.append({"word": w, "start": round(t, 3), "end": round(t + word_s, 3)})
            t += step
        t += gap
    return out


def transcript(words: list[dict]) -> dict:
    return {"segments": [{"start": words[0]["start"], "end": words[-1]["end"], "words": words}]}


def sentence_starts(words: list[dict]) -> set[float]:
    return {w["start"] for i, w in enumerate(words) if select._is_sentence_start(words, i)}


def sentence_ends(words: list[dict]) -> set[float]:
    return {w["end"] for i, w in enumerate(words) if select._is_sentence_end(words, i)}


class TranscriptLinesTest(unittest.TestCase):
    def test_breaks_at_sentence_ends_and_long_pauses(self):
        words = make_words(["one two three four five six seven eight nine ten eleven twelve.",
                            "next sentence goes on for quite a while here."])
        words += make_words(["after a long pause."], t0=words[-1]["end"] + 3.0)
        lines = select.transcript_lines(transcript(words), {"peaks": []})
        self.assertEqual([ln["text"].split()[0] for ln in lines], ["one", "next", "after"])
        self.assertEqual(lines[0]["start"], words[0]["start"])
        self.assertTrue(all(ln["marks"] == [] for ln in lines))

    def test_max_line_length(self):
        words = make_words(["word " * 100])  # no sentence end at all: 40 s of speech
        lines = select.transcript_lines(transcript(words), {"peaks": []}, max_line_s=10)
        self.assertGreater(len(lines), 3)
        self.assertTrue(all(ln["end"] - ln["start"] <= 10 for ln in lines))

    def test_loud_and_laugh_marks(self):
        words = make_words(["that was so funny haha I really cannot believe it happened.", PLAIN])
        loud = {"peaks": [1.0, 2.0, 3.0]}
        lines = select.transcript_lines(transcript(words), loud)
        self.assertIn("🔊 LOUDx3", lines[0]["marks"])
        self.assertIn("😂 LAUGH", lines[0]["marks"])
        self.assertEqual(lines[1]["marks"], [])

    def test_segments_without_words_are_skipped(self):
        tr = {"segments": [{"start": 0, "end": 5, "words": []}, {"start": 5, "end": 9}]}
        self.assertEqual(select.transcript_lines(tr, {"peaks": []}), [])

    def test_format_line(self):
        ln = {"start": 3725.0, "end": 3730.0, "text": "hello", "marks": ["🔊 LOUD"]}
        self.assertEqual(select.format_line(ln, True), "[1:02:05] hello  🔊 LOUD")
        self.assertEqual(select.format_line({**ln, "start": 65, "marks": []}, False), "[01:05] hello")


class ChunkLinesTest(unittest.TestCase):
    def lines(self, n, every):
        return [{"start": i * every, "end": i * every + every - 1, "text": "x", "marks": []} for i in range(n)]

    def test_empty(self):
        self.assertEqual(select.chunk_lines([], 10), [])

    def test_chunks_by_minutes(self):
        chunks = select.chunk_lines(self.lines(30, 10.0), 2)  # 300 s in 2-minute chunks
        self.assertEqual([len(c) for c in chunks], [12, 12, 6])
        self.assertEqual(sum(chunks, []), self.lines(30, 10.0))

    def test_minimum_chunk_is_one_minute(self):
        chunks = select.chunk_lines(self.lines(30, 10.0), 0.1)
        self.assertEqual([len(c) for c in chunks], [6] * 5)


class SnapMomentsTest(unittest.TestCase):
    CFG = {"min_seconds": 15, "max_seconds": 30, "campaign": {"banned_words": ["Sponsor"]}}

    def setUp(self):
        # 60 sentences of 10 words (4.3 s each with the gap), about 258 s of speech.
        sents = [PLAIN] * 60
        sents[30] = "this part was paid for by our sponsor so thank you."
        self.words = make_words(sents)
        self.starts, self.ends = sentence_starts(self.words), sentence_ends(self.words)

    def snap(self, moments, cfg=None, **kw):
        return select.snap_moments(moments, self.words, cfg or self.CFG, **kw)

    def test_snaps_to_sentence_boundaries(self):
        got, warns = self.snap([{"start": 21.0, "end": 41.0, "title": "A", "score": 7}])
        self.assertEqual(len(got), 1)
        m = got[0]
        self.assertTrue(any(abs(m["start"] + 0.3 - s) < 0.03 for s in self.starts), m["start"])
        self.assertTrue(any(m["end"] > e and m["end"] - e <= 0.5 + 1e-6 for e in self.ends), m["end"])
        self.assertEqual(m["text"].split()[0], "this")
        self.assertTrue(m["text"].endswith("."))
        self.assertEqual(len(m["captions"]), 3)
        self.assertEqual(warns, [])

    def test_reversed_start_end_is_swapped(self):
        a, _ = self.snap([{"start": 21.0, "end": 41.0, "score": 7}])
        b, _ = self.snap([{"start": 41.0, "end": 21.0, "score": 7}])
        self.assertEqual((a[0]["start"], a[0]["end"]), (b[0]["start"], b[0]["end"]))

    def test_mm_ss_strings(self):
        a, _ = self.snap([{"start": 81.0, "end": 101.0}])
        b, _ = self.snap([{"start": "1:21", "end": "01:41"}])
        self.assertEqual((a[0]["start"], a[0]["end"]), (b[0]["start"], b[0]["end"]))

    def test_too_long_is_cut_at_a_sentence_end(self):
        got, _ = self.snap([{"start": 10.0, "end": 120.0}])
        m = got[0]
        self.assertLessEqual(m["duration"], 30)
        self.assertGreaterEqual(m["duration"], 15)
        self.assertTrue(m["text"].endswith("."))

    def test_too_short_is_extended(self):
        got, warns = self.snap([{"start": 21.0, "end": 24.0}])
        self.assertGreaterEqual(got[0]["duration"], 15)
        self.assertLessEqual(got[0]["duration"], 30)
        self.assertEqual(warns, [])

    def test_overlaps_keep_the_higher_score(self):
        got, warns = self.snap([{"start": 20, "end": 40, "title": "low", "score": 4},
                                {"start": 30, "end": 50, "title": "high", "score": 9},
                                {"start": 150, "end": 170, "title": "apart", "score": 2}])
        self.assertEqual([m["title"] for m in got], ["high", "apart"])
        self.assertTrue(any("overlaps" in w and "low" in w for w in warns))

    def test_banned_words(self):
        t = next(w["start"] for w in self.words if w["word"] == "sponsor")
        got, warns = self.snap([{"start": t - 10, "end": t + 10, "title": "ad"}])
        self.assertEqual(got[0]["banned_hits"], ["sponsor"])
        self.assertTrue(any("banned" in w for w in warns))
        clean, _ = self.snap([{"start": 20, "end": 40}])
        self.assertEqual(clean[0]["banned_hits"], [])

    def test_window_clamping(self):
        got, _ = self.snap([{"start": 30, "end": 70}], window=[50.0, 120.0])
        self.assertGreaterEqual(got[0]["start"], 50.0 - 2.5)
        got, warns = self.snap([{"start": 10, "end": 30}], window=[50.0, 120.0])
        self.assertEqual(got, [])
        self.assertTrue(any("outside" in w for w in warns))

    def test_invalid_times_and_limit(self):
        got, warns = self.snap([{"start": "soon", "end": 30}, {"title": "no times"},
                                {"start": 20, "end": 40, "score": 5}, {"start": 100, "end": 120, "score": 6}], n=1)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["score"], 6.0)
        self.assertEqual(sum("no valid start/end" in w for w in warns), 2)

    def test_bad_score_and_missing_captions(self):
        got, _ = self.snap([{"start": 20, "end": 40, "score": "great", "captions": ["only one", "  "]}])
        self.assertEqual(got[0]["score"], 5.0)
        self.assertEqual(got[0]["captions"][0], "only one")
        self.assertEqual(len(got[0]["captions"]), 3)

    def test_no_words(self):
        with self.assertRaises(ClipperError):
            select.snap_moments([{"start": 0, "end": 10}], [], self.CFG)


class HeuristicPickTest(unittest.TestCase):
    CFG = {"min_seconds": 15, "max_seconds": 30}

    def setUp(self):
        sents = [PLAIN] * 80  # about 344 s
        # An ad read stuffed with hot words: it would score high without the ad penalty.
        for k in (10, 11):
            sents[k] = "honestly this is insane and crazy, use code SAVE for a discount!"
        self.words = make_words(sents)
        self.tr = transcript(self.words)
        ad = [w for w in self.words if w["word"] in ("honestly", "discount!")]
        self.ad_span = (ad[0]["start"], ad[-1]["end"])

    def test_spread_and_no_overlap(self):
        got = select.heuristic_pick(self.tr, {"peaks": []}, self.CFG, 4)
        self.assertEqual(len(got), 4)
        starts = sorted(m["start"] for m in got)
        for a, b in zip(starts, starts[1:]):
            self.assertGreaterEqual(b - a, 30, starts)  # spread across the video, not one cluster
        for m in got:
            self.assertGreaterEqual(m["end"] - m["start"], 15)
            self.assertLessEqual(m["end"] - m["start"], 30)
            self.assertTrue(5 <= m["score"] <= 9.5)
            self.assertEqual(len(m["captions"]), 3)
            self.assertTrue(m["reason"].startswith("heuristic: "))

    def test_ad_read_penalty(self):
        got = select.heuristic_pick(self.tr, {"peaks": []}, self.CFG, 6)
        for m in got:
            self.assertFalse(m["start"] < self.ad_span[1] and self.ad_span[0] < m["end"], (m, self.ad_span))

    def test_loud_stretch_wins(self):
        peaks = [float(t) for t in range(200, 215)]
        best = select.heuristic_pick(self.tr, {"peaks": peaks}, self.CFG, 3)[0]
        self.assertTrue(best["start"] <= 214 and best["end"] >= 200, best)
        self.assertIn("loud seconds", best["reason"])

    def test_banned_words_are_never_picked(self):
        cfg = {**self.CFG, "campaign": {"banned_words": ["ordinary"]}}
        with self.assertRaises(ClipperError):  # every sentence but the ad read is banned
            select.heuristic_pick(self.tr, {"peaks": []}, cfg, 2)

    def test_no_speech(self):
        with self.assertRaises(ClipperError):
            select.heuristic_pick({"segments": []}, {"peaks": []}, self.CFG, 2)


class ParseLlmJsonTest(unittest.TestCase):
    def parse(self, text):
        return select.parse_llm_json(text)

    def test_fenced_with_trailing_commas(self):
        r = self.parse('Sure! Here are the clips:\n```json\n[{"start": 12.5, "end": 40, "title": "A", "score": 9, '
                       '"reason": "r", "captions": ["a","b","c"],},]\n```\nHope it helps!')
        self.assertEqual(r, [{"start": 12.5, "end": 40.0, "title": "A", "score": 9, "reason": "r",
                              "captions": ["a", "b", "c"]}])

    def test_think_tags_unquoted_keys_single_quotes(self):
        r = self.parse("<think>hmm</think>{\"clips\": [{start: '1:05', end: '1:40', title: 'B', score: 8, "
                       "captions: 'one caption'}]}")
        self.assertEqual((r[0]["start"], r[0]["end"], r[0]["title"]), (65.0, 100.0, "B"))
        self.assertEqual(r[0]["captions"], ["one caption"])

    def test_objects_in_garbage(self):
        r = self.parse('garbage {"start": 100, "end": 130, "title": "C"} more garbage '
                       '{"start": 140, "end": 170, "title": "D"}')
        self.assertEqual([m["title"] for m in r], ["C", "D"])
        self.assertTrue(all(isinstance(m["start"], float) for m in r))

    def test_smart_quotes(self):
        r = self.parse("“[{“start”: 5, “end”: 30, “title”: “Smart quotes”}]”")
        self.assertEqual(r[0]["title"], "Smart quotes")

    def test_line_comments(self):
        r = self.parse('[\n  {"start": 1, "end": 20}, // the best one\n  {"start": 30, "end": 50}\n]')
        self.assertEqual(len(r), 2)

    def test_alternate_keys_and_wrappers(self):
        r = self.parse('{"moments": [{"start_time": "0:10", "end_time": "0:30", "why": "funny"}]}')
        self.assertEqual((r[0]["start"], r[0]["end"], r[0]["reason"]), (10.0, 30.0, "funny"))
        r = self.parse('{"results": [{"from": 1, "to": 2}]}')
        self.assertEqual((r[0]["start"], r[0]["end"]), (1.0, 2.0))
        r = self.parse('{"start": 3, "end": 9, "title": "single"}')
        self.assertEqual(r[0]["title"], "single")
        self.assertEqual(r[0]["score"], 5)

    def test_segments(self):
        r = self.parse('[{"start": 10, "end": 90, "segments": [[10, 20], [80, 90]]}]')
        self.assertEqual(r[0]["segments"], [[10.0, 20.0], [80.0, 90.0]])
        r = self.parse('[{"parts": [{"start": "1:00", "end": "1:10"}, {"start": 90, "end": 100}]}]')
        self.assertEqual((r[0]["start"], r[0]["end"]), (60.0, 100.0))

    def test_unusable_items_are_skipped(self):
        r = self.parse('[1, "text", {"title": "no times"}, {"start": 5, "end": 25}]')
        self.assertEqual(len(r), 1)

    def test_hopeless_replies_raise(self):
        for bad in ("", "   ", "I can't help with that.", '[{"title": "no times"}]', "[1, 2, 3]"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                self.parse(bad)


if __name__ == "__main__":
    unittest.main(verbosity=2)
