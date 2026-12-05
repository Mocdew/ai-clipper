"""Regression tests for issues #19 and #23. Run: python3 -m pytest tests/test_regressions.py

Needs ffmpeg/ffprobe on PATH (or via scripts/setup_env.py) and opencv-python-headless.
"""
import json
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

cv2 = pytest.importorskip("cv2")

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg/ffprobe not on PATH")


def _tiny_video(path: Path) -> Path:
    subprocess.run(
        [FFMPEG, "-y", "-f", "lavfi", "-i", "testsrc=duration=1:size=64x64:rate=5",
         "-pix_fmt", "yuv420p", str(path)],
        check=True, capture_output=True,
    )
    return path


@needs_ffmpeg
def test_ffprobe_reads_dash_prefixed_filename(tmp_path, monkeypatch):
    """Local files starting with '-' must not be parsed as ffprobe options (#23)."""
    _tiny_video(tmp_path / "-intro.mp4")
    monkeypatch.chdir(tmp_path)
    from clipper import util

    info = util.media_info(Path("-intro.mp4"))
    assert info["has_video"]
    assert info["duration"] > 0


@needs_ffmpeg
def test_frame_save_failure_is_not_reported_as_success(tmp_path):
    """cmd_frame must fail loudly when the frame image cannot be saved (#19)."""
    from clipper import cli
    from clipper.util import ClipperError

    folder = tmp_path / "clip"
    folder.mkdir()
    video = _tiny_video(tmp_path / "in.mp4")
    (folder / "meta.json").write_text(
        json.dumps({"video": str(video), "window": [0.0, 1.0]}), encoding="utf-8"
    )
    args = types.SimpleNamespace(folder=str(folder), at=None)
    folder.chmod(0o555)
    try:
        with pytest.raises(ClipperError, match="Couldn't save the frame image"):
            cli.cmd_frame(args)
    finally:
        folder.chmod(0o755)
    assert not (folder / "frame_grid.jpg").exists()


def test_face_track_logs_when_video_cannot_be_opened(tmp_path, capsys, monkeypatch):
    """face_track must say when the capture can't open instead of silently returning 0% (#19)."""
    # Reach the capture-open path even on OpenCV builds without a Haar detector.
    if not hasattr(cv2, "CascadeClassifier"):
        monkeypatch.setattr(cv2, "CascadeClassifier", lambda *a, **k: None, raising=False)
    if not hasattr(cv2, "data"):
        monkeypatch.setattr(cv2, "data", types.SimpleNamespace(haarcascades=""), raising=False)
    from clipper import render

    result = render.face_track(str(tmp_path / "missing.mp4"), 0.0, 1.0, 640, 360, {})
    assert result == {"ratio": 0.0, "xs": []}
    out = capsys.readouterr().out
    assert "Couldn't open the video file" in out
