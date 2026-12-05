#!/usr/bin/env python3
"""post_queue.csv must not contain cells that spreadsheets read as formulas (#22).

    python3 tests/test_post_queue_csv.py
"""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper.outputs import _csv_safe, write_outputs  # noqa: E402


def _clip(caption: str) -> dict:
    return {"file": "clips/01_test.mp4", "title": "Test", "captions": [caption],
            "score": 9, "start": 0.0, "end": 10.0}


class PostQueueCsvTest(unittest.TestCase):
    def test_csv_safe_prefixes_formula_starts(self):
        for bad in ("=1+1", "+1", "-1", "@acmepod #acme", "\tx", "\rx"):
            self.assertEqual(_csv_safe(bad), "'" + bad)
        for ok in ("hello", "#acme @acmepod", "2026-12-03 10:00", "", 5):
            self.assertEqual(_csv_safe(ok), ok)

    def test_post_queue_escapes_mentions_and_captions(self):
        cfg = {"campaign": {"required_mentions": ["@acmepod"], "required_hashtags": ["#acme"]},
               "schedule": {"platforms": ["tiktok"]}}
        clip = _clip('=HYPERLINK("http://evil","x")')
        with tempfile.TemporaryDirectory() as d:
            tmp_path = Path(d)
            write_outputs(tmp_path, {"title": "t"}, [clip], cfg, [])

            with open(tmp_path / "post_queue.csv", encoding="utf-8-sig", newline="") as f:
                row = next(csv.DictReader(f))
            self.assertTrue(row["mentions_hashtags"].startswith("'@acmepod"))
            self.assertEqual(row["caption"], "'" + clip["captions"][0])

            # Only the CSV is escaped; the other outputs keep the original text.
            data = json.loads((tmp_path / "clips.json").read_text(encoding="utf-8"))
            self.assertTrue(data["clips"][0]["posts"][0]["tags"].startswith("@acmepod"))
            self.assertTrue(data["clips"][0]["posts"][0]["caption"].startswith("=HYPERLINK"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
