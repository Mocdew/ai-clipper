"""Regression tests for issue #20: batch mode keeps going and honours --out."""
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from clipper import cli  # noqa: E402
from clipper.util import ClipperError  # noqa: E402


def _args(tmp_path, sources):
    return types.SimpleNamespace(
        source=str(sources), out=str(tmp_path / "chosen"), clips=None, ai=None,
        performance=None, model=None, reframe=None, min_seconds=None,
        max_seconds=None, language=None, no_variation=False,
        facecam_box=None, gameplay_box=None, campaign=None,
    )


def _links(tmp_path, *urls):
    f = tmp_path / "links.txt"
    f.write_text("\n".join(urls) + "\n", encoding="utf-8")
    return f


def test_batch_prepare_continues_past_a_bad_link(tmp_path, monkeypatch, capsys):
    links = _links(tmp_path, "https://example.com/bad", "https://example.com/good")

    def fake_probe(src):
        if "bad" in src:
            raise ClipperError("This video is private")
        return {"title": "Good Video", "source": src, "duration": 1.0}

    prepared = []

    def fake_prepare_one(src, a, cfg, out):
        prepared.append((src, out))
        return out

    monkeypatch.setattr("clipper.download.probe", fake_probe)
    monkeypatch.setattr(cli, "prepare_one", fake_prepare_one)

    assert cli.cmd_prepare(_args(tmp_path, links)) == 0
    assert prepared == [("https://example.com/good", tmp_path / "chosen" / "good-video")]
    assert "FAILED: https://example.com/bad" in capsys.readouterr().out


def test_run_honours_out_for_every_batch_source(tmp_path, monkeypatch):
    links = _links(tmp_path, "https://example.com/one", "https://example.com/two")

    def fake_probe(src):
        return {"title": f"Title {src.rsplit('/', 1)[-1]}", "source": src, "duration": 1.0}

    prepared = []

    def fake_prepare_one(src, a, cfg, out):
        prepared.append((src, out))
        return out

    monkeypatch.setattr("clipper.download.probe", fake_probe)
    monkeypatch.setattr(cli, "prepare_one", fake_prepare_one)
    monkeypatch.setattr(cli, "read_json", lambda *a, **k: {"segments": []})
    monkeypatch.setattr(cli, "write_json", lambda *a, **k: None)
    monkeypatch.setattr("clipper.select.pick_moments", lambda *a, **k: [])
    monkeypatch.setattr(cli, "_finish_render", lambda *a, **k: None)

    assert cli.cmd_run(_args(tmp_path, links)) == 0
    assert prepared == [
        ("https://example.com/one", tmp_path / "chosen" / "title-one"),
        ("https://example.com/two", tmp_path / "chosen" / "title-two"),
    ]
