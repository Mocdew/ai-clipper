#!/usr/bin/env python3
"""Keyword highlighting in captions (issue #8): numbers and configured
keywords get keyword_color; the default look is unchanged when it is unset.

    python3 tests/test_caption_keywords.py
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper.captions import _ass_color, build_ass  # noqa: E402
from clipper.config import load_config  # noqa: E402

KW = _ass_color("#00E5FF")  # "&H00FFE500"
HI = _ass_color("#FFE600")
BASE = _ass_color("#FFFFFF")

WORDS = [
    {"word": "I", "start": 0.0, "end": 0.2},
    {"word": "made", "start": 0.2, "end": 0.5},
    {"word": "100", "start": 0.5, "end": 0.8},
    {"word": "dollars", "start": 0.8, "end": 1.1},
    {"word": "from", "start": 1.1, "end": 1.3},
    {"word": "money", "start": 1.3, "end": 1.7},
    {"word": "moves", "start": 1.7, "end": 2.0},
]


def _style(**overrides):
    style = {"font_size": 82, "color": "#FFFFFF", "highlight_color": "#FFE600",
             "words_per_line": 10, "karaoke": True}
    style.update(overrides)
    return style


def _dialogues(ass):
    return [ln for ln in ass.splitlines() if ln.startswith("Dialogue:")]


class CaptionKeywordsTest(unittest.TestCase):
    def test_default_look_is_unchanged_without_keyword_color(self):
        before = build_ass(WORDS, 0, 2, _style())
        assert KW not in before
        after = build_ass(WORDS, 0, 2, _style(keyword_color="", keywords=["money"]))
        assert after == before

    def test_numbers_get_keyword_color_in_karaoke(self):
        ass = build_ass(WORDS, 0, 2, _style(keyword_color="#00E5FF"))
        assert r"{\c" + KW + "}100" in ass
        # Plain words stay uncolored (base) in events where they are not spoken.
        assert r"{\c" + KW + "}MADE" not in ass
        assert r"{\c" + KW + "}DOLLARS" not in ass

    def test_keywords_match_case_insensitively_whole_words_only(self):
        ass = build_ass(WORDS, 0, 2, _style(keyword_color="#00E5FF", keywords=["Money"]))
        assert r"{\c" + KW + "}MONEY" in ass
        # "moves" shares a prefix with "money" but is a different word.
        assert r"{\c" + KW + "}MOVES" not in ass

    def test_spoken_word_keeps_the_karaoke_highlight(self):
        ass = build_ass(WORDS, 0, 2, _style(keyword_color="#00E5FF", keywords=["money"]))
        spoken_money = [d for d in _dialogues(ass) if r"{\c" + HI + r"\fscx108\fscy108}MONEY" in d]
        assert len(spoken_money) == 1
        # In that same event the keyword is karaoke-highlighted, not keyword-colored.
        assert r"{\c" + KW + "}MONEY" not in spoken_money[0]

    def test_non_karaoke_lines_color_keywords_too(self):
        ass = build_ass(WORDS, 0, 2, _style(keyword_color="#00E5FF", keywords=["money"],
                                            karaoke=False))
        events = _dialogues(ass)
        assert len(events) == 1
        assert r"{\c" + KW + "}100" in events[0]
        assert r"{\c" + KW + "}MONEY" in events[0]
        # The color resets to base right after each keyword so the next word is white.
        assert r"100{\c" + BASE + "}" in events[0]

    def test_numbers_with_punctuation_and_currency(self):
        words = [
            {"word": "$50,", "start": 0.0, "end": 0.3},
            {"word": "20%", "start": 0.3, "end": 0.6},
            {"word": "1,000", "start": 0.6, "end": 0.9},
            {"word": "v2", "start": 0.9, "end": 1.2},
        ]
        ass = build_ass(words, 0, 1.2, _style(keyword_color="#00E5FF", karaoke=False))
        event = _dialogues(ass)[0]
        assert r"{\c" + KW + "}$50," in event
        assert r"{\c" + KW + "}20%" in event
        assert r"{\c" + KW + "}1,000" in event
        assert r"{\c" + KW + "}V2" not in event  # a version tag is not a number

    def test_config_carries_keyword_options_through(self):
        with tempfile.TemporaryDirectory() as d:
            tmp_path = Path(d)
            style = load_config(tmp_path, overrides={
                "captions": {"keyword_color": "#00E5FF", "keywords": ["money"]}})["captions"]
            assert style["keyword_color"] == "#00E5FF"
            assert style["keywords"] == ["money"]
            assert r"{\c" + KW + "}MONEY" in build_ass(WORDS, 0, 2, style)
            # And the shipped default leaves the feature off.
            default = load_config(tmp_path)["captions"]
            assert not default.get("keyword_color")
            assert default.get("keywords") == []
            assert KW not in build_ass(WORDS, 0, 2, default)


if __name__ == "__main__":
    unittest.main(verbosity=2)
