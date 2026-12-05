"""post_queue.csv must not contain cells that spreadsheets read as formulas (#22).

Run: python3 -m pytest tests/test_post_queue_csv.py
"""
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from clipper.outputs import _csv_safe, write_outputs


def _clip(caption: str) -> dict:
    return {"file": "clips/01_test.mp4", "title": "Test", "captions": [caption],
            "score": 9, "start": 0.0, "end": 10.0}


def test_csv_safe_prefixes_formula_starts():
    for bad in ("=1+1", "+1", "-1", "@acmepod #acme", "\tx", "\rx"):
        assert _csv_safe(bad) == "'" + bad
    for ok in ("hello", "#acme @acmepod", "2026-12-03 10:00", "", 5):
        assert _csv_safe(ok) == ok


def test_post_queue_escapes_mentions_and_captions(tmp_path):
    cfg = {"campaign": {"required_mentions": ["@acmepod"], "required_hashtags": ["#acme"]},
           "schedule": {"platforms": ["tiktok"]}}
    clip = _clip('=HYPERLINK("http://evil","x")')
    write_outputs(tmp_path, {"title": "t"}, [clip], cfg, [])

    with open(tmp_path / "post_queue.csv", encoding="utf-8-sig", newline="") as f:
        row = next(csv.DictReader(f))
    assert row["mentions_hashtags"].startswith("'@acmepod")
    assert row["caption"] == "'" + clip["captions"][0]

    # Only the CSV is escaped; the other outputs keep the original text.
    data = json.loads((tmp_path / "clips.json").read_text(encoding="utf-8"))
    assert data["clips"][0]["posts"][0]["tags"].startswith("@acmepod")
    assert data["clips"][0]["posts"][0]["caption"].startswith("=HYPERLINK")
