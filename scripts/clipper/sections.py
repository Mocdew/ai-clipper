"""Audio-first downloads: fetch only the parts of the video that the clips use.

For long URL videos `prepare` downloads the audio only (download.py). When a command needs
pictures (render, frame), the needed time ranges are padded, merged and downloaded as
section files into <folder>/sections/, cached by URL + range + max_height. A VideoSource
maps video time onto those files. If a site can't download ranges, the full video is
downloaded once instead and everything carries on.
"""
from __future__ import annotations

import hashlib
import subprocess
import wave
from pathlib import Path

import numpy as np

from .util import ClipperError, _bin, log, media_info, read_json, write_json

PAD = 2.0            # seconds of video kept around each needed range
MERGE_GAP = 20.0     # ranges closer than this are downloaded as one section
AUTO_MINUTES = 20    # download: auto uses sections for videos longer than this
ALIGN_SR = 16000
INDEX = "sections.json"


# ------------------------------------------------------------------ planning
def download_mode(cfg: dict, seconds: float) -> str:
    """'full' or 'sections' for a URL video of this length (config `download`)."""
    want = str(cfg.get("download") or "auto").strip().lower()
    if want in ("full", "sections"):
        return want
    if want != "auto":
        raise ClipperError(f"download: {want!r} isn't valid. Use auto, full or sections.")
    return "sections" if seconds > AUTO_MINUTES * 60 else "full"


def moment_spans(moments: list[dict]) -> list[tuple[float, float]]:
    """Every [start, end] of video the moments use (each segment of a joined clip, and the
    cold open, which is normally inside the clip but may come from elsewhere)."""
    out = []
    for m in moments:
        spans = list(m.get("segments") or [[m["start"], m["end"]]]) + ([m["cold_open"]] if m.get("cold_open") else [])
        for a, b in spans:
            out.append((float(a), float(b)))
    return out


def merge_ranges(spans, pad: float = PAD, gap: float = MERGE_GAP, lo: float = 0.0,
                 hi: float | None = None) -> list[tuple[float, float]]:
    """Pad each span, clamp to [lo, hi], and merge spans that overlap or are within `gap`."""
    padded = []
    for a, b in spans:
        a, b = max(lo, float(a) - pad), float(b) + pad
        if hi is not None:
            b = min(hi, b)
        if b > a:
            padded.append((a, b))
    out: list[list[float]] = []
    for a, b in sorted(padded):
        if out and a - out[-1][1] <= gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(round(a, 3), round(b, 3)) for a, b in out]


def section_key(url: str, a: float, b: float, max_height: int) -> str:
    """Cache key of one section: the URL, the range in the source and the quality."""
    blob = f"{url}|{a:.3f}|{b:.3f}|{int(max_height)}"
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:12]


def human_duration(sec: float) -> str:
    """'45 s', '6 min', '2 h 14 min'."""
    sec = max(0, int(round(sec)))
    if sec < 60:
        return f"{sec} s"
    h, m = divmod(int(round(sec / 60)), 60)
    return f"{h} h {m} min" if h else f"{m} min"


# ------------------------------------------------------------------ mapping
class VideoSource:
    """Where to read video time t: one full file, or section files.

    parts: [{"file", "start", "end"}] in video time; a part's file starts at `start`.
    `loader` (deferred mode) downloads the parts the first time they are needed, so a
    render whose clips are all cached downloads nothing.
    """

    def __init__(self, parts: list[dict] | None = None, size: tuple[int, int] | None = None, loader=None):
        self._parts, self._size, self._loader = parts, size, loader

    @classmethod
    def full(cls, video: str, size: tuple[int, int] | None = None) -> "VideoSource":
        return cls([{"file": str(video), "start": -1e12, "end": 1e12}], size)

    @property
    def parts(self) -> list[dict]:
        if self._parts is None:
            self._parts, self._size = self._loader()
        return self._parts

    def size(self) -> tuple[int, int]:
        self.parts  # noqa: B018 - loads deferred sections
        w, h = self._size or (0, 0)
        return int(w or 1920), int(h or 1080)

    def locate(self, a: float, b: float) -> tuple[str, float]:
        """(file, offset) holding video time a..b; the time in that file is t - offset."""
        for p in self.parts:
            if p["start"] - 0.05 <= a and b <= p["end"] + 0.05:
                return p["file"], max(0.0, float(p["start"]))
        raise ClipperError(f"No downloaded video covers {a:.1f}-{b:.1f} s. Render again with --force, "
                           f"or set `download: full` in clipper.yaml.")


def video_source(folder: Path, meta: dict, cfg: dict, spans) -> VideoSource:
    """The video for these spans: the prepared file, or (deferred) sections fetched on first use."""
    video = meta.get("video")
    if video and Path(video).exists():
        return VideoSource.full(video, (meta.get("width"), meta.get("height")))
    if meta.get("video_mode") != "deferred":
        raise ClipperError(f"The source video {video} is missing. Run prepare again.")
    ranges = merge_ranges(spans, lo=float(meta["window"][0]), hi=float(meta["window"][1]))
    return VideoSource(loader=lambda: fetch_sections(folder, meta, cfg, ranges))


# ----------------------------------------------------------------- download
def fetch_sections(folder: Path, meta: dict, cfg: dict, ranges) -> tuple[list[dict], tuple[int, int]]:
    """Download (or reuse) a section per range. Falls back to the full video once."""
    if str(cfg.get("download") or "auto").strip().lower() == "full":
        return _full_fallback(folder, meta, cfg, "download is set to full")
    url = meta["source"]
    off = float(meta.get("source_offset") or 0.0)
    h = int(cfg.get("max_height") or 1080)
    sdir = folder / "sections"
    sdir.mkdir(parents=True, exist_ok=True)
    index = read_json(sdir / INDEX, {}) or {}
    parts, new_s, todo = [], 0.0, []
    for a, b in ranges:
        key = section_key(url, a + off, b + off, h)
        hit = index.get(key)
        if hit and (sdir / hit["file"]).exists():
            parts.append({"file": str(sdir / hit["file"]), "start": hit["start"], "end": hit["end"]})
        else:
            todo.append((key, a, b))
    if todo:
        total = sum(b - a for _, a, b in todo)
        log(f"Downloading {len(todo)} video section(s), {human_duration(total)} in all...")
    for i, (key, a, b) in enumerate(todo, 1):
        try:
            entry = _download_section(url, sdir, key, a, b, off, cfg)
        except ClipperError as e:
            why = str(e).splitlines()[-1][:200]
            return _full_fallback(folder, meta, cfg, f"section download failed ({why})")
        start = _aligned_start(sdir / entry["file"], meta, a)
        entry.update(start=start, end=round(start + entry["duration"], 3))
        index[key] = entry
        write_json(sdir / INDEX, index)
        parts.append({"file": str(sdir / entry["file"]), "start": entry["start"], "end": entry["end"]})
        new_s += entry["duration"]
        log.progress("sections", 100.0 * i / len(todo), f"{i}/{len(todo)}")
    if todo:
        full = float(meta["window"][1]) - float(meta["window"][0])
        log(f"Downloaded {human_duration(new_s)} of video instead of {human_duration(full)} "
            f"({len(todo)} new section(s), {len(ranges) - len(todo)} reused).")
    parts.sort(key=lambda p: p["start"])
    size = (meta.get("width"), meta.get("height"))
    if parts and not all(size):
        mi = media_info(Path(parts[0]["file"]))
        size = (mi.get("width"), mi.get("height"))
        meta.update(width=size[0], height=size[1])
        write_json(folder / "meta.json", meta)
    return parts, size


def _download_section(url: str, sdir: Path, key: str, a: float, b: float, off: float, cfg: dict) -> dict:
    """One range (video time a..b) -> sections/<key>.mp4, checked to really be that range."""
    from .download import video_format, ydl_fetch
    for old in sdir.glob(f"{key}.*"):
        old.unlink()
    ydl_fetch(url, str(sdir / f"{key}.%(ext)s"), video_format(cfg), [(a + off, b + off)], merge="mp4",
              label="sections")
    files = [p for p in sorted(sdir.glob(f"{key}.*")) if p.suffix not in (".part", ".ytdl", ".json")]
    if not files:
        raise ClipperError("yt-dlp didn't write the section file")
    mi = media_info(files[0])
    want, got = b - a, float(mi["duration"])
    # Some sites ignore ranges and send the whole video; a short file means the cut failed.
    if not mi.get("has_video") or got < want - max(2.0, 0.1 * want) or got > want + max(5.0, 0.1 * want):
        files[0].unlink()
        raise ClipperError(f"the section is {got:.0f} s long instead of {want:.0f} s")
    return {"file": files[0].name, "start": a, "end": round(a + got, 3), "duration": round(got, 3),
            "source_range": [round(a + off, 3), round(b + off, 3)]}


def _full_fallback(folder: Path, meta: dict, cfg: dict, why: str) -> tuple[list[dict], tuple[int, int]]:
    """Download the whole video once and switch the folder to it."""
    from .download import _download
    log(f"Video sections: {why}. Downloading the full video once instead.")
    a, b = meta["request"].get("start"), meta["request"].get("end")
    _download(meta["source"], folder, cfg, a, b)
    cands = [p for p in sorted(folder.glob("source.*")) if p.suffix not in (".part", ".ytdl", ".json")]
    out = folder / "source.mp4" if (folder / "source.mp4").exists() else (cands[0] if cands else None)
    if out is None:
        raise ClipperError("The full video download didn't produce a file.")
    mi = media_info(out)
    meta.update(video=str(out.resolve()), video_mode="full", width=mi.get("width"), height=mi.get("height"))
    write_json(folder / "meta.json", meta)
    size = (mi.get("width"), mi.get("height"))
    return VideoSource.full(meta["video"], size).parts, size


# ---------------------------------------------------------------- alignment
def best_lag(ref: np.ndarray, probe: np.ndarray) -> tuple[int, float, float]:
    """Where `probe` best matches inside `ref` (normalised cross-correlation).

    Returns (lag in samples, best score, best score at least 50 ms away from it). A second
    peak about as high as the best means the match is ambiguous (a steady tone, music).
    """
    m = len(probe)
    if m == 0 or len(ref) < m:
        return 0, 0.0, 0.0
    n = len(ref) + m
    nfft = 1 << (n - 1).bit_length()
    corr = np.fft.irfft(np.fft.rfft(ref, nfft) * np.conj(np.fft.rfft(probe, nfft)), nfft)[:len(ref) - m + 1]
    c2 = np.concatenate([[0.0], np.cumsum(ref.astype(np.float64) ** 2)])
    win = np.sqrt(np.maximum(c2[m:] - c2[:-m], 0.0))
    score = corr / (win * float(np.linalg.norm(probe)) + 1e-9)
    k = int(np.argmax(score))
    away = int(0.05 * ALIGN_SR)
    rest = np.concatenate([score[:max(0, k - away)], score[k + away + 1:]])
    return k, float(score[k]), float(rest.max()) if len(rest) else 0.0


def _wav_slice(path: Path, t0: float, t1: float) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        sr, n = w.getframerate(), w.getnframes()
        i0, i1 = max(0, int(t0 * sr)), min(n, int(t1 * sr))
        if i1 <= i0:
            return np.zeros(0, dtype=np.float32)
        w.setpos(i0)
        raw = w.readframes(i1 - i0)
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def _section_audio(path: Path, seconds: float) -> np.ndarray:
    cmd = [_bin("ffmpeg") or "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path), "-t", f"{seconds:.3f}",
           "-vn", "-ac", "1", "-ar", str(ALIGN_SR), "-f", "s16le", "-"]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0:
        return np.zeros(0, dtype=np.float32)
    return np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def _aligned_start(file: Path, meta: dict, a: float, search: float = 1.5, probe_s: float = 6.0) -> float:
    """Video time where the section file really starts.

    yt-dlp cuts at keyframes on some sites, so a section can start a little early. Its
    sound is matched against audio.wav (which covers the whole window) to find out.
    Keeps the requested start when the match is weak or ambiguous.
    """
    wav = file.parent.parent / "audio.wav"
    w0 = float(meta["window"][0])
    try:
        if not wav.exists():
            return a
        probe = _section_audio(file, probe_s)
        if len(probe) < ALIGN_SR or float(np.sqrt(np.mean(probe ** 2))) < 1e-3:
            return a
        lo = max(w0, a - search)
        ref = _wav_slice(wav, lo - w0, a + search + probe_s - w0)
        k, best, second = best_lag(ref, probe)
    except (OSError, wave.Error, ValueError):
        return a
    if best < 0.6 or second > best - 0.1:
        return a
    start = round(lo + k / ALIGN_SR, 3)
    if abs(start - a) >= 0.05:
        log(f"Video section at {a:.1f} s really starts at {start:.2f} s; times corrected.")
        return start
    return a


def needs_video_note(meta: dict) -> str | None:
    """Why a video-only step can't run yet (None when the video is on disk)."""
    if meta.get("video_mode") == "deferred" and not (meta.get("video") and Path(meta["video"]).exists()):
        return "video not downloaded yet (audio-first download); it is fetched at render time"
    return None

