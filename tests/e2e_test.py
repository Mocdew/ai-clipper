#!/usr/bin/env python3
"""End-to-end test for Clipsmith. Not part of the plugin runtime.

    python3 tests/e2e_test.py [--keep] [--lite] [--workdir "/tmp/clipper test"]

Creates a 3-minute synthetic video (test pattern + tone with a loud section), a fake
transcript.json with word timestamps, then runs prepare -> transcript -> render for all
three reframe modes, heuristic mode, batch mode, the LLM JSON parser, the
selection benchmark on its synthetic cases, tighter/joined clips, and the 4:5 / 1:1
sizes, .srt files, --no-burn, the review editor (local server API + re-render) and
audio-first downloads (fake yt-dlp).
The work folder name contains spaces on purpose.
"""
from __future__ import annotations

import argparse
import csv
import datetime as _dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "clipper_cli.py"
sys.path.insert(0, str(ROOT / "scripts"))
import setup_env  # noqa: E402

FF = setup_env.ffmpeg_bin("ffmpeg")
FP = setup_env.ffmpeg_bin("ffprobe")
PY = sys.executable

# The fake transcript is shared with the benchmark's synthetic cases.
from clipper.bench import synthetic_transcript as fake_transcript  # noqa: E402

failures: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(("  PASS " if cond else "  FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def run(args: list[str], cwd: Path, expect_ok: bool = True, env=None) -> subprocess.CompletedProcess:
    print("  $ clipper_cli.py " + " ".join(args), flush=True)
    # The CLI prints UTF-8 (emoji marks); decode it as such, not with the Windows code page.
    p = subprocess.run([PY, str(CLI)] + args, cwd=str(cwd), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env)
    if expect_ok and p.returncode != 0:
        print(p.stdout[-2000:])
        print(p.stderr[-2000:])
        failures.append(f"command failed: {' '.join(args)}")
    return p


def make_video(path: Path, seconds: int = 180, size: str = "1920x1080", color: str | None = None) -> None:
    src = f"testsrc2=size={size}:rate=30:duration={seconds}" if not color else \
        f"color=c={color}:size={size}:rate=30:duration={seconds}"
    # Tone is quiet except 60-70 s (loud), so loudness peaks are marked there.
    subprocess.run([FF, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", src,
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
                    "-filter:a", "volume='if(between(t,60,70),1.0,0.08)':eval=frame",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-shortest", str(path)], check=True)


def probe(path: Path) -> dict:
    out = subprocess.run([FP, "-v", "error", "-print_format", "json", "-show_streams", "-show_format",
                          str(path)], capture_output=True, text=True)
    return json.loads(out.stdout)


def check_clip(path: Path, label: str, size: tuple[int, int] = (1080, 1920)) -> None:
    check(path.exists() and path.stat().st_size > 10000, f"{label}: {path.name} exists")
    if not path.exists():
        return
    info = probe(path)
    v = [s for s in info["streams"] if s["codec_type"] == "video"]
    a = [s for s in info["streams"] if s["codec_type"] == "audio"]
    check(bool(v) and (v[0]["width"], v[0]["height"]) == size, f"{label}: {size[0]}x{size[1]}"
          + ("" if not v or (v[0]["width"], v[0]["height"]) == size else f" (got {v[0]['width']}x{v[0]['height']})"))
    srt = path.with_suffix(".srt")
    check(srt.exists() and "-->" in srt.read_text(encoding="utf-8"), f"{label}: {srt.name} written next to the clip")
    check(bool(a), f"{label}: has audio")
    fr = v[0].get("r_frame_rate", "0/1") if v else "0/1"
    n, d = fr.split("/")
    check(abs(float(n) / float(d) - 30) < 0.1, f"{label}: 30 fps ({fr})")


class _HTMLCheck(HTMLParser):
    def __init__(self):
        super().__init__()
        self.videos = 0
        self.json_ok = False
        self._in_data = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "script" and a.get("id") == "data":
            self._in_data = True

    def handle_data(self, data):
        if self._in_data:
            try:
                d = json.loads(data)
                self.json_ok = True
                self.videos = len(d["clips"])
            except ValueError:
                pass
            self._in_data = False


def check_outputs(folder: Path, n: int, label: str, size: tuple[int, int] = (1080, 1920)) -> list[dict]:
    clips = sorted((folder / "clips").glob("*.mp4"))
    check(len(clips) == n, f"{label}: {n} clips rendered (got {len(clips)})")
    srts = sorted((folder / "clips").glob("*.srt"))
    check(len(srts) == n, f"{label}: one .srt per clip, no stale ones (got {len(srts)})")
    for c in clips:
        check_clip(c, label, size)
    with open(folder / "post_queue.csv", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    check(len(rows) == n * 3, f"{label}: post_queue.csv has {n}x3 rows (got {len(rows)})")
    check(all(r["file"] and r["caption"] and r["suggested_post_time"] for r in rows), f"{label}: csv rows filled")
    for r in rows:
        check((folder / r["file"]).exists(), f"{label}: csv file path resolves ({r['file']})")
        break
    caps = [r["caption"] + r["mentions_hashtags"] for r in rows]
    check(len(set(caps)) == len(caps), f"{label}: no two posts read the same")
    hp = _HTMLCheck()
    hp.feed((folder / "review.html").read_text(encoding="utf-8"))
    check(hp.json_ok and hp.videos == n, f"{label}: review.html data valid with {n} clips")
    check((folder / "captions.txt").exists() and (folder / "run_log.txt").exists(), f"{label}: captions.txt + run_log.txt")
    return json.loads((folder / "clips.json").read_text(encoding="utf-8"))["clips"]


def frame(video: Path, t: float, out: Path) -> None:
    subprocess.run([FF, "-hide_banner", "-loglevel", "error", "-y", "-ss", str(t), "-i", str(video),
                    "-frames:v", "1", "-vf", "scale=360:640", str(out)], check=True)


# A stand-in for yt-dlp (step 22): "downloads" by cutting the local test video with ffmpeg,
# and logs each call, so the audio-first path runs end to end without the network.
FAKE_YTDLP = """
import json, os, subprocess

from . import utils  # noqa: F401


class YoutubeDL:
    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download=False):
        return {"title": "Fake Long Talk", "duration": float(os.environ["FAKE_YTDLP_DURATION"]),
                "id": "fake", "uploader": "tester"}

    def download(self, urls):
        rng = getattr(self.opts.get("download_ranges"), "ranges", None)
        audio = self.opts["format"].startswith("ba")
        with open(os.environ["FAKE_YTDLP_LOG"], "a", encoding="utf-8") as f:
            f.write(json.dumps({"audio": audio, "ranges": rng,
                                "keyframes": bool(self.opts.get("force_keyframes_at_cuts"))}) + "\\n")
        if rng and not audio and os.environ.get("FAKE_YTDLP_NO_RANGES"):
            raise RuntimeError("ERROR: this site doesn't support downloading sections")
        a, b = rng[0] if rng else (0.0, float("inf"))
        out = self.opts["outtmpl"] % {"ext": "m4a" if audio else "mp4"}
        cmd = [os.environ["FAKE_YTDLP_FFMPEG"], "-hide_banner", "-loglevel", "error", "-y",
               "-ss", f"{a:.3f}", "-i", os.environ["FAKE_YTDLP_FILE"]]
        if b != float("inf"):
            cmd += ["-t", f"{b - a:.3f}"]
        cmd += (["-vn", "-c:a", "aac"] if audio else
                ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac"])
        subprocess.run(cmd + [out], check=True)
"""
FAKE_YTDLP_UTILS = """
class _Ranges:
    def __init__(self, ranges):
        self.ranges = [tuple(r) for r in ranges]

    def __call__(self, info, ydl):
        for a, b in self.ranges:
            yield {"start_time": a, "end_time": b}


def download_range_func(chapters, ranges):
    return _Ranges(ranges)
"""


def fake_ytdlp_env(base: Path, video: Path, log_file: Path, **extra) -> dict:
    pkg = base / "fake yt-dlp" / "yt_dlp"
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / "__init__.py").write_text(FAKE_YTDLP, encoding="utf-8")
    (pkg / "utils.py").write_text(FAKE_YTDLP_UTILS, encoding="utf-8")
    env = dict(os.environ)
    env.update({"PYTHONPATH": str(pkg.parent), "FAKE_YTDLP_FILE": str(video), "FAKE_YTDLP_LOG": str(log_file),
                "FAKE_YTDLP_FFMPEG": FF, "FAKE_YTDLP_DURATION": str(float(probe(video)["format"]["duration"]))})
    env.update(extra)
    return env


def ytdlp_calls(log_file: Path) -> list[dict]:
    if not log_file.exists():
        return []
    return [json.loads(ln) for ln in log_file.read_text(encoding="utf-8").splitlines() if ln.strip()]


def psnr(a: Path, b: Path) -> float:
    """Average PSNR between two clips (inf when identical); misaligned frames score low."""
    p = subprocess.run([FF, "-hide_banner", "-i", str(a), "-i", str(b), "-lavfi", "[0:v][1:v]psnr", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    import re
    m = re.search(r"average:(inf|[\d.]+)", p.stderr)
    return float(m.group(1)) if m else 0.0


def review_step(base: Path, folder: Path, yaml_path: Path, yaml_before: str) -> None:
    """The review editor: start the local server, edit a clip through its API, re-render it."""
    print("\n[21] review editor (local server: edit a clip, re-render; cold open, loop, headline, 4:5 kept)")
    mpath = folder / "moments_review.json"
    mpath.write_text(json.dumps([
        {"start": 10.0, "end": 41.0, "cold_open": [24.0, 28.5], "title": "Cold open", "score": 9,
         "captions": ["a", "b", "c"]},
        {"start": 100.0, "end": 125.0, "title": "Tight one", "score": 8, "headline": "Nudge me",
         "captions": ["d", "e", "f"]},
        {"start": 128.0, "end": 165.0, "segments": [[128.0, 140.0], [150.0, 165.0]], "loop": True,
         "title": "Joined loop", "score": 7, "captions": ["g", "h", "i"]},
    ]), encoding="utf-8")
    yaml_path.write_text(yaml_before + "cold_open: auto\nloop_endings: auto\n", encoding="utf-8")
    try:
        run(["render", str(folder), "--moments", str(mpath), "--reframe", "blur", "--aspect", "4:5",
             "--headline", "on", "--campaign", "acme"], base)
        _review_server_checks(base, folder)
    finally:
        yaml_path.write_text(yaml_before, encoding="utf-8")


def _review_server_checks(base: Path, folder: Path) -> None:
    import os
    import re
    import time
    import urllib.error
    import urllib.request
    before = json.loads((folder / "clips.json").read_text(encoding="utf-8"))["clips"]
    check(len(before) == 3 and any(c.get("cold_open") for c in before), "review: 3 clips rendered, one with a cold open")
    log_path = base / "review server.log"
    with open(log_path, "w", encoding="utf-8") as out:
        proc = subprocess.Popen([PY, str(CLI), "review", str(folder), "--port", "0", "--no-open"], cwd=str(base),
                                stdout=out, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    try:
        url, text = None, ""
        for _ in range(300):
            text = log_path.read_text(encoding="utf-8", errors="replace")
            found = re.search(r"REVIEW_URL: (\S+)", text)
            if found or proc.poll() is not None:
                url = found.group(1) if found else None
                break
            time.sleep(0.2)
        check(bool(url) and url.startswith("http://127.0.0.1:"), f"review server listens on 127.0.0.1 ({url})")
        if not url:
            print(text[-2000:])
            return

        def call(path, body=None, base_url=url):
            data = json.dumps(body).encode("utf-8") if body is not None else None
            req = urllib.request.Request(base_url + path, data=data,
                                         headers={"Content-Type": "application/json"} if data else {})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    raw = r.read()
                    return r.status, (json.loads(raw) if path.startswith("api/") else raw.decode("utf-8"))
            except urllib.error.HTTPError as e:
                return e.code, None

        st, page = call("")
        check(st == 200 and 'src="editor.js"' in (page or ""), "review page served with the editor")
        root = url.rsplit("/", 2)[0] + "/"
        check(call("api/clips", base_url=root)[0] == 404, "request without the token is refused")
        st, d = call("api/clips")
        clips = (d or {}).get("clips") or []
        check(st == 200 and len(clips) == len(before), f"api/clips lists {len(clips)} clips")
        if not clips:
            return
        i = next((k for k, c in enumerate(clips) if c["title"] == "Tight one"), 0)
        new_end = round(clips[i]["end"] - 5, 2)
        st, r = call(f"api/moment/{i}", {"end": new_end, "approved": True})
        check(st == 200 and "times" in (r or {}).get("changed", []), "moment edit saved")
        check((folder / "moments.prev.json").exists() and (folder / "edits.jsonl").exists(),
              "moments.prev.json + edits.jsonl written")
        prof = Path(os.environ["AI_CLIPPER_PROFILE_DIR"])
        last = json.loads((folder / "edits.jsonl").read_text(encoding="utf-8").splitlines()[-1])
        check(last.get("v") == 2 and last.get("features", {}).get("first_line") and
              "signals" in last.get("features", {}), "edit event has the clip features (incl. signals)")
        check((prof / "edits.jsonl").exists() and (prof / "preferences.json").exists(),
              "taste profile updated in the (isolated) data folder")
        st, _ = call("api/render", {})
        check(st == 202, "re-render started")
        status = {}
        for _ in range(600):
            st, status = call("api/status")
            if status and not status.get("running"):
                break
            time.sleep(0.5)
        check(bool(status) and status.get("done") and not status.get("error"), f"re-render finished ({status})")
        after = json.loads((folder / "clips.json").read_text(encoding="utf-8"))["clips"]
        d1 = float(probe(folder / after[i]["file"])["format"]["duration"])
        check(d1 < before[i]["duration"] - 3 and abs(d1 - after[i]["duration"]) <= 0.15,
              f"edited clip is shorter: {before[i]['duration']:.2f}s -> {d1:.2f}s (clips.json {after[i]['duration']})")
        check(after[i].get("approved") is True and after[i].get("keep_times") is True,
              "approval and exact times carried into clips.json")
        check(after[i].get("headline") == "Nudge me", "headline kept through the review re-render")
        check(all(c.get("width") == 1080 and c.get("height") == 1350 for c in after),
              "re-render kept the 4:5 size from the last render (render_args.json)")
        co_b = next((c for c in before if c.get("cold_open")), {})
        co_a = next((c for c in after if c.get("title") == co_b.get("title")), {})
        check(bool(co_b) and co_a.get("cold_open") == co_b.get("cold_open"), "cold open kept unchanged")
        lp_b = next((c for c in before if c.get("title") == "Joined loop"), {})
        lp_a = next((c for c in after if c.get("title") == "Joined loop"), {})
        check(lp_a.get("loop") == lp_b.get("loop") and lp_a.get("segments") == lp_b.get("segments"),
              "joined loop clip kept unchanged")
        text = log_path.read_text(encoding="utf-8", errors="replace")
        check(text.count("Rendering ") == 1 and text.count("same settings (cached)") == len(after) - 1,
              "only the edited clip was rendered again; the others came from the cache")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
    p = run(["profile", "--show"], base)
    check("Reviewed clips: 1 (approved 1, rejected 0)" in p.stdout, "profile --show summarises the review edit")
    p = run(["profile", "--reset"], base)
    check("Deleted your taste profile" in p.stdout and not Path(os.environ["AI_CLIPPER_PROFILE_DIR"]).exists(),
          "profile --reset deletes the profile")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--workdir")
    ap.add_argument("--lite", action="store_true", help="run everything with performance: lite")
    a = ap.parse_args()
    base = Path(a.workdir) if a.workdir else Path(tempfile.mkdtemp()) / "clipper test (spaces) dir"
    if base.exists():
        shutil.rmtree(base)
    base.mkdir(parents=True)
    print(f"Work dir: {base}")
    # The taste profile (learned from review edits) goes here, never into the real one.
    os.environ["AI_CLIPPER_PROFILE_DIR"] = str(base / "taste profile")
    if a.lite:
        (base / "clipper.yaml").write_text("performance: lite\n", encoding="utf-8")

    print("\n[1] check")
    p = run(["check"], base, expect_ok=False)
    print(p.stdout)
    check("STATUS: READY" in p.stdout, "dependency check is READY")

    print("\n[2] synthetic video + fake transcript")
    vid = base / "my test video.mp4"
    make_video(vid)
    folder = base / "clips-output" / "test-video"
    folder.mkdir(parents=True)
    (folder / "transcript.json").write_text(json.dumps(fake_transcript()), encoding="utf-8")

    print("\n[3] prepare (local file, cached transcript)")
    # --model tiny matches the seeded transcript, so the cache is used (no Whisper on test tones).
    p = run(["prepare", str(vid), "--out", str(folder), "--model", "tiny"], base)
    check("READY:" in p.stdout, "prepare finished")
    loud = json.loads((folder / "loudness.json").read_text())
    check(any(60 <= x < 70 for x in loud["peaks"]) and not any(x < 55 for x in loud["peaks"]),
          f"loudness peaks marked in 60-70 s ({len(loud['peaks'])} peaks)")
    sig = json.loads((folder / "signals.json").read_text(encoding="utf-8")) if (folder / "signals.json").exists() else {}
    check({"version", "hop", "start", "seconds", "series", "events", "skipped"} <= set(sig),
          f"signals.json written with the expected keys ({sorted(sig)})")
    series = sig.get("series") or {}
    base_series = {"speech_rate", "speech_rate_z", "pitch_z", "pitch_range", "energy_z"}
    check(base_series <= set(series) and all(len(series[k]) == sig.get("seconds") for k in base_series),
          f"signals: cheap series, one value per second ({sorted(series)})")
    check(all(isinstance(e.get("t"), (int, float)) and e.get("type") and 0 <= e.get("conf", -1) <= 1
              for e in sig.get("events", [])), "signals: events have t/type/conf")
    check("scene_cuts" not in sig.get("skipped", {}), f"signals: scene cuts ran ({sig.get('skipped')})")
    pr = series.get("pitch_range") or [0]
    check(max(pr[5:55]) < 1.0, "signals: the steady 440 Hz test tone has a flat pitch")
    if a.lite:
        check({"audio_events", "motion"} <= set(sig.get("skipped", {})), "signals: lite skips audio events and motion")
    else:
        check("motion" in series and ("laughter" in series or "audio_events" in sig.get("skipped", {})),
              "signals: motion + audio events (or a logged skip) in normal mode")
    p = run(["prepare", str(vid), "--out", str(folder), "--model", "tiny"], base)
    check("PROGRESS signals 100.0% cached" in p.stdout, "signals cached on the second prepare")
    if a.lite:
        check(not (folder / "speakers.json").exists() and "turn_rate" in sig.get("skipped", {}),
              "diarization off in lite mode (no speakers.json, no turn_rate)")

    print("\n[3b] speaker diarization forced on (own folder; the test tone is not a real voice)")
    # Runs the real model path (download, features, ONNX, clustering) even in lite mode. The tone
    # has no voices to tell apart, so this checks the plumbing and formats, not the accuracy
    # (tests/test_diarize.py covers the clustering logic).
    sdir = base / "speakers run"
    sdir.mkdir()
    (sdir / "clipper.yaml").write_text((base / "clipper.yaml").read_text(encoding="utf-8")
                                       if (base / "clipper.yaml").exists() else "", encoding="utf-8")
    with open(sdir / "clipper.yaml", "a", encoding="utf-8") as fh:
        fh.write("diarization: on\n")
    sfold = sdir / "clips-output" / "test-video"
    sfold.mkdir(parents=True)
    (sfold / "transcript.json").write_text(json.dumps(fake_transcript()), encoding="utf-8")
    p = run(["prepare", str(vid), "--out", str(sfold), "--model", "tiny"], sdir)
    spk = json.loads((sfold / "speakers.json").read_text(encoding="utf-8")) if (sfold / "speakers.json").exists() else None
    n_words = sum(len(s_["words"]) for s_ in fake_transcript()["segments"])
    if spk is None:
        check("Speakers: skipped" in p.stdout, "diarization ran, or logged a one-line skip (no network?)")
    else:
        check(spk.get("count", 0) >= 1 and len(spk.get("words", [])) == n_words,
              f"speakers.json: {spk.get('count')} speaker(s), one label per word")
        check(all({"start", "end", "speaker"} <= set(t_) for t_ in spk["turns"]), "speakers.json turns have start/end/speaker")
        ssig = json.loads((sfold / "signals.json").read_text(encoding="utf-8"))
        check(len(ssig["series"].get("turn_rate", [])) == ssig["seconds"], "signals.json has a turn_rate series")
        p = run(["transcript", str(sfold), "--minutes", "1"], sdir)
        check("# Speakers (" in p.stdout and "] S1: " in p.stdout, "transcript labels the speakers")
        raw = json.loads((sfold / "transcript.json").read_text(encoding="utf-8"))
        check("speaker" not in raw["segments"][0]["words"][0], "transcript.json itself is unchanged")
        p = run(["prepare", str(vid), "--out", str(sfold), "--model", "tiny"], sdir)
        check("PROGRESS speakers 100.0% cached" in p.stdout, "speakers cached on the second prepare")

    print("\n[4] transcript")
    p = run(["transcript", str(folder), "--rules", "--minutes", "1"], base)
    check("=== CHUNK 1/" in p.stdout and "LOUD" in p.stdout and "SELECTION RULES" in p.stdout,
          "chunked transcript with LOUD markers and rules")
    p2 = run(["transcript", str(folder), "--chunk", "2", "--minutes", "1"], base)
    check("=== CHUNK 2/" in p2.stdout and "CHUNK 1/" not in p2.stdout, "single chunk printing")

    print("\n[4b] candidate shortlist")
    p = run(["candidates", str(folder), "--k", "8", "--rules"], base)
    cj = json.loads((folder / "candidates.json").read_text(encoding="utf-8"))
    cl = cj.get("candidates") or []
    check(1 <= len(cl) <= 8 and [c["id"] for c in cl] == list(range(1, len(cl) + 1)),
          f"candidates.json has {len(cl)} numbered candidates (k=8)")
    check(all(20 - 0.01 <= c["duration"] <= 60 + 0.01 and c["sentences"] for c in cl), "candidates within 20-60 s")
    check("#1  [" in p.stdout and "CONTEXT before:" in p.stdout and "SELECTION RULES" in p.stdout,
          "candidates print ids, context and rules")
    check(cj.get("topic_method") in ("tfidf", "minilm") and (folder / "topics.json").exists(),
          f"topic shifts computed ({cj.get('topic_method')})")

    moments = [
        {"start": 62.4, "end": 95.0, "title": "We made a million", "score": 9, "reason": "loud + money story",
         "captions": ["They made a MILLION in a week", "\"Then we lost it all\"", "Would you risk it?"]},
        {"start": 10.0, "end": 41.0, "title": "Fired on day one", "score": 8, "reason": "story hook",
         "captions": ["Fired before lunch 😭", "\"You're fired\" on day ONE", "What would you do?"]},
        {"start": 30.0, "end": 55.0, "title": "Overlapping pick", "score": 3, "reason": "should be dropped",
         "captions": ["x", "y", "z"]},
        {"start": "2:10", "end": "2:58", "title": "Worst decision", "score": 7, "reason": "emotional",
         "captions": ["Worst decision of his life", "He lied to his family", "Would you do the same?"]},
    ]
    mpath = folder / "moments.json"
    mpath.write_text(json.dumps(moments), encoding="utf-8")

    print("\n[5] render: face mode (test pattern has no face -> blur fallback)")
    p = run(["render", str(folder), "--moments", str(mpath), "--reframe", "face"], base)
    check("overlaps" in (p.stdout + (folder / "run_log.txt").read_text()), "overlap warning logged")
    clips = check_outputs(folder, 3, "face")
    check(all(c["reframe"] == "blur" for c in clips), "face mode fell back to blur when no faces")
    check(all(20 <= c["duration"] <= 60 for c in clips), "all clip lengths within 20-60 s")
    first = clips[0]
    words = [w for s in fake_transcript()["segments"] for w in s["words"]]
    starts = [w["start"] for w in words]
    check(any(abs(first["start"] + 0.3 - s) < 0.05 for s in starts) or any(
        abs(first["start"] - (w["end"] + 0.02)) < 0.05 for w in words), "start snapped to a word boundary")

    # caption timing: a frame during a word should have caption pixels; compare to a gap frame.
    cfile = folder / first["file"]
    shots = base / "frames"
    shots.mkdir()
    in_word = next(w for w in words if w["start"] > first["start"] + 2)
    t_word = (in_word["start"] + in_word["end"]) / 2 - first["start"]
    frame(cfile, t_word, shots / "face_with_caption.png")
    frame(cfile, 0.05, shots / "face_start.png")
    print(f"  frames saved in {shots} (word '{in_word['word']}' at clip time {t_word:.2f}s)")

    print("\n[6] render: blur mode")
    p = run(["render", str(folder), "--moments", str(mpath), "--reframe", "blur", "--force"], base)
    check_outputs(folder, 3, "blur")
    frame(folder / json.loads((folder / "clips.json").read_text())["clips"][0]["file"], t_word, shots / "blur.png")

    print("\n[7] render: split mode (no --force: changed settings must re-render, not reuse)")
    p = run(["render", str(folder), "--moments", str(mpath), "--reframe", "split",
             "--facecam-box", "0.70,0.0,0.30,0.35"], base)
    split_clips = check_outputs(folder, 3, "split")
    check(all(c["reframe"] == "split" for c in split_clips), "changing reframe re-rendered the cached clips")
    p = run(["render", str(folder), "--moments", str(mpath), "--reframe", "split",
             "--facecam-box", "0.70,0.0,0.30,0.35"], base)
    check(p.stdout.count("same settings (cached)") == 3 and "Rendering " not in p.stdout,
          "same settings again -> all clips cached")
    p = run(["render", str(folder), "--moments", str(mpath), "--reframe", "split",
             "--facecam-box", "0.0,0.0,0.30,0.35"], base)
    check(p.stdout.count("Rendering ") == 3, "moving the facecam box re-rendered every clip")
    frame(folder / json.loads((folder / "clips.json").read_text())["clips"][0]["file"], t_word, shots / "split.png")

    print("\n[8] dry run + frame grid")
    p = run(["render", str(folder), "--moments", str(mpath), "--dry-run"], base)
    check(p.stdout.count("\n") >= 3, "dry run lists snapped times")
    p = run(["frame", str(folder), "--at", "30"], base)
    check((folder / "frame_grid.jpg").exists(), "frame grid screenshot saved")

    print("\n[9] campaign mode")
    (base / "campaigns").mkdir()
    (base / "campaigns" / "acme.yaml").write_text(
        "name: acme\nbrief: Focus on money stories.\nrequired_mentions: ['@acmepod']\n"
        "required_hashtags: ['#acme', 'ad']\nextra_hashtags: ['#podcast', '#money', '#story']\n"
        "banned_words: ['sponsor']\nmax_seconds: 45\n", encoding="utf-8")
    mp2 = folder / "moments_campaign.json"
    mp2.write_text(json.dumps([moments[0], moments[1]]), encoding="utf-8")
    p = run(["render", str(folder), "--moments", str(mp2), "--campaign", "acme", "--reframe", "blur", "--force"], base)
    rows = list(csv.DictReader(open(folder / "post_queue.csv", encoding="utf-8-sig")))
    check(all("@acmepod" in r["mentions_hashtags"] and "#acme" in r["mentions_hashtags"] and "#ad" in r["mentions_hashtags"]
              for r in rows), "campaign mentions + hashtags in every post")
    cc = json.loads((folder / "clips.json").read_text())["clips"]
    check(all(c["duration"] <= 45 for c in cc), "campaign max_seconds respected")

    print("\n[10] heuristic selection (no AI)")
    p = run(["select", str(folder), "--ai", "heuristic", "--clips", "3", "--campaign", "acme"], base)
    hm = json.loads((folder / "moments.json").read_text())
    check(len(hm) >= 2, f"heuristic picked {len(hm)} moments")
    check(not any("sponsor" in (m["captions"][0].lower() + m["title"].lower()) for m in hm), "heuristic skipped banned word / ad read")
    p = run(["render", str(folder), "--reframe", "blur", "--force", "--campaign", "acme"], base)
    check("DONE:" in p.stdout, "render from heuristic moments")

    print("\n[11] LLM JSON parsing with malformed responses (mocked)")
    sys.path.insert(0, str(ROOT / "scripts"))
    from clipper.select import llm_pick, parse_llm_json
    bad = [
        'Sure! Here are the clips:\n```json\n[{"start": 12.5, "end": 40, "title": "A", "score": 9, "reason": "r", "captions": ["a","b","c"],},]\n```\nHope it helps!',
        "<think>hmm</think>{\"clips\": [{start: '1:05', end: '1:40', title: 'B', score: 8, captions: 'one caption'}]}",
        'garbage {"start": 100, "end": 130, "title": "C"} more garbage {"start": 140, "end": 170, "title": "D"}',
        "“[{“start”: 5, “end”: 30, “title”: “Smart quotes”}]”",
    ]
    for i, b in enumerate(bad):
        try:
            r = parse_llm_json(b)
            check(len(r) >= 1 and all(isinstance(x["start"], float) for x in r), f"malformed reply {i + 1} parsed ({len(r)} moments)")
        except ValueError as e:
            check(False, f"malformed reply {i + 1} parsed ({e})")
    try:
        parse_llm_json("I can't help with that.")
        check(False, "hopeless reply raises")
    except ValueError:
        check(True, "hopeless reply raises ValueError")
    calls = []

    def fake_caller(prompt):
        calls.append(prompt)
        return "not json at all" if len(calls) == 1 else '[{"start": 20, "end": 50, "title": "Retry worked", "score": 7}]'
    from clipper.config import load_config
    cfg = load_config(base)
    tr = json.loads((folder / "transcript.json").read_text())
    got = llm_pick(tr, loud, cfg, 2, "groq", caller=fake_caller)
    check(len(calls) == 2 and got[0]["title"] == "Retry worked", "LLM retry after unreadable reply")
    check("SELECTION RULES" in calls[0] and "Strong hook" in calls[0], "LLM prompt contains selection rules")

    print("\n[12] batch mode (.txt with two local files)")
    vid2 = base / "second video.mp4"
    make_video(vid2, seconds=90, color="navy")
    links = base / "links.txt"
    links.write_text(f"# my batch\n{vid}\n{vid2}\n", encoding="utf-8")
    # Pre-seed transcripts so Whisper isn't needed on test tones.
    for v, secs in ((vid, 180), (vid2, 90)):
        d = base / "clips-output" / v.stem.replace(" ", "-")
        d.mkdir(parents=True, exist_ok=True)
        (d / "transcript.json").write_text(json.dumps(fake_transcript(secs)), encoding="utf-8")
    p = run(["run", str(links), "--clips", "2", "--ai", "heuristic", "--reframe", "blur", "--model", "tiny"], base)
    for v in (vid, vid2):
        d = base / "clips-output" / v.stem.replace(" ", "-")
        n = len(list((d / "clips").glob("*.mp4"))) if (d / "clips").exists() else 0
        check(n == 2, f"batch: 2 clips for '{v.name}' (got {n})")

    print("\n[13] friendly errors")
    p = run(["prepare", str(base / "nope.mp4")], base, expect_ok=False)
    check(p.returncode != 0 and "File not found" in p.stderr, "missing file -> friendly error")
    p = run(["render", str(folder), "--campaign", "doesnotexist"], base, expect_ok=False)
    check("not found" in p.stderr, "missing campaign -> friendly error")

    print("\n[14] selection benchmark (synthetic cases, no network)")
    bwork = base / "bench work"
    cases = ROOT / "bench" / "cases"
    p = run(["bench", "--cases", str(cases), "--work", str(bwork), "--ai", "heuristic", "--k", "3"], base)
    res1 = sorted(bwork.glob("results-*.json"))
    check("AVERAGE (2 cases)" in p.stdout and "P@3" in p.stdout and len(res1) == 1, "bench prints the table and saves results")
    r1 = json.loads(res1[0].read_text(encoding="utf-8")) if res1 else {"average": {}, "cases": {}}
    av = r1["average"]
    check(all(av.get(key) is not None and 0 <= av[key] <= 1 for key in ("precision", "recall", "length_ok")),
          f"bench metrics in range ({av})")
    check(all((bwork / c / "bench_picks-heuristic.json").exists() for c in r1["cases"]), "bench picks saved per case")
    p = run(["bench", "--cases", str(cases), "--work", str(bwork), "--ai", "heuristic", "--k", "3",
             "--compare", str(res1[0]) if res1 else "x"], base)
    check("No regressions." in p.stdout, "same run compared with itself -> no regressions")
    # A better old run must be flagged as a regression.
    better = dict(r1, average={**av, "precision": 1.5})
    (bwork / "better.json").write_text(json.dumps(better), encoding="utf-8")
    p = run(["bench", "--cases", str(cases), "--work", str(bwork), "--k", "3", "--compare",
             str(bwork / "better.json")], base)
    check("REGRESSION" in p.stdout and "1 regression(s)" in p.stdout, "worse precision flagged as a regression")
    # --ai file: gold moments as picks score 100%; a case without a file is skipped, not fatal.
    mdir = base / "agent moments"
    mdir.mkdir()
    gold = json.loads((cases / "synthetic-story-podcast" / "labels.json").read_text(encoding="utf-8"))["gold"]
    (mdir / "synthetic-story-podcast.json").write_text(json.dumps(
        [{"start": g["start"], "end": g["end"], "title": f"gold {i}", "score": 9 - i} for i, g in enumerate(gold)]),
        encoding="utf-8")
    p = run(["bench", "--cases", str(cases), "--work", str(bwork), "--ai", "file", "--moments-dir", str(mdir),
             "--k", "4"], base)
    rf = json.loads(max(bwork.glob("results-*.json"), key=lambda x: x.stat().st_mtime).read_text(encoding="utf-8"))
    sc = rf["cases"].get("synthetic-story-podcast", {})
    check(sc.get("precision") == 1.0 and sc.get("recall") == 1.0, f"--ai file: gold picks score 100% ({sc})")
    check("error" in rf["cases"].get("synthetic-short-window", {}) and "skipped" in p.stdout,
          "--ai file: case without moments is skipped")
    p = run(["bench", "--cases", str(cases), "--work", str(bwork), "--ai", "file"], base, expect_ok=False)
    check(p.returncode != 0 and "--moments-dir" in p.stderr, "--ai file without --moments-dir -> friendly error")

    print("\n[15] tighter clips (filler + pause cuts) and multi-segment clips")
    import re as _re

    from clipper.render import snap_keeps
    from clipper.tighten import kept_seconds, plan_keeps
    tr = fake_transcript()
    n_um = 0
    for seg in tr["segments"]:
        if 100 <= seg["start"] < 124 and len(seg["words"]) > 3:
            seg["words"][1]["word"] = "um"   # a filler Whisper gave as its own word
            n_um += 1
    (folder / "transcript.json").write_text(json.dumps(tr), encoding="utf-8")
    mp3 = folder / "moments_tight.json"
    mp3.write_text(json.dumps([
        {"start": 100.0, "end": 125.0, "title": "Tight one", "score": 9, "captions": ["a", "b", "c"]},
        {"start": 10.0, "end": 76.0, "segments": [[10.0, 22.0], [62.4, 76.0]], "title": "Joined parts",
         "score": 8, "reason": "joined: setup + payoff", "captions": ["d", "e", "f"]},
    ]), encoding="utf-8")
    yaml_path = base / "clipper.yaml"
    yaml_before = yaml_path.read_text(encoding="utf-8") if yaml_path.exists() else ""
    yaml_path.write_text(yaml_before + "tighten:\n  enabled: false\n", encoding="utf-8")
    p = run(["render", str(folder), "--moments", str(mp3), "--reframe", "blur", "--force", "--campaign", "acme"], base)
    loose = {c["title"]: c for c in json.loads((folder / "clips.json").read_text())["clips"]}
    loose_dur = {t: float(probe(folder / c["file"])["format"]["duration"]) for t, c in loose.items()}
    yaml_path.write_text(yaml_before, encoding="utf-8")
    p = run(["render", str(folder), "--moments", str(mp3), "--reframe", "blur", "--campaign", "acme"], base)
    check("2 parts joined" in p.stdout and "tightened -" in p.stdout, "render log mentions joined parts + tightening")
    tight = {c["title"]: c for c in check_outputs(folder, 2, "tighten")}
    t1, j = tight.get("Tight one"), tight.get("Joined parts")
    check(bool(t1) and bool(j), "both tightened and joined clips rendered")
    if t1 and j:
        words2 = [w for s_ in tr["segments"] for w in s_["words"]]
        cfg_plain = {"tighten": {}}
        for c in (t1, j):
            info = probe(folder / c["file"])
            got = float(info["format"]["duration"])
            want = kept_seconds([k for g in plan_keeps(words2, c, cfg_plain) for k in snap_keeps(g, 30)])
            check(abs(got - want) <= 0.15, f"{c['title']}: duration {got:.2f}s matches the plan {want:.2f}s (±0.15)")
            check(abs(got - c["duration"]) <= 0.15, f"{c['title']}: clips.json duration {c['duration']}s matches the file")
            sd = {s_["codec_type"]: float(s_.get("duration") or got) for s_ in info["streams"]}
            check(abs(sd.get("video", 0) - sd.get("audio", 0)) <= 0.1,
                  f"{c['title']}: audio and video lengths match ({sd.get('video')} / {sd.get('audio')})")
        saved = loose_dur["Tight one"] - float(probe(folder / t1["file"])["format"]["duration"])
        check(n_um >= 5 and saved > 1.0, f"{n_um} 'um's + pauses cut {saved:.2f}s from the tight clip")
        check(abs(saved - t1["tightened_seconds"]) <= 0.2,
              f"tightened_seconds ({t1['tightened_seconds']}) matches the real saving ({saved:.2f}s)")
        check(len(j.get("segments") or []) == 2, f"joined clip keeps 2 segments ({j.get('segments')})")
        span_sum = sum(b - a for a, b in j["segments"])
        check(abs(loose_dur["Joined parts"] - span_sum) <= 0.15,
              f"untightened joined clip = sum of its parts ({loose_dur['Joined parts']:.2f}s vs {span_sum:.2f}s)")
        ass = (folder / "work" / (Path(t1["file"]).stem + ".ass")).read_text(encoding="utf-8")
        check(not _re.search(r"\bUM\b", ass), "cut filler words are gone from the captions")
        # Caption sync: the first caption after a cut starts where the remapped word starts.
        from clipper.tighten import remap_words
        keeps = [k for g in plan_keeps(words2, t1, cfg_plain) for k in snap_keeps(g, 30)]
        rw = remap_words(words2, keeps)
        lines = _re.findall(r"Dialogue: 0,(\d+):(\d+):(\d+\.\d+),", ass)
        starts = [int(h) * 3600 + int(m_) * 60 + float(s_) for h, m_, s_ in lines]
        late = [w for w in rw if w["start"] > 5][:3]
        check(all(any(abs(st - w["start"]) <= 0.06 for st in starts) for w in late),
              "caption events line up with the remapped word times")
        frame(folder / j["file"], 2.0, shots / "joined.png")

    print("\n[16] analytics import -> link -> report")
    store = base / "analytics store.json"
    yaml_now = yaml_path.read_text(encoding="utf-8") if yaml_path.exists() else ""
    yaml_path.write_text(yaml_now + f"analytics:\n  store: '{store}'\n", encoding="utf-8")
    exports = base / "my exports"
    exports.mkdir(exist_ok=True)
    ycsv = exports / "Table data.csv"
    ycsv.write_text(
        "Content,Video title,Video publish time,Duration,Views,Average view duration,"
        "Average percentage viewed (%),Likes,Shares,Comments added,Subscribers gained\n"
        'Total,,,,"3,100",0:00:15,60.0,90,12,6,3\n'
        f'vid00000001,Tight one #shorts,"{_dt.date.today():%b %d, %Y}",23,"2,000",0:00:18,78.5,70,10,5,2\n'
        f'vid00000002,Joined parts,"{_dt.date.today():%b %d, %Y}",30,900,0:00:11,36.0,18,2,1,1\n'
        f'vid00000003,My cat reviews sushi,"{_dt.date.today():%b %d, %Y}",50,200,0:00:04,8.0,2,0,0,0\n',
        encoding="utf-8")
    p = run(["analytics", "import", str(ycsv)], base)
    check("Imported 3 youtube posts" in p.stdout and "2 matched" in p.stdout and "1 unmatched" in p.stdout,
          "analytics import: platform detected, Total row skipped, 2 matched + 1 unmatched")
    recs = json.loads(store.read_text(encoding="utf-8"))["records"] if store.exists() else {}
    by_title = {(r["clip"] or {}).get("title"): r for r in recs.values()}
    cj = {c["title"]: c for c in json.loads((folder / "clips.json").read_text(encoding="utf-8"))["clips"]}
    jr, tr_ = by_title.get("Joined parts"), by_title.get("Tight one")
    check(bool(jr) and jr["features"]["joined"] and jr["features"]["segments"] == 2
          and jr["features"]["reframe"] == "blur", "analytics: joined clip stored with its features")
    check(bool(tr_) and tr_["features"]["tightened_seconds"] == cj["Tight one"]["tightened_seconds"]
          and abs(tr_["metrics"]["avg_pct_viewed"] - 0.785) < 1e-6 and tr_["metrics"]["views"] == 2000,
          "analytics: tightened seconds + metrics stored")
    check(bool(tr_) and isinstance(tr_["features"]["signals"], dict) and "fast_speech" in tr_["features"]["signals"],
          f"analytics: signal features from signals.json ({sorted((tr_ or {}).get('features', {}).get('signals', {}))})")
    lost = next((rid for rid, r in recs.items() if not r["clip"]), None)
    check(bool(lost) and lost in p.stdout, "analytics: the unmatched row id is listed")
    p = run(["analytics", "link", str(lost), str(folder / cj["Tight one"]["file"])], base)
    rec = json.loads(store.read_text(encoding="utf-8"))["records"].get(lost, {})
    check("Linked" in p.stdout and (rec.get("clip") or {}).get("how") == "manual", "analytics link by hand")
    p = run(["analytics", "report"], base)
    check("YOUTUBE TOP" in p.stdout and "Not enough data yet" in p.stdout and "Tight one" in p.stdout,
          "analytics report: top/bottom + 'not enough data'")
    bad = exports / "notes.csv"
    bad.write_text("a,b\n1,2\n", encoding="utf-8")
    p = run(["analytics", "import", str(bad)], base, expect_ok=False)
    check(p.returncode == 2 and "column names" in p.stderr and "Traceback" not in p.stderr,
          "analytics: unreadable export -> friendly error")
    yaml_path.write_text(yaml_now, encoding="utf-8")

    print("\n[17] 4:5 and 1:1 output, .srt in sync with the burned captions, --no-burn")
    def srt_cues_of(path: Path) -> list[tuple[float, float, str]]:
        txt = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        out = []
        for blk in [b for b in txt.strip().split("\n\n") if b.strip()]:
            ln = blk.split("\n")
            m_ = _re.match(r"(\d+):(\d+):(\d+),(\d+) --> (\d+):(\d+):(\d+),(\d+)$", ln[1])
            g = [int(x) for x in m_.groups()] if m_ else [0] * 8
            out.append((g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000,
                        g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000, " ".join(ln[2:])))
        return out

    def ass_events(path: Path) -> list[float]:
        return [int(h) * 3600 + int(m_) * 60 + float(s_) for h, m_, s_ in
                _re.findall(r"Dialogue: 0,(\d+):(\d+):(\d+\.\d+),", path.read_text(encoding="utf-8"))]

    p = run(["render", str(folder), "--moments", str(mp3), "--reframe", "blur", "--campaign", "acme",
             "--aspect", "4:5"], base)
    check(p.stdout.count("Rendering ") == 2, "changing the aspect re-rendered the cached clips")
    feed = check_outputs(folder, 2, "4:5", size=(1080, 1350))
    check(all(c.get("width") == 1080 and c.get("height") == 1350 and c.get("srt") for c in feed),
          "clips.json has the 4:5 size and the .srt path")
    for c in feed:
        clip = folder / c["file"]
        ass_p = folder / "work" / (clip.stem + ".ass")
        check("PlayResY: 1350" in ass_p.read_text(encoding="utf-8"), f"{c['title']}: captions laid out for 1350 px")
        cues = srt_cues_of(clip.with_suffix(".srt"))
        ev = ass_events(ass_p)
        dur_file = float(probe(clip)["format"]["duration"])
        check(len(cues) >= 3, f"{c['title']}: .srt has cues ({len(cues)})")
        check(all(any(abs(a_ - e) <= 0.011 for e in ev) for a_, _, _ in cues),
              f"{c['title']}: every .srt cue starts with a burned caption event")
        check(all(b_ <= dur_file + 0.05 and a_ < b_ for a_, b_, _ in cues)
              and all(x[1] <= y[0] + 1e-6 for x, y in zip(cues, cues[1:])),
              f"{c['title']}: .srt cues in order, inside the clip ({dur_file:.2f}s)")
        check(all(len(line) <= 42 for blk in clip.with_suffix(".srt").read_text(encoding="utf-8").split("\n\n")
                  for line in blk.split("\n")[2:]), f"{c['title']}: .srt lines are at most 42 characters")
        if c["title"] == "Tight one":
            check(not _re.search(r"\bum\b", " ".join(t for _, _, t in cues), _re.I), "cut 'um's are not in the .srt")
    frame(folder / feed[0]["file"], 3.0, shots / "aspect-4x5.png")

    p = run(["render", str(folder), "--moments", str(mp3), "--reframe", "split", "--campaign", "acme",
             "--aspect", "1:1"], base)
    square = check_outputs(folder, 2, "1:1", size=(1080, 1080))
    check(all(c["reframe"] == "split" for c in square), "1:1 rendered in split mode")
    frame(folder / square[0]["file"], 3.0, shots / "aspect-1x1.png")

    for old_ass in (folder / "work").glob("*.ass"):
        old_ass.unlink()
    burned = folder / square[0]["file"]
    burned_png = shots / "burned-1x1.png"
    subprocess.run([FF, "-hide_banner", "-loglevel", "error", "-y", "-ss", "3", "-i", str(burned),
                    "-frames:v", "1", str(burned_png)], check=True)
    p = run(["render", str(folder), "--moments", str(mp3), "--reframe", "split", "--campaign", "acme",
             "--aspect", "1:1", "--no-burn"], base)
    check(p.stdout.count("Rendering ") == 2, "--no-burn re-rendered the cached clips")
    plain = check_outputs(folder, 2, "no-burn", size=(1080, 1080))
    check(not list((folder / "work").glob("*.ass")), "--no-burn writes no .ass (no subtitles filter)")
    check(all((folder / c["srt"]).exists() for c in plain), "--no-burn still writes the .srt files")
    plain_png = shots / "noburn-1x1.png"
    subprocess.run([FF, "-hide_banner", "-loglevel", "error", "-y", "-ss", "3", "-i", str(folder / plain[0]["file"]),
                    "-frames:v", "1", str(plain_png)], check=True)
    try:
        import cv2
        import numpy as np
        b_img, p_img = cv2.imread(str(burned_png)), cv2.imread(str(plain_png))
        band = slice(int(1080 * 0.5), int(1080 * 0.85))  # where the captions sit (position_y ~0.70)
        diff = float(np.abs(b_img[band].astype(int) - p_img[band].astype(int)).mean())
        check(diff > 2.0, f"burned frame differs from the --no-burn frame in the caption band (mean diff {diff:.1f})")
    except ImportError:
        print("  (skipped the pixel check: no OpenCV)")

    print("\n[18] cold open + loop ending")
    from clipper.render import snap_keeps
    from clipper.tighten import kept_seconds, plan_keeps
    words3 = [w for s_ in json.loads((folder / "transcript.json").read_text(encoding="utf-8"))["segments"]
              for w in s_["words"]]
    mp4 = folder / "moments_cold.json"
    mp4.write_text(json.dumps([
        {"start": 10.0, "end": 41.0, "cold_open": [24.0, 28.5], "title": "Cold open", "score": 9,
         "captions": ["a", "b", "c"]},
        {"start": 128.0, "end": 158.0, "loop": True, "title": "Loop end", "score": 8, "captions": ["d", "e", "f"]},
    ]), encoding="utf-8")
    yaml_path.write_text(yaml_before + "cold_open: auto\nloop_endings: auto\n", encoding="utf-8")
    p = run(["render", str(folder), "--moments", str(mp4), "--reframe", "blur", "--campaign", "acme"], base)
    yaml_path.write_text(yaml_before, encoding="utf-8")
    check("cold open +" in p.stdout and "loop ending" in p.stdout, "render log mentions the cold open and loop ending")
    cl = {c["title"]: c for c in check_outputs(folder, 2, "cold open")}
    co, lp = cl.get("Cold open"), cl.get("Loop end")
    check(bool(co) and bool(co.get("cold_open")), f"cold open kept in clips.json ({co and co.get('cold_open')})")
    check(bool(lp) and lp.get("loop") is True, "loop flag kept in clips.json")
    if co and co.get("cold_open"):
        a_, b_ = co["cold_open"]
        groups = [snap_keeps(g, 30) for g in plan_keeps(words3, co, {"tighten": {}})]
        co_len = kept_seconds(groups[0])
        main_len = kept_seconds([k for g in groups[1:] for k in g])
        info = probe(folder / co["file"])
        got = float(info["format"]["duration"])
        check(abs(got - (main_len + co_len)) <= 0.15,
              f"cold-open clip = clip {main_len:.2f}s + cold open {co_len:.2f}s (file {got:.2f}s)")
        check(abs(co_len - (b_ - a_)) <= 0.1 and abs(co.get("cold_open_seconds", 0) - co_len) <= 0.05,
              f"cold open is {co_len:.2f}s ({a_}-{b_}), cold_open_seconds {co.get('cold_open_seconds')}")
        sd = {s_["codec_type"]: float(s_.get("duration") or got) for s_ in info["streams"]}
        check(abs(sd.get("video", 0) - sd.get("audio", 0)) <= 0.1,
              f"cold open: audio and video lengths match ({sd.get('video')} / {sd.get('audio')})")
        ass = (folder / "work" / (Path(co["file"]).stem + ".ass")).read_text(encoding="utf-8")
        hits = [int(h) * 3600 + int(m_) * 60 + float(s_) for h, m_, s_, txt in
                _re.findall(r"Dialogue: 0,(\d+):(\d+):(\d+\.\d+),[^\n]*?,,(.*)", ass) if "NOBODY" in txt]
        check(any(t < 0.5 for t in hits) and any(t > co_len for t in hits),
              f"the repeated line is captioned twice (at the start and again after {co_len:.1f}s)")
        frame(folder / co["file"], 0.5, shots / "cold_open.png")
    if lp and lp.get("loop"):
        last = max((w for w in words3 if w["end"] <= lp["end"]), key=lambda w: w["end"])
        check(abs(lp["end"] - last["end"] - 0.15) <= 0.02 and _re.search(r"[.!?]$", last["word"]),
              f"loop clip ends 0.15 s after a sentence end ('{last['word']}' at {last['end']}, end {lp['end']})")
        got = float(probe(folder / lp["file"])["format"]["duration"])
        check(abs(got - lp["duration"]) <= 0.15, f"loop clip duration {got:.2f}s matches clips.json {lp['duration']}s")

        def mean_db(path: Path, ss: float, t: float) -> float:
            r = subprocess.run([FF, "-hide_banner", "-ss", f"{ss:.3f}", "-t", f"{t:.3f}", "-i", str(path),
                                "-af", "volumedetect", "-vn", "-f", "null", "-"], capture_output=True, text=True)
            mo = _re.search(r"mean_volume: (-?[\d.]+) dB", r.stderr)
            return float(mo.group(1)) if mo else 0.0

        mid, tail = mean_db(folder / lp["file"], got / 2, 0.3), mean_db(folder / lp["file"], got - 0.06, 0.06)
        check(tail < mid - 4, f"loop clip fades out at the end ({tail:.1f} dB vs {mid:.1f} dB mid-clip)")

    print("\n[19] hook headline overlay")
    mp4 = folder / "moments_headline.json"
    mp4.write_text(json.dumps([
        {"start": 62.4, "end": 95.0, "title": "We made a million", "score": 9,
         "headline": "Why nobody tells you the truth about money", "captions": ["a", "b", "c"]},
        {"start": 10.0, "end": 41.0, "title": "Fired on day one", "score": 8, "captions": ["d", "e", "f"]},
    ]), encoding="utf-8")
    p = run(["render", str(folder), "--moments", str(mp4), "--reframe", "blur", "--headline", "on",
             "--campaign", "acme"], base)
    hc = {c["title"]: c for c in check_outputs(folder, 2, "headline")}
    for title, want in (("We made a million", "Why nobody tells you the truth about money"),
                        ("Fired on day one", "Fired on day one")):
        c = hc.get(title)
        check(bool(c) and c.get("headline") == want, f"headline in clips.json for '{title}' ({(c or {}).get('headline')})")
        if not c:
            continue
        ass = (folder / "work" / (Path(c["file"]).stem + ".ass")).read_text(encoding="utf-8")
        ev = _re.findall(r"^Dialogue: 1,0:00:00\.00,(\d+:\d+:\d+\.\d+),Headline,.*$", ass, _re.M)
        check(len(ev) == 1 and ev[0] == "0:00:03.00", f"'{title}': one headline event ending at 3.0 s ({ev})")
        check("Style: Headline," in ass and "Dialogue: 0," in ass, f"'{title}': headline + captions in one .ass")
        got = float(probe(folder / c["file"])["format"]["duration"])
        check(abs(got - c["duration"]) <= 0.15, f"'{title}': duration {got:.2f}s matches clips.json {c['duration']}s")
    if hc.get("We made a million"):
        frame(folder / hc["We made a million"]["file"], 1.0, shots / "headline.png")
    check("Headline:" in (folder / "review.html").read_text(encoding="utf-8"), "review.html shows the headline")
    p = run(["render", str(folder), "--moments", str(mp4), "--reframe", "blur", "--campaign", "acme"], base)
    check(p.stdout.count("Rendering ") == 2, "turning the headline off re-renders (fingerprint follows the .ass)")

    print("\n[20] zoom punch-ins (+ headline) in blur and split mode, on tightened and joined clips")
    import numpy as _np

    from clipper.config import load_config as _load_config
    from clipper.punch import LENGTH, punches_for
    from clipper.render import build_filter
    sig_data = json.loads((folder / "signals.json").read_text(encoding="utf-8"))
    cfg_auto = _load_config(base, overrides={"zoom_punch": "auto"})

    def gray(video: Path, t: float) -> "_np.ndarray":
        raw = subprocess.run([FF, "-v", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
                              "-vf", "scale=270:480,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
        return _np.frombuffer(raw, _np.uint8).astype(float).reshape(480, 270)

    words3 = [w for s_ in tr["segments"] for w in s_["words"]]
    # Split mode zooms only the facecam pane: give it a detailed box (the default top-left
    # of the test pattern is flat red) and compare just that pane (top 35% = 168 of 480 rows).
    mode_args = {"blur": [], "split": ["--facecam-box", "0.30,0.25,0.40,0.45"]}
    pane = {"blur": slice(0, 480), "split": slice(0, 168)}
    for mode in ("blur", "split"):
        p = run(["render", str(folder), "--moments", str(mp3), "--reframe", mode, *mode_args[mode], "--zoom-punch", "auto",
                 "--headline", "on", "--campaign", "acme"], base)
        check("punch-in" in p.stdout, f"{mode}: render log mentions punch-ins")
        pc = {c["title"]: c for c in check_outputs(folder, 2, f"punch {mode}")}
        for c in pc.values():
            ps = c.get("punches") or []
            check(len(ps) >= 1, f"{mode} '{c['title']}': has punch-ins ({ps})")
            check(all(b - a >= 4.0 - 1e-6 for a, b in zip(ps, ps[1:])) and all(1.0 <= x <= c["duration"] - LENGTH for x in ps),
                  f"{mode} '{c['title']}': at most one per 4 s, none in the first second, all end in the clip")
            keeps = [k for g in plan_keeps(words3, c, cfg_auto) for k in snap_keeps(g, 30)]
            want = punches_for(words3, sig_data, keeps, kept_seconds(keeps), cfg_auto)
            check(ps == want, f"{mode} '{c['title']}': punch times follow the tightened/joined timeline")
            info = probe(folder / c["file"])
            got = float(info["format"]["duration"])
            check(abs(got - c["duration"]) <= 0.15, f"{mode} '{c['title']}': duration {got:.2f}s matches {c['duration']}s")
            sd = {s_["codec_type"]: float(s_.get("duration") or got) for s_ in info["streams"]}
            check(abs(sd.get("video", 0) - sd.get("audio", 0)) <= 0.1, f"{mode} '{c['title']}': audio/video lengths match")
        tight_c = pc.get("Tight one")
        if tight_c and tight_c.get("punches"):
            pk = tight_c["punches"][0] + 0.5   # inside the hold
            zoomed_peak, zoomed_early = gray(folder / tight_c["file"], pk), gray(folder / tight_c["file"], 0.5)
            frame(folder / tight_c["file"], pk, shots / f"punch_{mode}.png")
            frame(folder / tight_c["file"], max(0.5, tight_c["punches"][0] - 0.5), shots / f"punch_{mode}_before.png")
            p = run(["render", str(folder), "--moments", str(mp3), "--reframe", mode, *mode_args[mode], "--zoom-punch", "off",
                     "--headline", "on", "--campaign", "acme"], base)
            check(p.stdout.count("Rendering ") == 2, f"{mode}: turning punch-ins off re-renders (fingerprint)")
            flat = folder / tight_c["file"]
            d_peak = float(_np.abs(zoomed_peak - gray(flat, pk))[pane[mode]].mean())
            d_early = float(_np.abs(zoomed_early - gray(flat, 0.5))[pane[mode]].mean())
            check(d_peak > 3 * max(d_early, 0.5), f"{mode}: picture zoomed at the punch-in, unchanged before it "
                                                  f"(diff {d_peak:.1f} vs {d_early:.1f})")
    # Face mode falls back to blur on the test pattern, so run the face filtergraph directly.
    fg = build_filter("face", 1920, 1080, cfg_auto, 1.02, "420", None, 30, punches=[1.2])
    out_face = base / "punch face.mp4"
    subprocess.run([FF, "-v", "error", "-y", "-ss", "10", "-i", str(vid), "-t", "4", "-filter_complex", fg,
                    "-map", "[v]", "-c:v", "libx264", "-preset", "ultrafast", str(out_face)], check=False)
    fv = [s_ for s_ in probe(out_face)["streams"] if s_["codec_type"] == "video"] if out_face.exists() else []
    check(bool(fv) and fv[0]["width"] == 1080 and fv[0]["height"] == 1920 and abs(float(fv[0]["duration"]) - 4.0) < 0.1,
          "face-mode filtergraph with punch-ins renders 4.0 s at 1080x1920")

    print("\n[20b] speaker-aware face framing (the test pattern has no faces or voices)")
    # The detector path runs for real (model download, sampling over tightened + joined clips)
    # even in lite mode, and must fall back to blur cleanly on a video without faces.
    yaml_path.write_text(yaml_before + "face:\n  detector: auto\n", encoding="utf-8")
    p = run(["render", str(folder), "--moments", str(mp3), "--reframe", "face", "--campaign", "acme"], base)
    yaml_path.write_text(yaml_before, encoding="utf-8")
    fc = check_outputs(folder, 2, "speaker-aware face")
    check(all(c["reframe"] == "blur" and "0% of frames" in c["reframe_note"] for c in fc),
          f"no faces -> blur fallback ({[c['reframe_note'] for c in fc]})")
    check("Face framing failed" not in p.stdout, "speaker-aware path ran without errors")
    # The camera path and the two-shot overlay can't come from the test pattern, so feed a
    # plan with a pan, a cut and a two-shot span straight into the face filtergraph.
    from clipper import faces as _faces
    pieces = [(0.0, 1.0, 200.0, 200.0), (1.0, 2.0, 200.0, 400.0), (2.0, 2.0005, 400.0, 400.0),
              (2.0005, 6.0, 1200.0, 1200.0)]
    expr = _faces.crop_x_expr(pieces)
    for size, aspect in (((1080, 1920), "9:16"), ((1080, 1350), "4:5")):
        ow, oh = size
        span = [{"start": 3.0, "end": 5.0, "tracks": [0, 1],
                 "boxes": [_faces.panel_box([[300, 300, 160, 160]], 1920, 1080, ow / (oh / 2)),
                           _faces.panel_box([[1400, 300, 160, 160]], 1920, 1080, ow / (oh / 2))]}]
        outs = {}
        for label, two in (("two", span), ("single", None)):
            fg = build_filter("face", 1920, 1080, cfg_auto, 1.0, expr, None, 30, out_w=ow, out_h=oh,
                              punches=[1.2], two_shot=two)
            outs[label] = base / f"speaker face {aspect.replace(':', 'x')} {label}.mp4"
            subprocess.run([FF, "-v", "error", "-y", "-ss", "10", "-i", str(vid), "-t", "6", "-filter_complex", fg,
                            "-map", "[v]", "-c:v", "libx264", "-preset", "ultrafast", str(outs[label])], check=False)
        fv = [s_ for s_ in probe(outs["two"])["streams"] if s_["codec_type"] == "video"] if outs["two"].exists() else []
        check(bool(fv) and fv[0]["width"] == ow and fv[0]["height"] == oh and abs(float(fv[0]["duration"]) - 6.0) < 0.1,
              f"{aspect}: speaker-aware filtergraph (pan, cut, two-shot) renders 6.0 s at {ow}x{oh}")
        if fv:
            d_in = float(_np.abs(gray(outs["two"], 4.0) - gray(outs["single"], 4.0)).mean())
            d_out = float(_np.abs(gray(outs["two"], 0.5) - gray(outs["single"], 0.5)).mean())
            check(d_in > 5 * max(d_out, 0.5), f"{aspect}: two faces stacked only inside the span "
                                              f"(diff {d_in:.1f} inside vs {d_out:.1f} outside)")
            frame(outs["two"], 4.0, shots / f"two_shot_{aspect.replace(':', 'x')}.png")

    review_step(base, folder, yaml_path, yaml_before)

    print("\n[22] audio-first download (fake yt-dlp cuts the local test video; no network)")
    lmeta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    check(lmeta.get("video") == str(vid.resolve()) and lmeta.get("video_mode") != "deferred"
          and not (folder / "sections").exists(), "local files are still used in place (no sections)")
    from clipper.sections import merge_ranges, moment_spans
    calls_log = base / "yt-dlp calls.jsonl"
    env = fake_ytdlp_env(base, vid, calls_log)
    url = "https://example.invalid/watch?v=fake"
    yaml_path.write_text(yaml_before + "download: sections\n", encoding="utf-8")
    deferred = base / "clips-output" / "fake link"
    local = base / "clips-output" / "same video local"
    for d in (deferred, local):
        d.mkdir(parents=True, exist_ok=True)
        (d / "transcript.json").write_text(json.dumps(fake_transcript()), encoding="utf-8")
    p = run(["prepare", url, "--out", str(deferred), "--model", "tiny"], base, env=env)
    dmeta = json.loads((deferred / "meta.json").read_text(encoding="utf-8")) if (deferred / "meta.json").exists() else {}
    calls = ytdlp_calls(calls_log)
    check(dmeta.get("video") is None and dmeta.get("video_mode") == "deferred" and Path(dmeta.get("audio") or "x").exists(),
          f"prepare (link) kept only the audio (video_mode {dmeta.get('video_mode')})")
    check(len(calls) == 1 and calls[0]["audio"] and not list(deferred.glob("source.*")), "prepare downloaded audio only")
    dsig = json.loads((deferred / "signals.json").read_text(encoding="utf-8")) if (deferred / "signals.json").exists() else {}
    check("audio-first" in str((dsig.get("skipped") or {}).get("scene_cuts")) and "speech_rate" in dsig.get("series", {}),
          "signals: scene cuts skipped (no video yet), audio signals present")
    check("skipped scene cuts" in (deferred / "run_log.txt").read_text(encoding="utf-8"), "scene-cut skip is logged")
    run(["prepare", str(vid), "--out", str(local), "--model", "tiny"], base)

    mp4 = base / "moments audio first.json"
    mp4.write_text(json.dumps([
        {"start": 100.0, "end": 125.0, "title": "Plain one", "score": 9, "captions": ["a", "b", "c"]},
        {"start": 10.0, "end": 76.0, "segments": [[10.0, 22.0], [62.4, 76.0]], "title": "Joined parts",
         "score": 8, "reason": "joined: setup + payoff", "captions": ["d", "e", "f"]},
    ]), encoding="utf-8")
    p = run(["render", str(deferred), "--moments", str(mp4), "--reframe", "face", "--no-variation"], base, env=env)
    out_log = p.stdout + (deferred / "run_log.txt").read_text(encoding="utf-8")
    dclips = {c["title"]: c for c in check_outputs(deferred, 2, "audio-first")}
    snapped = json.loads((deferred / "moments_final.json").read_text(encoding="utf-8"))
    want = merge_ranges(moment_spans(snapped), lo=0.0, hi=dmeta.get("window", [0, 180])[1])
    sec_calls = [c for c in ytdlp_calls(calls_log) if not c["audio"]]
    got = [tuple(r) for c in sec_calls for r in (c["ranges"] or [])]
    check(len(want) >= 2 and got == [tuple(r) for r in want] and all(c["keyframes"] for c in sec_calls),
          f"render downloaded only the needed sections {got} (want {want})")
    check(sum(b - a for a, b in got) < 150 and "of video instead of 3 min" in out_log,
          "render logs the saving (sections instead of the whole video)")
    check(all(c["reframe"] == "blur" for c in dclips.values()) and "2 parts joined" in out_log,
          "face tracking ran on the sections (no faces -> blur) and the joined clip rendered")
    p = run(["render", str(local), "--moments", str(mp4), "--reframe", "face", "--no-variation"], base)
    lclips = {c["title"]: c for c in check_outputs(local, 2, "local reference")}
    for t in ("Plain one", "Joined parts"):
        if t in dclips and t in lclips:
            da, la = deferred / dclips[t]["file"], local / lclips[t]["file"]
            dd, ld = float(probe(da)["format"]["duration"]), float(probe(la)["format"]["duration"])
            q = psnr(da, la)
            check(abs(dd - ld) <= 0.1 and q >= 30,
                  f"{t}: clip from sections matches the clip from the full file ({dd:.2f}s vs {ld:.2f}s, PSNR {q:.1f})")
            ass_d = (deferred / "work" / (Path(dclips[t]["file"]).stem + ".ass")).read_text(encoding="utf-8")
            ass_l = (local / "work" / (Path(lclips[t]["file"]).stem + ".ass")).read_text(encoding="utf-8")
            check(ass_d == ass_l, f"{t}: same caption timings as the local render")
    if "Joined parts" in dclips:
        frame(deferred / dclips["Joined parts"]["file"], 2.0, shots / "audio_first_joined.png")
    n_before = len(ytdlp_calls(calls_log))
    p = run(["render", str(deferred), "--moments", str(mp4), "--reframe", "face", "--no-variation"], base, env=env)
    check(p.stdout.count("same settings (cached)") == 2 and len(ytdlp_calls(calls_log)) == n_before,
          "second render: clips cached, nothing downloaded")
    p = run(["frame", str(deferred), "--at", "2:40"], base, env=env)
    new = ytdlp_calls(calls_log)[n_before:]
    check((deferred / "frame_grid.jpg").exists() and len(new) == 1 and new[0]["ranges"][0][1] - new[0]["ranges"][0][0] < 10,
          f"frame downloaded just a few seconds of video ({new[0]['ranges'] if new else None})")
    # A site that can't download parts: fall back to the full video once.
    shutil.rmtree(deferred / "sections")
    env_nr = fake_ytdlp_env(base, vid, calls_log, FAKE_YTDLP_NO_RANGES="1")
    p = run(["render", str(deferred), "--moments", str(mp4), "--reframe", "blur", "--no-variation", "--force"],
            base, env=env_nr)
    fmeta = json.loads((deferred / "meta.json").read_text(encoding="utf-8"))
    check("Downloading the full video once" in p.stdout and fmeta.get("video_mode") == "full"
          and Path(fmeta.get("video") or "x").exists(), "section failure -> full video downloaded once")
    check_outputs(deferred, 2, "audio-first fallback")
    yaml_path.write_text(yaml_before, encoding="utf-8")

    print(f"\nFrames for visual check: {shots}")
    print(f"RESULT: {'ALL PASSED' if not failures else str(len(failures)) + ' FAILED'}")
    for f in failures:
        print("  - " + f)
    if not a.keep and not failures:
        pass  # keep artifacts for inspection by default when run by hand
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
