"""Regression tests for issues #11 and #21. Run: python3 -m pytest tests/test_regressions.py"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def test_parse_time_accepts_units_and_rejects_garbage():
    """Bad --start/--end values get a clear error, not a traceback (#21)."""
    from clipper.util import ClipperError, parse_time

    assert parse_time("1m30s") == 90
    assert parse_time("1h2m3s") == 3723
    assert parse_time("90s") == 90
    assert parse_time("1:30") == 90
    assert parse_time("3723") == 3723
    assert parse_time(None) is None
    with pytest.raises(ClipperError, match="as a time"):
        parse_time("soon")


def test_box_flags_require_four_fractions():
    """A short or non-numeric --facecam-box fails up front with an example (#21)."""
    from clipper.cli import _parse_box
    from clipper.util import ClipperError

    assert _parse_box("0.7,0.02,0.28,0.3", "--facecam-box") == [0.7, 0.02, 0.28, 0.3]
    with pytest.raises(ClipperError, match="4 fractions"):
        _parse_box("0.7,0.02,0.28", "--facecam-box")
    with pytest.raises(ClipperError, match="4 fractions"):
        _parse_box("a,b,c,d", "--facecam-box")
    with pytest.raises(ClipperError, match="4 fractions"):
        _parse_box("0.7,0.02,0.28,1.5", "--facecam-box")


def test_non_latin_titles_get_distinct_output_dirs():
    """Titles that slug to 'video' must not share one folder (#11)."""
    from clipper.download import out_dir_name

    russian = {"title": "Русский подкаст", "id": "abc123", "source": "https://example.com/r"}
    japanese = {"title": "日本語のポッドキャスト", "id": "def456", "source": "https://example.com/j"}
    assert out_dir_name(russian) == "video-abc123"
    assert out_dir_name(japanese) == "video-def456"
    assert out_dir_name({"title": "English title", "id": "x", "source": "s"}) == "english-title"
    # No id either: distinct sources still get distinct folders.
    a = out_dir_name({"title": "العربية", "source": "https://example.com/a"})
    b = out_dir_name({"title": "العربية", "source": "https://example.com/b"})
    assert a != b and a.startswith("video-") and b.startswith("video-")
