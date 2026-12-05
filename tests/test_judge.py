#!/usr/bin/env python3
"""Unit tests for judge + critic selection, with a mocked LLM caller. No network.

    python3 tests/test_judge.py          (or: python3 -m pytest tests/test_judge.py)
"""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import select  # noqa: E402
from clipper.bench import synthetic_transcript  # noqa: E402

CFG = {"min_seconds": 20, "max_seconds": 60, "niche": "podcast", "candidates": {"topic_model": "off"}}
TRANS = synthetic_transcript(900)
LOUD = {"peaks": [float(t) for t in range(300, 310)]}


class FakeLLM:
    """Answers judge / pairwise / critic prompts from tables, and records every prompt.

    scores: {id: total-ish score} (all five rubric scores set to it); default 3.
    prefer: candidate id that wins every head-to-head when the model is unbiased.
    bias_a: always answer "A" (position bias).
    critic: {round: {id: verdict dict}}."""

    def __init__(self, scores=None, prefer=None, bias_a=False, critic=None, suggest=None):
        self.scores = scores or {}
        self.prefer = prefer
        self.bias_a = bias_a
        self.critic = critic or {}
        self.suggest = suggest or {}
        self.calls = {"judge": [], "pair": [], "critic": []}
        self.starts: dict[float, int] = {}

    def __call__(self, prompt: str) -> str:
        if prompt.startswith("You are a senior"):
            self.calls["judge"].append(prompt)
            out = []
            for cid, a in re.findall(r"^#(\d+) window \[([\d.]+) -", prompt, re.M):
                cid = int(cid)
                self.starts[round(float(a), 1)] = cid
                v = self.scores.get(cid, 3)
                j = {"id": f"#{cid}", "hook": v, "standalone": v, "payoff": v, "emotion": v, "brief_fit": v,
                     "total": 99, "reason": f"r{cid}", "title": f"T{cid}", "captions": ["a", "b", "c"]}
                j.update(self.suggest.get(cid, {}))
                out.append(j)
            return "```json\n" + json.dumps(out) + "\n```"
        if prompt.startswith("Two clips"):
            self.calls["pair"].append(prompt)
            if self.bias_a:
                return '{"winner": "A", "why": "first"}'
            a = float(re.search(r"CLIP A:\n\[([\d.]+)", prompt).group(1))
            ida = self.starts.get(round(a, 1))
            return json.dumps({"winner": "A" if ida == self.prefer else "B", "why": "x"})
        if prompt.startswith("You are reviewing"):
            self.calls["critic"].append(prompt)
            rnd = len(self.calls["critic"])
            ids = [int(x) for x in re.findall(r"^#(\d+) clip", prompt, re.M)]
            table = self.critic.get(rnd, {})
            return json.dumps([dict({"id": i, "verdict": "keep", "problem": ""}, **table.get(i, {})) for i in ids])
        raise AssertionError("unexpected prompt: " + prompt[:80])


def pick(fake, n=3, report=None):
    return select.judge_pick(TRANS, LOUD, CFG, n, "fake", caller=fake, report=report, k=12)


class RubricTest(unittest.TestCase):
    def test_weights_sum_to_one(self):
        self.assertAlmostEqual(sum(select.RUBRIC_WEIGHTS.values()), 1.0)

    def test_total(self):
        j = {"hook": 10, "standalone": 5, "payoff": 5, "emotion": 0, "brief_fit": 10}
        self.assertAlmostEqual(select.rubric_total(j), 0.35 * 10 + 0.2 * 5 + 0.2 * 5 + 0 + 0.1 * 10)

    def test_clamps_and_missing(self):
        self.assertAlmostEqual(select.rubric_total({"hook": 15, "standalone": -3}), 0.35 * 10 + 0.1 * 10)
        self.assertAlmostEqual(select.rubric_total({"hook": "8"}, has_brief=True), 0.35 * 8 + 0.1 * 5)

    def test_rubric_text_is_complete(self):
        text = select.JUDGE_RUBRIC.format(min_s=20, max_s=60)
        for key in select.RUBRIC_WEIGHTS:
            self.assertIn(key, text)
        self.assertIn("segments", text)
        self.assertIn("segments", select.CRITIC_QUESTIONS)


class PipelineTest(unittest.TestCase):
    def test_picks_top_scores_without_overlap(self):
        fake = FakeLLM(scores={4: 9, 7: 8, 2: 6})
        report = {}
        got = pick(fake, report=report)
        self.assertEqual([m["candidate"] for m in got], [4, 7, 2])
        self.assertEqual(got[0]["title"], "T4")
        self.assertAlmostEqual(got[0]["score"], 9.0)
        self.assertEqual(len(fake.calls["judge"]), 1, "12 candidates fit one judging request")
        self.assertEqual(len(fake.calls["critic"]), 1)
        self.assertEqual(report["picked"], [4, 7, 2])
        self.assertEqual(report["judged"][0]["model_total"], 99, "the model's own total is kept for reference")
        self.assertEqual(report["judged"][0]["total"], 9.0, "but ranking uses the rubric weights")
        for i, m in enumerate(got):
            for o in got[i + 1:]:
                self.assertFalse(select.spans_overlap(m, o))

    def test_batches(self):
        fake = FakeLLM()
        select.judge_candidates([{"id": i, "start": i * 50.0, "end": i * 50.0 + 30, "duration": 30, "text": "x"}
                                 for i in range(1, 27)], CFG, fake, batch=12)
        self.assertEqual(len(fake.calls["judge"]), 3)

    def test_suggested_bounds_applied_and_nonsense_ignored(self):
        cands = select.generate_candidates(TRANS, LOUD, None, CFG, k=12, topics={"method": "off"})
        c1, c2 = cands[0], cands[1]
        fake = FakeLLM(scores={c1["id"]: 9, c2["id"]: 8},
                       suggest={c1["id"]: {"suggested_start": c1["start"] + 2.0, "suggested_end": c1["end"] - 1},
                                c2["id"]: {"suggested_start": c2["start"] - 500, "suggested_end": "garbage"}})
        got = {m["candidate"]: m for m in pick(fake, n=2)}
        self.assertAlmostEqual(got[c1["id"]]["start"], round(c1["start"] + 2.0, 2))
        self.assertAlmostEqual(got[c1["id"]]["end"], round(c1["end"] - 1, 2))
        self.assertAlmostEqual(got[c2["id"]]["start"], round(c2["start"], 2), msg="far-away start ignored")
        self.assertAlmostEqual(got[c2["id"]]["end"], round(c2["end"], 2), msg="unreadable end ignored")

    def test_judge_may_join_segments(self):
        cands = select.generate_candidates(TRANS, LOUD, None, CFG, k=12, topics={"method": "off"})
        c = cands[0]
        segs = [[c["start"], c["start"] + 12], [c["end"] - 12, c["end"]]]
        got = pick(FakeLLM(scores={c["id"]: 9}, suggest={c["id"]: {"segments": segs}}), n=1)
        self.assertEqual(got[0]["segments"], [[round(a, 2), round(b, 2)] for a, b in segs])
        self.assertEqual((got[0]["start"], got[0]["end"]), (got[0]["segments"][0][0], got[0]["segments"][-1][1]))

    def test_unreadable_judge_raises(self):
        with self.assertRaises(ValueError):
            pick(lambda p: "sorry, I can't")


class PairwiseTest(unittest.TestCase):
    def test_consistent_preference_swaps_close_scores(self):
        fake = FakeLLM(scores={4: 7.0, 7: 6.5}, prefer=7)
        got = pick(fake, n=2)
        self.assertEqual([m["candidate"] for m in got], [7, 4])
        self.assertEqual([m["score"] for m in got], [7.1, 7.0], "the winner's score sits just above the loser's")
        report = {}
        pick(FakeLLM(scores={4: 7.0, 7: 6.5}, prefer=7), n=2, report=report)
        first = report["pairwise"][0]
        self.assertEqual((first["a"], first["b"], first["winner"]), (4, 7, 7))
        self.assertEqual(report["picked"][:2], [7, 4], "7 won in both orders, so it moved up")

    def test_position_bias_does_not_count(self):
        report = {}
        fake = FakeLLM(scores={4: 7.0, 7: 6.5}, bias_a=True)
        pick(fake, n=2, report=report)
        first = report["pairwise"][0]
        self.assertEqual(first["answers"], ["A", "A"])
        self.assertIsNone(first["winner"], "A in both orders = two different clips = no winner")
        self.assertEqual(report["picked"][:2], [4, 7], "order unchanged")
        self.assertEqual(len(fake.calls["pair"]) % 2, 0, "every comparison asks both orders")

    def test_only_close_scores_compared(self):
        fake = FakeLLM(scores={4: 9, 7: 5, 2: 4.5}, prefer=7)
        report = {}
        pick(fake, n=3, report=report)
        pairs = {(p["a"], p["b"]) for p in report["pairwise"]}
        self.assertNotIn((4, 7), pairs, "4 points apart: no tie-break")
        self.assertIn((7, 2), pairs)

    def test_pairwise_rule_direct(self):
        a = {"id": 1, "start": 0.0, "end": 30.0, "text": "a"}
        b = {"id": 2, "start": 100.0, "end": 130.0, "text": "b"}
        answers = iter(['{"winner": "B"}', '{"winner": "A"}'])   # B first, then A after the swap = clip 2 both times
        self.assertEqual(select.pairwise(a, b, lambda p: next(answers))[0], 2)
        answers = iter(['{"winner": "B"}', '{"winner": "B"}'])   # disagree
        self.assertIsNone(select.pairwise(a, b, lambda p: next(answers))[0])
        answers = iter(['nonsense', 'nonsense', '{"winner": "A"}'])   # unreadable (with retry) -> no winner
        self.assertIsNone(select.pairwise(a, b, lambda p: next(answers))[0])


class CriticTest(unittest.TestCase):
    def test_fix_applied(self):
        cands = select.generate_candidates(TRANS, LOUD, None, CFG, k=12, topics={"method": "off"})
        c = cands[0]
        fake = FakeLLM(scores={c["id"]: 9}, critic={1: {c["id"]: {"verdict": "fix", "new_start": c["start"] + 3,
                                                                  "problem": "slow first line"}}})
        got = pick(fake, n=1)
        self.assertAlmostEqual(got[0]["start"], round(c["start"] + 3, 2))
        self.assertIn("critic fixed: slow first line", got[0]["reason"])

    def test_replace_loop_two_rounds_max(self):
        # Round 1 replaces 4 -> 7 is promoted and reviewed in round 2, which replaces it -> 2 is
        # promoted without a third review.
        fake = FakeLLM(scores={4: 9, 9: 8.5, 7: 8, 2: 7},
                       critic={1: {4: {"verdict": "replace", "problem": "needs context"}},
                               2: {7: {"verdict": "replace", "problem": "trails off"}}})
        report = {}
        got = pick(fake, n=2, report=report)
        ids = [m["candidate"] for m in got]
        self.assertNotIn(4, ids)
        self.assertNotIn(7, ids)
        self.assertIn(9, ids)
        self.assertEqual(len(fake.calls["critic"]), 2, "max 2 critic rounds")
        self.assertIn("#7 clip", fake.calls["critic"][1], "the promoted clip is critiqued")
        self.assertNotIn("#9 clip", fake.calls["critic"][1], "kept clips aren't re-reviewed")
        third = [m for m in got if m["candidate"] not in (9,)][0]
        self.assertIn("not reviewed", third["reason"])
        self.assertEqual(sum(1 for x in report["critic"] if x["verdict"] == "replace"), 2)

    def test_replace_with_nothing_left(self):
        cands = select.generate_candidates(TRANS, LOUD, None, CFG, k=12, topics={"method": "off"})
        only = {c["id"]: {"verdict": "replace"} for c in cands}
        got = pick(FakeLLM(scores={cands[0]["id"]: 9}, critic={1: only, 2: only}), n=len(cands))
        self.assertLessEqual(len(got), len(cands))

    def test_fix_on_joined_clip_moves_outer_edges(self):
        m = {"start": 10.0, "end": 80.0, "segments": [[10.0, 25.0], [60.0, 80.0]], "candidate": 1}
        rec = {"id": 1, "start": 10.0, "end": 80.0}
        select._apply_fix(m, rec, {"new_start": 12.0})
        self.assertEqual(m["segments"], [[12.0, 25.0], [60.0, 80.0]])
        self.assertEqual(m["start"], 12.0)
        select._apply_fix(m, rec, {"new_segments": [[12.0, 40.0]]})
        self.assertNotIn("segments", m, "one stretch = stop joining")
        self.assertEqual((m["start"], m["end"]), (12.0, 40.0))


class OptionalFieldsTest(unittest.TestCase):
    def test_prompts_follow_the_settings(self):
        recs = [{"id": 1, "start": 0.0, "end": 30.0, "duration": 30, "text": "x"}]
        off = select.build_judge_prompt(recs, CFG)
        self.assertIn('"headline"', off)
        self.assertNotIn("cold_open", off)
        on = select.build_judge_prompt(recs, dict(CFG, cold_open="auto", loop_endings="auto"))
        self.assertIn("cold_open", on)
        self.assertIn('"loop": true', on)
        self.assertIn("(6)", select.critic_questions(dict(CFG, cold_open="auto")))
        self.assertNotIn("(6)", select.critic_questions(CFG))

    def test_fields_carried_and_critic_can_drop_cold_open(self):
        rec = {"id": 1, "start": 100.0, "end": 140.0, "text": "x"}
        j = {"total": 7, "headline": "He quit", "cold_open": [120, 124], "loop": "true", "title": "t"}
        m = select._to_moment(rec, j)
        self.assertEqual((m["headline"], m["cold_open"], m["loop"]), ("He quit", [120, 124], True))
        select._apply_fix(m, rec, {"cold_open": None})
        self.assertNotIn("cold_open", m)
        self.assertEqual((m["start"], m["end"]), (100.0, 140.0), "no new times: bounds unchanged")


class ParseTest(unittest.TestCase):
    def test_generic_objects(self):
        self.assertEqual(select.parse_json_objects('Sure: {"winner": "B", "why": "x",}')[0]["winner"], "B")
        self.assertEqual(len(select.parse_json_objects('{"scores": [{"id": 1}, {"id": 2}]}')), 2)
        with self.assertRaises(ValueError):
            select.parse_json_objects("no json here")

    def test_moments_still_parse(self):
        got = select.parse_llm_json('[{"start": "1:02", "end": 90, "title": "x"}, 5, "junk"]')
        self.assertEqual(got[0]["start"], 62.0)


class StyleTest(unittest.TestCase):
    def test_selection_style(self):
        self.assertEqual(select.selection_style({}), "judge")
        self.assertEqual(select.selection_style({"ai": {"selection": "oneshot"}}), "oneshot")

    def test_pick_moments_routes(self):
        fake = FakeLLM(scores={4: 9})
        orig = select.call_llm
        select.call_llm = lambda prompt, cfg, provider: fake(prompt)
        try:
            got = select.pick_moments(TRANS, LOUD, CFG, 2, "groq")
            self.assertTrue(fake.calls["judge"] and fake.calls["critic"])
            self.assertEqual(got[0]["candidate"], 4)
        finally:
            select.call_llm = orig


if __name__ == "__main__":
    unittest.main(verbosity=1)
