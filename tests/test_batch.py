#!/usr/bin/env python3
"""Regression tests for issue #20: batch mode keeps going and honours --out.

    python3 tests/test_batch.py
"""
from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from clipper import cli, diarize, download  # noqa: E402
from clipper import select as select_mod  # noqa: E402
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


class BatchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp_path = Path(tmp.name)

    def patch(self, obj, name, value):
        old = getattr(obj, name)
        setattr(obj, name, value)
        self.addCleanup(setattr, obj, name, old)

    def test_batch_prepare_continues_past_a_bad_link(self):
        links = _links(self.tmp_path, "https://example.com/bad", "https://example.com/good")

        def fake_probe(src):
            if "bad" in src:
                raise ClipperError("This video is private")
            return {"title": "Good Video", "source": src, "duration": 1.0}

        prepared = []

        def fake_prepare_one(src, a, cfg, out):
            prepared.append((src, out))
            return out

        self.patch(download, "probe", fake_probe)
        self.patch(cli, "prepare_one", fake_prepare_one)

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.cmd_prepare(_args(self.tmp_path, links)), 0)
        self.assertEqual(prepared, [("https://example.com/good", self.tmp_path / "chosen" / "good-video")])
        self.assertIn("FAILED: https://example.com/bad", out.getvalue())

    def test_run_honours_out_for_every_batch_source(self):
        links = _links(self.tmp_path, "https://example.com/one", "https://example.com/two")

        def fake_probe(src):
            return {"title": f"Title {src.rsplit('/', 1)[-1]}", "source": src, "duration": 1.0}

        prepared = []

        def fake_prepare_one(src, a, cfg, out):
            prepared.append((src, out))
            return out

        self.patch(download, "probe", fake_probe)
        self.patch(cli, "prepare_one", fake_prepare_one)
        self.patch(cli, "read_json", lambda *a, **k: {"segments": []})
        self.patch(diarize, "load_transcript", lambda *a, **k: {"segments": []})
        self.patch(cli, "write_json", lambda *a, **k: None)
        self.patch(select_mod, "pick_moments", lambda *a, **k: [])
        self.patch(cli, "_finish_render", lambda *a, **k: None)

        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.cmd_run(_args(self.tmp_path, links)), 0)
        self.assertEqual(prepared, [
            ("https://example.com/one", self.tmp_path / "chosen" / "title-one"),
            ("https://example.com/two", self.tmp_path / "chosen" / "title-two"),
        ])


if __name__ == "__main__":
    unittest.main(verbosity=2)
