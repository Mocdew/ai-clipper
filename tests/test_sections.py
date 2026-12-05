#!/usr/bin/env python3
"""Unit tests for audio-first downloads (range planning, section cache, time mapping).
yt-dlp and ffprobe are replaced by fakes: no network, no ffmpeg.

    python3 tests/test_sections.py          (or: python3 -m pytest tests/test_sections.py)
"""
from __future__ import annotations

import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from clipper import audio, download, render, sections, signals  # noqa: E402
from clipper.util import ClipperError  # noqa: E402

URL = "https://example.invalid/watch?v=abc"


class FakeYDL:
    """Stands in for yt_dlp: records every call, writes small files, never touches the network."""
    calls: list[dict] = []
    info = {"title": "Long Talk", "duration": 2 * 3600 + 14 * 60, "id": "abc"}
    fail_ranges = False      # a site that can't download parts
    ignore_ranges = False    # a site that sends the whole video anyway

    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download=False):
        return dict(self.info)

    def download(self, urls):
        ranges = self.opts.get("download_ranges")
        rng = ranges.ranges if ranges else None
        FakeYDL.calls.append({"url": urls[0], "format": self.opts["format"], "ranges": rng,
                              "keyframes": self.opts.get("force_keyframes_at_cuts")})
        audio_only = self.opts["format"].startswith("ba")
        if rng and not audio_only and FakeYDL.fail_ranges:
            raise RuntimeError("This site doesn't support ranges")
        ext = "m4a" if audio_only else "mp4"
        out = Path(self.opts["outtmpl"] % {"ext": ext})
        a, b = rng[0] if rng else (0.0, self.info["duration"])
        if FakeYDL.ignore_ranges:
            a, b = 0.0, self.info["duration"]
        b = min(b, self.info["duration"])
        out.write_text(json.dumps({"video": not audio_only, "duration": b - a}), encoding="utf-8")


def fake_media_info(path):
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    out = {"duration": d["duration"], "has_audio": True, "has_video": d["video"]}
    if d["video"]:
        out.update(width=1920, height=1080)
    return out


class Fakes(unittest.TestCase):
    """Installs the fake yt_dlp module and ffprobe for each test."""

    def setUp(self):
        mod = types.ModuleType("yt_dlp")
        mod.YoutubeDL = FakeYDL
        utils = types.ModuleType("yt_dlp.utils")
        utils.download_range_func = lambda chapters, ranges: types.SimpleNamespace(ranges=list(ranges))
        mod.utils = utils
        self._saved_mods = {k: sys.modules.get(k) for k in ("yt_dlp", "yt_dlp.utils")}
        sys.modules["yt_dlp"], sys.modules["yt_dlp.utils"] = mod, utils
        self._saved = (sections.media_info, download.media_info, sections._aligned_start)
        sections.media_info = download.media_info = fake_media_info
        sections._aligned_start = lambda file, meta, a, **k: a
        FakeYDL.calls, FakeYDL.fail_ranges, FakeYDL.ignore_ranges = [], False, False
        FakeYDL.info = {"title": "Long Talk", "duration": 2 * 3600 + 14 * 60, "id": "abc"}
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "clip folder"
        self.logs: list[str] = []
        self._saved_log = sections.log.__class__.__call__
        sections.log.__class__.__call__ = lambda _self, msg, echo=True: self.logs.append(str(msg))

    def tearDown(self):
        sections.media_info, download.media_info, sections._aligned_start = self._saved
        sections.log.__class__.__call__ = self._saved_log
        for k, v in self._saved_mods.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
        self.tmp.cleanup()


class PlanningTest(unittest.TestCase):
    def test_download_mode(self):
        self.assertEqual(sections.download_mode({}, 21 * 60), "sections")
        self.assertEqual(sections.download_mode({"download": "auto"}, 19 * 60), "full")
        self.assertEqual(sections.download_mode({"download": "full"}, 5 * 3600), "full")
        self.assertEqual(sections.download_mode({"download": "Sections"}, 60), "sections")
        with self.assertRaises(ClipperError):
            sections.download_mode({"download": "some"}, 60)

    def test_merge_ranges(self):
        m = sections.merge_ranges
        self.assertEqual(m([(100, 130)]), [(98.0, 132.0)], "padded by 2 s")
        self.assertEqual(m([(140, 160), (100, 130)]), [(98.0, 162.0)], "close ranges merged, order ignored")
        self.assertEqual(m([(100, 130), (200, 230)]), [(98.0, 132.0), (198.0, 232.0)], "far ranges kept apart")
        self.assertEqual(m([(100, 130), (110, 120)]), [(98.0, 132.0)], "nested range swallowed")
        self.assertEqual(m([(1, 30), (500, 530)], hi=520), [(0.0, 32.0), (498.0, 520.0)], "clamped to the window")
        self.assertEqual(m([(100, 130), (150, 170)], gap=5), [(98.0, 132.0), (148.0, 172.0)])
        self.assertEqual(m([]), [])

    def test_moment_spans_use_segments(self):
        ms = [{"start": 10, "end": 40}, {"start": 100, "end": 400, "segments": [[100, 120], [380, 400]]}]
        self.assertEqual(sections.moment_spans(ms), [(10.0, 40.0), (100.0, 120.0), (380.0, 400.0)])
        co = [{"start": 10, "end": 40, "cold_open": [600, 604]}]
        self.assertEqual(sections.moment_spans(co), [(10.0, 40.0), (600.0, 604.0)], "cold open fetched too")

    def test_section_key(self):
        k = sections.section_key(URL, 98, 132, 1080)
        self.assertEqual(k, sections.section_key(URL, 98.0, 132.0, 1080))
        self.assertNotEqual(k, sections.section_key(URL, 98, 133, 1080))
        self.assertNotEqual(k, sections.section_key(URL, 98, 132, 720))
        self.assertNotEqual(k, sections.section_key(URL + "x", 98, 132, 1080))

    def test_human_duration(self):
        self.assertEqual(sections.human_duration(2 * 3600 + 14 * 60), "2 h 14 min")
        self.assertEqual(sections.human_duration(361), "6 min")
        self.assertEqual(sections.human_duration(42), "42 s")


class MappingTest(unittest.TestCase):
    def test_full_file_maps_to_itself(self):
        src = sections.VideoSource.full("/v/source.mp4", (1920, 1080))
        self.assertEqual(src.locate(10, 50), ("/v/source.mp4", 0.0))
        self.assertEqual(src.size(), (1920, 1080))

    def test_sections_map_video_time_to_file_time(self):
        src = sections.VideoSource([{"file": "a.mp4", "start": 98.0, "end": 132.0},
                                    {"file": "b.mp4", "start": 3598.0, "end": 3640.0}], (1280, 720))
        self.assertEqual(src.locate(100, 130), ("a.mp4", 98.0))
        path, off = src.locate(3600, 3638.5)
        self.assertEqual((path, 3600 - off), ("b.mp4", 2.0))
        with self.assertRaises(ClipperError):
            src.locate(125, 140)  # runs past the end of a section

    def test_loader_runs_once_and_only_when_needed(self):
        calls = []

        def loader():
            calls.append(1)
            return [{"file": "s.mp4", "start": 0.0, "end": 50.0}], (1080, 1920)

        src = sections.VideoSource(loader=loader)
        self.assertEqual(calls, [], "nothing downloaded until a clip needs pictures")
        self.assertEqual(src.size(), (1080, 1920))
        src.locate(1, 2)
        self.assertEqual(len(calls), 1)

    def test_track_keeps_reads_each_segment_from_its_section(self):
        seen = []

        def fake_track(video, start, end, w, h, cfg):
            seen.append((video, round(start, 3), round(end, 3)))
            return {"ratio": 1.0, "xs": [(0.0, 500.0), (end - start - 0.5, 600.0)]}

        saved = render.face_track
        render.face_track = fake_track
        try:
            src = sections.VideoSource([{"file": "a.mp4", "start": 98.0, "end": 132.0},
                                        {"file": "b.mp4", "start": 3598.0, "end": 3640.0}])
            groups = [[(100.0, 110.0), (112.0, 130.0)], [(3600.0, 3620.0)]]
            tr = render.track_keeps(src, groups, 1920, 1080, {})
            single = render.track_keeps(src, [[(3600.0, 3620.0)]], 1920, 1080, {})
        finally:
            render.face_track = saved
        self.assertEqual(seen[:2], [("a.mp4", 2.0, 32.0), ("b.mp4", 2.0, 22.0)])
        self.assertEqual(seen[2], ("b.mp4", 2.0, 22.0))
        self.assertEqual(tr["ratio"], 1.0)
        # Samples land on the clip timeline: segment 2 starts after 10 + 18 s of segment 1.
        self.assertIn((28.0, 500.0), [(round(t, 3), x) for t, x in tr["xs"]])
        self.assertEqual(single["xs"][0], (0.0, 500.0))

    def test_fingerprint_stable_while_sections_fill_in_meta(self):
        meta = {"video": None, "video_mode": "deferred", "source": URL, "width": None, "height": None}
        cfg = {"max_height": 1080}
        fp1 = render.render_fingerprint(meta, [(1, 30)], cfg, 1.0, "x")
        fp2 = render.render_fingerprint({**meta, "width": 1920, "height": 1080}, [(1, 30)], cfg, 1.0, "x")
        self.assertEqual(fp1, fp2)
        self.assertNotEqual(fp1, render.render_fingerprint(meta, [(1, 30)], {"max_height": 720}, 1.0, "x"))
        local = {"video": "/v/a.mp4", "width": 1920, "height": 1080}
        self.assertEqual(render._source_id(local, cfg), {"video": "/v/a.mp4", "size": [1920, 1080]},
                         "local files keep the old cache key")


class AlignTest(unittest.TestCase):
    def test_finds_the_offset_in_speech_like_noise(self):
        rng = np.random.default_rng(1)
        ref = rng.standard_normal(16000 * 10).astype(np.float32)
        probe = ref[int(16000 * 2.3):int(16000 * 2.3) + 16000 * 4]
        k, best, second = sections.best_lag(ref, probe)
        self.assertEqual(k, int(16000 * 2.3))
        self.assertGreater(best, 0.99)
        self.assertLess(second, 0.5)

    def test_steady_tone_is_ambiguous(self):
        t = np.arange(16000 * 8) / 16000
        ref = np.sin(2 * np.pi * 440 * t).astype(np.float32)
        k, best, second = sections.best_lag(ref, ref[8000:8000 + 16000 * 3])
        self.assertGreater(second, best - 0.1, "a tone matches everywhere -> not trusted")

    def test_aligned_start_corrects_an_early_cut(self):
        import wave
        rng = np.random.default_rng(2)
        sr = 16000
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            (folder / "sections").mkdir()
            x = (rng.standard_normal(sr * 40) * 0.2).clip(-1, 1)
            with wave.open(str(folder / "audio.wav"), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(sr)
                w.writeframes((x * 32767).astype(np.int16).tobytes())
            saved = sections._section_audio
            # The section was asked to start at 20 s (video time 30 s) but really starts 0.8 s early.
            sections._section_audio = lambda path, secs: x[int(19.2 * sr):int((19.2 + secs) * sr)].astype(np.float32)
            try:
                got = sections._aligned_start(folder / "sections" / "s.mp4", {"window": [10.0, 50.0]}, 30.0)
            finally:
                sections._section_audio = saved
        self.assertAlmostEqual(got, 29.2, places=2)


class FetchSectionsTest(Fakes):
    def meta(self, **kw):
        m = {"source": URL, "video": None, "video_mode": "deferred", "audio": "x.m4a", "window": [0.0, 8040.0],
             "source_offset": 0.0, "request": {"source": URL, "start": None, "end": None},
             "width": None, "height": None}
        m.update(kw)
        return m

    def test_downloads_only_the_needed_ranges_and_caches_them(self):
        self.folder.mkdir(parents=True)
        meta = self.meta()
        ranges = sections.merge_ranges([(100, 130), (3600, 3640)])
        parts, size = sections.fetch_sections(self.folder, meta, {"max_height": 720}, ranges)
        self.assertEqual([c["ranges"] for c in FakeYDL.calls], [[(98.0, 132.0)], [(3598.0, 3642.0)]])
        self.assertTrue(all(c["keyframes"] for c in FakeYDL.calls))
        self.assertIn("height<=720", FakeYDL.calls[0]["format"])
        self.assertEqual([(p["start"], p["end"]) for p in parts], [(98.0, 132.0), (3598.0, 3642.0)])
        self.assertEqual(size, (1920, 1080))
        self.assertEqual(json.loads((self.folder / "meta.json").read_text())["width"], 1920)
        self.assertTrue(any("Downloaded 1 min of video instead of 2 h 14 min" in s for s in self.logs), self.logs)
        # Same ranges again -> nothing downloaded; one new range -> only that one.
        FakeYDL.calls = []
        sections.fetch_sections(self.folder, meta, {"max_height": 720}, ranges)
        self.assertEqual(FakeYDL.calls, [])
        sections.fetch_sections(self.folder, meta, {"max_height": 720}, ranges + [(5000.0, 5040.0)])
        self.assertEqual([c["ranges"] for c in FakeYDL.calls], [[(5000.0, 5040.0)]])
        # Another quality is another cache entry.
        FakeYDL.calls = []
        sections.fetch_sections(self.folder, meta, {"max_height": 1080}, ranges[:1])
        self.assertEqual(len(FakeYDL.calls), 1)

    def test_ranges_are_requested_in_source_time(self):
        self.folder.mkdir(parents=True)
        meta = self.meta(source_offset=3600.0, window=[0.0, 1800.0],
                         request={"source": URL, "start": 3600.0, "end": 5400.0})
        parts, _ = sections.fetch_sections(self.folder, meta, {}, [(98.0, 132.0)])
        self.assertEqual(FakeYDL.calls[0]["ranges"], [(3698.0, 3732.0)])
        self.assertEqual((parts[0]["start"], parts[0]["end"]), (98.0, 132.0), "parts stay in video time")

    def test_falls_back_to_the_full_video_when_ranges_fail(self):
        self.folder.mkdir(parents=True)
        FakeYDL.fail_ranges = True
        meta = self.meta()
        parts, size = sections.fetch_sections(self.folder, meta, {}, [(98.0, 132.0)])
        self.assertEqual(FakeYDL.calls[-1]["ranges"], None, "then one full download")
        self.assertEqual(meta["video_mode"], "full")
        self.assertTrue(meta["video"].endswith("source.mp4"))
        self.assertEqual(sections.VideoSource(parts, size).locate(100, 130), (meta["video"], 0.0))
        self.assertTrue(any("Downloading the full video once" in s for s in self.logs))
        saved = json.loads((self.folder / "meta.json").read_text())
        self.assertEqual(saved["video_mode"], "full")

    def test_site_that_ignores_ranges_is_detected(self):
        self.folder.mkdir(parents=True)
        FakeYDL.ignore_ranges = True
        meta = self.meta()
        sections.fetch_sections(self.folder, meta, {}, [(98.0, 132.0)])
        self.assertEqual(meta["video_mode"], "full", "a 2 h file for a 34 s range isn't used as a section")
        self.assertEqual(list((self.folder / "sections").glob("*.mp4")), [])

    def test_download_full_setting_skips_sections(self):
        self.folder.mkdir(parents=True)
        meta = self.meta()
        sections.fetch_sections(self.folder, meta, {"download": "full"}, [(98.0, 132.0)])
        self.assertEqual([c["ranges"] for c in FakeYDL.calls], [None])
        self.assertEqual(meta["video_mode"], "full")

    def test_video_source_uses_prepared_video_when_present(self):
        self.folder.mkdir(parents=True)
        v = self.folder / "source.mp4"
        v.write_text("{}", encoding="utf-8")
        src = sections.video_source(self.folder, self.meta(video=str(v), video_mode="full", width=1280, height=720),
                                    {}, [(10, 20)])
        self.assertEqual(src.locate(10, 20), (str(v), 0.0))
        self.assertEqual(FakeYDL.calls, [])
        with self.assertRaises(ClipperError):
            sections.video_source(self.folder, {"video": str(self.folder / "gone.mp4"), "window": [0, 1]}, {}, [])


class GetVideoTest(Fakes):
    def test_long_link_downloads_audio_only(self):
        meta = download.get_video(URL, self.folder, {}, None, None)
        self.assertEqual(len(FakeYDL.calls), 1)
        self.assertTrue(FakeYDL.calls[0]["format"].startswith("ba"))
        self.assertIsNone(meta["video"])
        self.assertEqual(meta["video_mode"], "deferred")
        self.assertTrue(meta["audio"].endswith("source_audio.m4a"))
        self.assertEqual(meta["window"], [0.0, 8040.0])
        self.assertIsNone(json.loads((self.folder / "meta.json").read_text())["video"])
        # Cached: no new download.
        download.get_video(URL, self.folder, {}, None, None)
        self.assertEqual(len(FakeYDL.calls), 1)

    def test_time_range_on_a_link(self):
        meta = download.get_video(URL, self.folder, {}, 3600.0, 5400.0)
        self.assertEqual(FakeYDL.calls[0]["ranges"], [(3600.0, 5400.0)])
        self.assertEqual((meta["source_offset"], meta["window"]), (3600.0, [0.0, 1800.0]))
        self.assertEqual(meta["video_mode"], "deferred")

    def test_short_link_and_download_full_get_the_whole_video(self):
        FakeYDL.info = {**FakeYDL.info, "duration": 10 * 60}
        meta = download.get_video(URL, self.folder, {}, None, None)
        self.assertEqual(meta["video_mode"], "full")
        self.assertTrue(meta["video"].endswith("source.mp4"))
        self.assertFalse(FakeYDL.calls[0]["format"].startswith("ba"))
        FakeYDL.info = {**FakeYDL.info, "duration": 3 * 3600}
        meta = download.get_video(URL, self.folder, {"download": "full"}, None, None, force=True)
        self.assertEqual(meta["video_mode"], "full")


class DeferredFolderTest(unittest.TestCase):
    def test_wav_comes_from_the_audio_file(self):
        got = []
        saved = audio.run_ffmpeg
        audio.run_ffmpeg = lambda args, **k: got.append(args)
        try:
            with tempfile.TemporaryDirectory() as d:
                audio.extract_wav({"video": None, "audio": "/x/source_audio.m4a", "window": [0.0, 60.0]}, Path(d))
                audio.extract_wav({"video": "/x/local.mp4", "window": [0.0, 60.0]}, Path(d))
        finally:
            audio.run_ffmpeg = saved
        self.assertIn("/x/source_audio.m4a", got[0])
        self.assertIn("/x/local.mp4", got[1])

    def test_signals_skip_scene_cuts_until_the_video_exists(self):
        meta = {"window": [0.0, 30.0], "video": None, "video_mode": "deferred"}
        words = [{"start": i * 0.5, "end": i * 0.5 + 0.3, "word": "w"} for i in range(50)]
        cfg = {"signals": {"pitch": False, "audio_events": False, "energy": False}}
        with tempfile.TemporaryDirectory() as d:
            data = signals.build_signals(Path(d), meta, cfg, words, None, None)
        self.assertIn("audio-first", data["skipped"]["scene_cuts"])
        self.assertIn("speech_rate", data["series"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
