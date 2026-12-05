#!/usr/bin/env python3
"""Unit tests for the brand-name glossary (caption spelling fixes). No ffmpeg needed.

    python3 tests/test_glossary.py          (or: python3 -m pytest tests/test_glossary.py)
"""
from __future__ import annotations

import copy
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import glossary, tighten, transcribe  # noqa: E402
from clipper.captions import build_ass  # noqa: E402
from clipper.config import load_config  # noqa: E402

TERMS = ["Clipsmith", "MrBeast", "Acme Pod", "Stripe", "Notion", "Twitch", "Kick"]


def W(text: str, t0: float = 0.0, step: float = 0.3) -> list[dict]:
    """One word per 0.3 s (0.25 s long), like Whisper's output."""
    return [{"start": round(t0 + i * step, 3), "end": round(t0 + i * step + 0.25, 3), "word": w, "p": 0.9}
            for i, w in enumerate(text.split())]


def fixed(text: str, terms=TERMS, replace=None) -> str:
    ws, _ = glossary.fix_words(W(text), terms, replace)
    return " ".join(w["word"] for w in ws)


class MatcherTest(unittest.TestCase):
    def test_exact_case_and_spacing(self):
        self.assertEqual(fixed("I use clip smith daily"), "I use Clipsmith daily")
        self.assertEqual(fixed("we love clipsmith"), "we love Clipsmith")
        self.assertEqual(fixed("streaming on kick tonight"), "streaming on Kick tonight")

    def test_multi_word_spoken_abbreviation(self):
        self.assertEqual(fixed("mister beast just posted"), "MrBeast just posted")
        self.assertEqual(fixed("Mr. Beast, again"), "MrBeast, again")
        self.assertEqual(fixed("Mr Beast"), "MrBeast")

    def test_fuzzy_single_word(self):
        self.assertEqual(fixed("Klipsmith rocks"), "Clipsmith rocks")      # 1 edit
        self.assertEqual(fixed("Clipsmyth rocks"), "Clipsmith rocks")      # 1 edit
        self.assertEqual(fixed("Clipsmythe rocks"), "Clipsmith rocks")     # 2 edits, same first letter
        self.assertEqual(fixed("Glipsmyth rocks"), "Glipsmyth rocks")      # 2 edits, first letter differs

    def test_fuzzy_multi_word(self):
        self.assertEqual(fixed("listen to acne pod today"), "listen to Acme Pod today")
        self.assertEqual(fixed("clips myth is great"), "Clipsmith is great")

    def test_no_false_positives_on_common_words(self):
        text = ("strip the motion from the nation and switch the witch then stride on the string "
                "this clip with music is a clip and a pod of whales and they kicked it")
        self.assertEqual(fixed(text), text)

    def test_short_terms_are_never_fuzzy(self):
        # "Kick" has 4 letters: only an exact match counts, so "kicks"/"sick" stay.
        self.assertEqual(fixed("he kicks the sick ball"), "he kicks the sick ball")

    def test_does_not_swallow_neighbours(self):
        self.assertEqual(fixed("a clipsmith thing"), "a Clipsmith thing")
        self.assertEqual(fixed("the Acme Pod show"), "the Acme Pod show")

    def test_already_right_is_untouched(self):
        ws = W("the Acme Pod show by MrBeast")
        out, n = glossary.fix_words(ws, TERMS)
        self.assertEqual(n, 0)
        self.assertEqual(out, ws)

    def test_punctuation_and_possessive_kept(self):
        self.assertEqual(fixed('"clip smith," he said'), '"Clipsmith," he said')
        self.assertEqual(fixed("mister beast's video."), "MrBeast's video.")
        self.assertEqual(fixed("was it klipsmith?"), "was it Clipsmith?")

    def test_punctuation_inside_a_span_stops_the_join(self):
        self.assertEqual(fixed("a clip, smith said"), "a clip, smith said")

    def test_merged_word_keeps_timing_orig_and_fields(self):
        ws = W("hi mister beast here")
        ws[1]["speaker"] = "A"
        ws[2]["p"] = 0.4
        out, n = glossary.fix_words(ws, TERMS)
        self.assertEqual(n, 1)
        self.assertEqual(len(out), 3)
        mb = out[1]
        self.assertEqual(mb["word"], "MrBeast")
        self.assertEqual(mb["orig"], "mister beast")
        self.assertEqual((mb["start"], mb["end"]), (ws[1]["start"], ws[2]["end"]))
        self.assertEqual(mb["p"], 0.4)
        self.assertEqual(mb["speaker"], "A")
        self.assertNotIn("orig", out[0])
        self.assertNotIn("orig", ws[1])  # input not changed

    def test_no_join_across_a_long_pause(self):
        ws = W("clip") + W("smith", t0=3.0)
        out, n = glossary.fix_words(ws, TERMS)
        self.assertEqual((n, [w["word"] for w in out]), (0, ["clip", "smith"]))

    def test_replace_runs_after_glossary_and_keeps_first_orig(self):
        rep = {"chat gbt": "ChatGPT", "Clipsmith": "Clipsmith AI"}
        ws, n = glossary.fix_words(W("ask chat GBT about clip smith"), TERMS, rep)
        self.assertEqual([w["word"] for w in ws], ["ask", "ChatGPT", "about", "Clipsmith AI"])
        self.assertEqual(ws[-1]["orig"], "clip smith")
        self.assertEqual(n, 3)

    def test_replace_is_exact_only(self):
        self.assertEqual(fixed("the gonna thing", terms=[], replace={"gona": "going to"}), "the gonna thing")
        self.assertEqual(fixed("I'm Gona go", terms=[], replace={"gona": "gonna"}), "I'm gonna go")

    def test_edit_distance(self):
        self.assertEqual(glossary.edit_distance("kitten", "sitting"), 3)
        self.assertEqual(glossary.edit_distance("klipsmith", "clipsmith"), 1)
        self.assertEqual(glossary.edit_distance("abc", "abcdefgh"), 3)  # capped


class TranscriptTest(unittest.TestCase):
    def transcript(self):
        return {"model": "small", "offset": 0.0, "segments": [
            {"start": 0.0, "end": 1.2, "text": "I use clip smith daily", "words": W("I use clip smith daily")},
            {"start": 5.0, "end": 6.0, "text": "nothing here", "words": W("nothing here", t0=5.0)},
        ]}

    def test_apply_glossary(self):
        tr = self.transcript()
        before = copy.deepcopy(tr)
        out = glossary.apply_glossary(tr, {"glossary": ["Clipsmith"]}, quiet=True)
        self.assertEqual(tr, before)  # transcript.json data stays as Whisper wrote it
        self.assertEqual(out["segments"][0]["text"], "I use Clipsmith daily")
        self.assertIs(out["segments"][1], tr["segments"][1])
        self.assertEqual(out["glossary_fixes"], 1)
        self.assertEqual([w["word"] for w in transcribe.all_words(out)],
                         ["I", "use", "Clipsmith", "daily", "nothing", "here"])

    def test_no_glossary_is_a_no_op(self):
        tr = self.transcript()
        self.assertIs(glossary.apply_glossary(tr, {}), tr)
        self.assertIs(glossary.apply_glossary(tr, {"glossary": [], "replace": {}}), tr)
        self.assertIsNone(glossary.apply_glossary(None, {"glossary": ["X"]}))

    def test_fixes_reach_filler_cuts_and_captions(self):
        # Fixed words go through tighten (plan_keeps -> remap_words) into the .ass captions.
        tr = glossary.apply_glossary(self.transcript(), {"glossary": ["Clipsmith"]}, quiet=True)
        ws = transcribe.all_words(tr)
        moment = {"start": 0.0, "end": 1.5}
        keeps = [k for g in tighten.plan_keeps(ws, moment, {"tighten": {}}) for k in g]
        ass = build_ass(tighten.remap_words(ws, keeps), 0.0, tighten.kept_seconds(keeps),
                        {"uppercase": True, "karaoke": False})
        self.assertIn("CLIPSMITH", ass)
        self.assertNotIn("SMITH DAILY", ass)


class PromptAndCacheTest(unittest.TestCase):
    def test_whisper_prompt(self):
        self.assertIsNone(glossary.whisper_prompt({}))
        cfg = {"glossary": ["Clipsmith", "MrBeast", "clipsmith"], "replace": {"chat gbt": "ChatGPT", "x": "MrBeast"}}
        self.assertEqual(glossary.whisper_prompt(cfg), "Clipsmith, MrBeast, ChatGPT.")
        self.assertEqual(glossary.whisper_prompt({"glossary": "Acme Pod, Clipsmith"}), "Acme Pod, Clipsmith.")

    def test_whisper_prompt_stays_short(self):
        cfg = {"glossary": [f"Brandname{i:03d}" for i in range(200)]}
        p = glossary.whisper_prompt(cfg)
        self.assertLessEqual(len(p), glossary.PROMPT_MAX_CHARS + 1)
        self.assertTrue(p.startswith("Brandname000, Brandname001"))

    def test_cache_mismatch_includes_glossary(self):
        cached = {"segments": [], "offset": 0.0, "model": "small", "language": "en"}
        self.assertIsNone(transcribe.cache_mismatch(cached, 0.0, "small", None))
        self.assertIsNone(transcribe.cache_mismatch(cached, 0.0, "small", None, None))
        self.assertIn("glossary", transcribe.cache_mismatch(cached, 0.0, "small", None, "Clipsmith."))
        cached["prompt"] = "Clipsmith."
        self.assertIsNone(transcribe.cache_mismatch(cached, 0.0, "small", None, "Clipsmith."))
        self.assertIn("glossary", transcribe.cache_mismatch(cached, 0.0, "small", None, "Clipsmith, MrBeast."))
        self.assertIn("glossary", transcribe.cache_mismatch(cached, 0.0, "small", None))


class ConfigTest(unittest.TestCase):
    def test_campaign_adds_to_user_glossary(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "clipper.yaml").write_text("glossary: [Clipsmith]\nreplace:\n  mister beast: MrBeast\n",
                                            encoding="utf-8")
            (d / "campaigns").mkdir()
            (d / "campaigns" / "acme.yaml").write_text(
                "name: acme\nglossary: [Acme Pod, Clipsmith]\nreplace:\n  chat gbt: ChatGPT\n", encoding="utf-8")
            base = load_config(d)
            self.assertEqual(glossary.glossary_cfg(base), (["Clipsmith"], {"mister beast": "MrBeast"}))
            camp = load_config(d, campaign="acme")
            terms, rep = glossary.glossary_cfg(camp)
            self.assertEqual(terms, ["Clipsmith", "Acme Pod"])
            self.assertEqual(rep, {"mister beast": "MrBeast", "chat gbt": "ChatGPT"})

    def test_defaults_are_empty(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(glossary.glossary_cfg(load_config(Path(d))), ([], {}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
