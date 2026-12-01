from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from clipper.captions import build_ass
from clipper.config import load_config
from clipper.util import ClipperError


def test_bold_is_the_existing_default(tmp_path):
    default = load_config(tmp_path)["captions"]
    got = load_config(tmp_path, overrides={"captions": {"preset": "bold"}})["captions"]
    assert build_ass([], 0, 1, default) == build_ass([], 0, 1, got)


def test_explicit_caption_values_win_across_layers(tmp_path):
    (tmp_path / "clipper.yaml").write_text("captions: {preset: minimal, font_size: 47, outline: 4}\n")
    campaigns = tmp_path / "campaigns"
    campaigns.mkdir()
    (campaigns / "demo.yaml").write_text("captions: {preset: boxed, outline: 5}\n")
    style = load_config(tmp_path, "demo", {"captions": {"words_per_line": 2}})["captions"]
    assert (style["font_size"], style["outline"], style["words_per_line"]) == (47, 5, 2)
    assert style["box"] is True
    assert ",100,100,0,0,3,5," in build_ass([], 0, 1, style)


def test_minimal_and_unknown_preset(tmp_path):
    style = load_config(tmp_path, overrides={"captions": {"preset": "minimal"}})["captions"]
    assert style["font_size"] < 82
    assert style["uppercase"] is False
    with pytest.raises(ClipperError, match="captions.preset"):
        load_config(tmp_path, overrides={"captions": {"preset": "unknown"}})
