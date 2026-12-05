"""Clipsmith CLI (runs inside the venv)."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import __version__
from .util import ClipperError, fmt_time, is_url, log, parse_time, read_json, write_json


# ------------------------------------------------------------------ helpers
def _sources(src: str) -> list[str]:
    p = Path(src).expanduser()
    if not is_url(src) and p.suffix.lower() == ".txt" and p.exists():
        items = [ln.strip() for ln in p.read_text(encoding="utf-8").splitlines()]
        items = [x for x in items if x and not x.startswith("#")]
        if not items:
            raise ClipperError(f"{src} has no links in it.")
        return items
    return [src]


def _cfg(a, folder: Path | None = None) -> dict:
    from .config import load_config
    over = {}
    if getattr(a, "performance", None):
        over["performance"] = a.performance
    if getattr(a, "model", None):
        over["whisper_model"] = a.model
    if getattr(a, "reframe", None):
        over["reframe"] = a.reframe
    if getattr(a, "min_seconds", None):
        over["min_seconds"] = a.min_seconds
    if getattr(a, "max_seconds", None):
        over["max_seconds"] = a.max_seconds
    if getattr(a, "language", None):
        over["language"] = a.language
    if getattr(a, "aspect", None):
        over["aspect"] = a.aspect
    if getattr(a, "no_burn", False):
        over.setdefault("captions", {})["burn"] = False
    if getattr(a, "no_variation", False):
        over["variation"] = {"enabled": False}
    if getattr(a, "account", None):
        over["accounts"] = list(a.account)
    if getattr(a, "headline", None):
        over["headline"] = {"enabled": a.headline == "on"}
    if getattr(a, "zoom_punch", None):
        over["zoom_punch"] = a.zoom_punch
    if getattr(a, "facecam_box", None):
        over.setdefault("split", {})["facecam_box"] = [float(x) for x in a.facecam_box.split(",")]
    if getattr(a, "gameplay_box", None):
        over.setdefault("split", {})["gameplay_box"] = [float(x) for x in a.gameplay_box.split(",")]
    campaign = getattr(a, "campaign", None)
    if not campaign and folder:
        campaign = (read_json(folder / "meta.json", {}) or {}).get("campaign")
    cfg = load_config(Path.cwd(), campaign=campaign, overrides=over)
    from .perf import lower_priority
    lower_priority(cfg)
    return cfg


def _folder(path: str) -> Path:
    f = Path(path).expanduser().resolve()
    if not (f / "meta.json").exists():
        raise ClipperError(f"{f} isn't a prepared clip folder (no meta.json). Run `prepare` first.")
    return f


def _estimate_text(duration: float, cfg: dict) -> str:
    from .perf import profile_text
    from .transcribe import device_label, estimate_seconds
    est = estimate_seconds(duration, cfg)
    t = est["transcribe_s"]
    msg = (f"Video length {fmt_time(duration)}. Transcribing with '{est['model']}' on {device_label(est['device'])} "
           f"takes roughly {max(1, round(t / 60))} min (plus download time). {profile_text(cfg)}")
    if duration > 3600 and est["model"] not in ("tiny", "base") and est["device"] == "cpu":
        msg += (" Tip: for videos over 1 hour use --model base, or a time range like "
                "--start 1:00:00 --end 2:30:00, to go much faster.")
    return msg


# ----------------------------------------------------------------- commands
def cmd_check(a) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import setup_env
    st = setup_env.report()
    if st.get("packages_ok"):
        try:
            p = _cfg(a)["_profile"]
            print(f"Performance:     {p['name']} ({p['reason']})")
        except Exception:
            pass
    setup_env.print_report(st)
    return 0 if st["ready"] else 1


def cmd_probe(a) -> int:
    from .download import default_out_dir, probe
    cfg = _cfg(a)
    for src in _sources(a.source):
        info = probe(src)
        dur = info["duration"]
        s, e = parse_time(a.start), parse_time(a.end)
        if s is not None or e is not None:
            dur = (e if e is not None else dur) - (s or 0)
        print(json.dumps({"source": src, "title": info["title"], "duration": round(info["duration"], 1),
                          "duration_text": fmt_time(info["duration"]),
                          "folder": str(default_out_dir(info, Path.cwd())),
                          "estimate": _estimate_text(dur, cfg)}, ensure_ascii=False))
    return 0


def prepare_one(src: str, a, cfg: dict, out: Path | None) -> Path:
    from .audio import compute_loudness, extract_wav
    from .download import default_out_dir, get_video, probe
    from .transcribe import transcribe
    start, end = parse_time(a.start), parse_time(a.end)
    if out is None:
        info = probe(src)
        out = default_out_dir(info, Path.cwd())
        dur = info["duration"]
        if start is not None or end is not None:
            dur = (end if end is not None else dur) - (start or 0)
        print(_estimate_text(dur, cfg), flush=True)
    out = out.resolve()
    log.set_folder(out)
    print(f"OUTPUT_FOLDER: {out}", flush=True)
    log(f"=== prepare {src} (ai-clipper {__version__}) ===", echo=False)
    from .perf import profile_text
    log(profile_text(cfg))
    t0 = time.time()
    meta = get_video(src, out, cfg, start, end, force=a.force)
    if getattr(a, "campaign", None):
        meta["campaign"] = a.campaign
        write_json(out / "meta.json", meta)
    wav = extract_wav(meta, out, force=a.force)
    offset = meta["window"][0]
    log.progress("loudness", 0)
    loud = compute_loudness(wav, out, offset, force=a.force)
    trans = transcribe(wav, out, cfg, offset, meta["window"][1] - meta["window"][0], force=a.force)
    from .diarize import build_speakers
    from .signals import build_signals
    from .transcribe import all_words
    words = all_words(trans)
    spk = build_speakers(out, meta, cfg, words, wav, force=a.force)
    build_signals(out, meta, cfg, words, loud, wav, force=a.force, turns=(spk or {}).get("turns"))
    n_words = sum(len(s.get("words", [])) for s in trans["segments"])
    log.progress("done", 100, f"prepared in {int(time.time() - t0)}s")
    log(f"Prepared: {n_words} words, {len(loud['peaks'])} loud seconds. Folder: {out}")
    print(f"READY: {out}", flush=True)
    return out


def cmd_prepare(a) -> int:
    srcs = _sources(a.source)
    cfg = _cfg(a)
    folders = []
    for src in srcs:
        try:
            out = Path(a.out).expanduser() if a.out else None
            if out and len(srcs) > 1:
                # Probe inside the try: one private or removed link must not
                # stop the whole batch (#20).
                from .download import probe
                from .util import slugify
                out = out / slugify(probe(src)["title"])
            folders.append(prepare_one(src, a, cfg, out))
        except ClipperError as e:
            if len(srcs) == 1:
                raise
            print(f"FAILED: {src}\n{e}", flush=True)
    if len(srcs) > 1:
        print("BATCH_READY: " + json.dumps([str(f) for f in folders]))
    return 0 if folders else 1


def cmd_status(a) -> int:
    f = Path(a.folder).expanduser()
    p = read_json(f / "progress.json")
    if not p:
        print("No progress yet (still starting, or wrong folder).")
        return 0
    age = int(time.time() - p.get("time", time.time()))
    print(f"{p['stage']} {p['percent']}% {p.get('note', '')} (updated {age}s ago)")
    return 0


def cmd_transcript(a) -> int:
    from .diarize import load_transcript
    from .select import MARKS_LEGEND, chunk_lines, format_line, selection_rules, transcript_lines
    f = _folder(a.folder)
    cfg = _cfg(a, f)
    trans = load_transcript(f)
    loud = read_json(f / "loudness.json", {"peaks": []})
    meta = read_json(f / "meta.json", {})
    if not trans:
        raise ClipperError("No transcript yet. Run prepare first (it may still be running).")
    lines = transcript_lines(trans, loud, signals=read_json(f / "signals.json"))
    if not lines:
        raise ClipperError("The transcript is empty (no speech detected).")
    hours = lines[-1]["end"] >= 3600
    chunks = chunk_lines(lines, a.minutes)
    want = a.chunk
    if want in (None, "", "all"):
        idx = list(range(len(chunks)))
    else:
        k = int(want)
        if not 1 <= k <= len(chunks):
            raise ClipperError(f"Chunk {k} doesn't exist (there are {len(chunks)}).")
        idx = [k - 1]
    camp = cfg.get("campaign") or {}
    if want in (None, "", "all", "1"):
        print(f"# VIDEO: {meta.get('title')}")
        print(f"# Window: {fmt_time(meta['window'][0], hours)} - {fmt_time(meta['window'][1], hours)} | "
              f"{len(lines)} lines | {len(chunks)} chunk(s) of ~{a.minutes:g} min | "
              f"clip length {cfg['min_seconds']}-{cfg['max_seconds']}s | niche: {cfg.get('niche')}")
        if camp.get("name"):
            print(f"# CAMPAIGN: {camp['name']}")
        if camp.get("brief"):
            print("# BRIEF: " + " ".join(str(camp["brief"]).split()))
        if camp.get("banned_words"):
            print("# BANNED WORDS: " + ", ".join(camp["banned_words"]))
        if a.rules:
            print("#\n" + "\n".join("# " + r for r in selection_rules(cfg).splitlines()))
        from .taste import load, taste_section
        taste = taste_section(load(cfg), cfg.get("niche"))
        if taste:
            print("#\n" + "\n".join("# " + r for r in taste.splitlines()))
        print("# Times are seconds in the video as [mm:ss] / [h:mm:ss]. " + MARKS_LEGEND + ".")
        speakers = sorted({ln["speaker"] for ln in lines if ln.get("speaker")}, key=lambda s: int(s[1:]))
        if speakers:
            print(f"# Speakers (told apart by voice, may be imperfect): {', '.join(speakers)}. "
                  "A line starts with 'S2:' when the speaker changes.")
    for i in idx:
        ch = chunks[i]
        print(f"\n=== CHUNK {i + 1}/{len(chunks)}  [{fmt_time(ch[0]['start'], hours)} - {fmt_time(ch[-1]['end'], hours)}] ===")
        for j, ln in enumerate(ch):
            print(format_line(ln, hours, show_speaker=j == 0))
    return 0


def _dim(text: str) -> str:
    import os
    return f"\033[2m{text}\033[0m" if sys.stdout.isatty() and not os.environ.get("NO_COLOR") else text


def cmd_candidates(a) -> int:
    from .diarize import load_transcript
    from .select import SELECTION_RULES, candidate_record, generate_candidates, load_topics
    from .transcribe import all_words
    f = _folder(a.folder)
    log.set_folder(f)
    cfg = _cfg(a, f)
    trans = load_transcript(f)
    if not trans:
        raise ClipperError("No transcript yet. Run prepare first (it may still be running).")
    if a.k < 1:
        raise ClipperError("--k must be 1 or more.")
    loud = read_json(f / "loudness.json", {"peaks": []})
    meta = read_json(f / "meta.json", {})
    words = all_words(trans)
    topics = load_topics(f, trans, cfg)
    cands = generate_candidates(trans, loud, read_json(f / "signals.json"), cfg, k=a.k, topics=topics)
    recs = [candidate_record(c, words, a.context, a.after) for c in cands]
    write_json(f / "candidates.json", {"version": 1, "k": a.k, "min_seconds": cfg["min_seconds"],
                                       "max_seconds": cfg["max_seconds"], "topic_method": topics.get("method"),
                                       "candidates": recs})
    hours = (meta.get("window") or [0, 0])[1] >= 3600
    camp = cfg.get("campaign") or {}
    print(f"# VIDEO: {meta.get('title')}")
    print(f"# {len(recs)} candidate clips (best first) | clip length {cfg['min_seconds']}-{cfg['max_seconds']}s | "
          f"niche: {cfg.get('niche')}")
    if camp.get("name"):
        print(f"# CAMPAIGN: {camp['name']}")
    if camp.get("brief"):
        print("# BRIEF: " + " ".join(str(camp["brief"]).split()))
    if camp.get("banned_words"):
        print("# BANNED WORDS: " + ", ".join(camp["banned_words"]))
    if a.rules:
        print("#\n" + "\n".join("# " + r for r in SELECTION_RULES.format(
            min_s=cfg["min_seconds"], max_s=cfg["max_seconds"]).splitlines()))
    print("# score = signal/keyword score relative to this list (a clue, not a verdict). CONTEXT lines are\n"
          f"# NOT in the clip ({a.context:g} s before, {a.after:g} s after): use them to judge whether it stands alone.")
    for r in recs:
        tags = ("  " + ", ".join(r["fired"])) if r["fired"] else ""
        print(f"\n#{r['id']}  [{fmt_time(r['start'], hours)} - {fmt_time(r['end'], hours)}]  "
              f"{r['duration']:.0f}s  score {r['score']}{tags}")
        if r["context_before"]:
            print(_dim("  CONTEXT before: ..." + " ".join(f"[{fmt_time(s['t'], hours)}] {s['text']}"
                                                         for s in r["context_before"])))
        for s in r["sentences"] or [{"t": r["start"], "text": r["text"]}]:
            print(f"  [{fmt_time(s['t'], hours)}] {s['text']}")
        if r["context_after"]:
            print(_dim("  CONTEXT after: " + " ".join(f"[{fmt_time(s['t'], hours)}] {s['text']}"
                                                     for s in r["context_after"]) + "..."))
    print(f"\nSaved {f / 'candidates.json'}")
    return 0

# Command-line settings that change a render. Saved in render_args.json so the review page
# re-renders with the same settings (and unchanged clips stay cached).
RENDER_ARG_KEYS = ("performance", "model", "language", "reframe", "facecam_box", "gameplay_box",
                   "min_seconds", "max_seconds", "aspect", "no_burn", "no_variation", "headline", "zoom_punch",
                   "campaign", "account")


def _finish_render(f: Path, moments: list[dict], cfg: dict, a, extra_warn: list[str] | None = None) -> dict:
    from .accounts import account_dir, account_list
    from .diarize import load_transcript
    from .outputs import write_outputs
    from .render import render_clips
    from .select import snap_moments
    from .transcribe import all_words
    meta = read_json(f / "meta.json")
    trans = load_transcript(f)
    if not trans:
        raise ClipperError("No transcript.json in the folder. Run prepare first.")
    words = all_words(trans)
    accounts = account_list(cfg)
    n = getattr(a, "clips", None)
    from .taste import trim_prior
    prior = trim_prior(cfg)
    if any(prior):
        log(f"Using your typical trim from earlier review edits: start {prior[0]:+.1f}s, end {prior[1]:+.1f}s "
            "(see `profile --show`).")
    clean, warns = snap_moments(moments, words, cfg, meta["window"], n=n, prior=prior)
    warns = (extra_warn or []) + warns
    if len(accounts) > 1 and not (cfg.get("variation") or {}).get("enabled", True):
        warns.append("Variation is off, so every account gets an identical file. Don't post them to "
                     "several accounts, or render again without --no-variation.")
    for w in warns:
        log("WARNING: " + w)
    if not clean:
        raise ClipperError("No usable moments after checking lengths and overlaps.")
    write_json(f / "moments_final.json", clean)
    if getattr(a, "dry_run", False):
        for m in clean:
            when = " + ".join(f"{fmt_time(a)}-{fmt_time(b)}" for a, b in (m.get("segments") or [[m["start"], m["end"]]]))
            extra = (f", cold open {fmt_time(m['cold_open'][0])}" if m.get("cold_open") else "") \
                + (", loops" if m.get("loop") else "")
            print(f"{when} ({m['duration']:.0f}s{extra}) {m['score']} {m['title']}")
        return {"clips": clean}
    write_json(f / "render_args.json", {k: getattr(a, k) for k in RENDER_ARG_KEYS if getattr(a, k, None)})
    # Drop stale numbered clips (and their .srt) from an earlier render with different picks
    # (all of them with --force). With accounts, clips/ itself holds none; other accounts'
    # folders stay.
    from .util import slugify
    names = {f"{i:02d}_{slugify(m['title'], 40)}" for i, m in enumerate(clean, 1)}
    for d in [f / "clips"] + [f / "clips" / account_dir(x) for x in accounts]:
        keep = set() if (accounts and d == f / "clips") or getattr(a, "force", False) else names
        for old in [p for ext in ("*.mp4", "*.srt") for p in d.glob(ext)] if d.exists() else []:
            if old.stem not in keep:
                old.unlink()
    rendered = []
    for acct in accounts or [None]:
        if acct:
            log(f"--- account '{acct}': clips/{account_dir(acct)}/ ---")
        rendered += render_clips(meta, clean, words, f, cfg, force=getattr(a, "force", False), account=acct)
    data = write_outputs(f, meta, rendered, cfg, warns)
    where = f"{len(accounts)} account folders in {f / 'clips'}" if accounts else str(f / "clips")
    print(f"\nDONE: {len(rendered)} clips in {where}")
    for k, c in enumerate(rendered):
        i = k % len(clean) + 1
        if accounts and i == 1:
            print(f"  [{c['account']}] clips/{account_dir(c['account'])}/")
        when = " + ".join(f"{fmt_time(a)}-{fmt_time(b)}" for a, b in (c.get("segments") or [[c["start"], c["end"]]]))
        tight = f", tightened -{c['tightened_seconds']:.1f}s" if c.get("tightened_seconds", 0) >= 0.05 else ""
        tight += f", cold open +{c['cold_open_seconds']:.1f}s" if c.get("cold_open_seconds") else ""
        tight += ", loops" if c.get("loop") else ""
        print(f"  {i:02d}. [{c['score']}] {c['title']}  ({when}, {c['duration']:.0f}s{tight}, {c['reframe']}) - {c['reason']}")
    print(f"Subtitles: an .srt next to each clip in {f / 'clips'}")
    print(f"Review: {f / 'review.html'}")
    print(f"Queue:  {f / 'post_queue.csv'}")
    return data


def cmd_render(a) -> int:
    from .select import load_moments
    f = _folder(a.folder)
    log.set_folder(f)
    if getattr(a, "campaign", None):
        meta = read_json(f / "meta.json")
        meta["campaign"] = a.campaign
        write_json(f / "meta.json", meta)
    cfg = _cfg(a, f)
    mp = Path(a.moments) if a.moments else f / "moments.json"
    if not mp.is_absolute() and not mp.exists():
        mp = f / mp
    log(f"=== render {mp} (reframe {cfg['reframe']}) ===", echo=False)
    _finish_render(f, load_moments(mp), cfg, a)
    return 0


def cmd_select(a) -> int:
    from .select import load_topics, pick_moments
    f = _folder(a.folder)
    log.set_folder(f)
    cfg = _cfg(a, f)
    n = a.clips or int(cfg.get("clips_per_video", 5))
    mode = a.ai or (cfg.get("ai") or {}).get("provider") or "heuristic"
    from .diarize import load_transcript
    trans = load_transcript(f)
    loud = read_json(f / "loudness.json", {"peaks": []})
    topics = load_topics(f, trans, cfg) if mode == "heuristic" else None
    moments = pick_moments(trans, loud, cfg, n, mode, signals=read_json(f / "signals.json"), topics=topics)
    out = f / "moments.json"
    write_json(out, moments)
    print(f"Wrote {len(moments)} moments to {out}")
    return 0


def cmd_run(a) -> int:
    from .select import load_topics, pick_moments
    srcs = _sources(a.source)
    cfg = _cfg(a)
    n = a.clips or int(cfg.get("clips_per_video", 5))
    mode = a.ai or (cfg.get("ai") or {}).get("provider") or "heuristic"
    ok = 0
    for src in srcs:
        try:
            out = None
            if a.out:
                out = Path(a.out).expanduser()
                if len(srcs) > 1:
                    # Like cmd_prepare: batch output goes to one subfolder per
                    # video instead of silently using ./clips-output (#20).
                    from .download import probe
                    from .util import slugify
                    out = out / slugify(probe(src)["title"])
            f = prepare_one(src, a, cfg, out)
            from .diarize import load_transcript
            trans = load_transcript(f)
            loud = read_json(f / "loudness.json", {"peaks": []})
            moments = pick_moments(trans, loud, cfg, n * 2 if mode != "heuristic" else n, mode,
                                   signals=read_json(f / "signals.json"),
                                   topics=load_topics(f, trans, cfg) if mode == "heuristic" else None)
            write_json(f / "moments.json", moments)
            a.clips = n
            _finish_render(f, moments, cfg, a)
            ok += 1
        except ClipperError as e:
            if len(srcs) == 1:
                raise
            print(f"FAILED: {src}\n{e}", flush=True)
    return 0 if ok else 1


def cmd_review(a) -> int:
    from .review import serve
    f = _folder(a.folder)
    log.set_folder(f)
    serve(f, port=a.port, open_browser=not a.no_open)
    return 0


def cmd_profile(a) -> int:
    from . import taste
    cfg = _cfg(a)
    if a.reset:
        gone = taste.reset()
        print(f"Deleted your taste profile ({len(gone)} file(s) in {taste.profile_dir()})." if gone
              else f"No taste profile to delete ({taste.profile_dir()}).")
        print("The edits.jsonl files inside your clip folders were left alone.")
        return 0
    if not taste.log_path().exists():
        print(f"No review edits recorded yet ({taste.log_path()}). Use the review editor "
              "(`review <folder>`) to approve, reject or adjust clips.")
        return 0
    prof = taste.build(cfg)
    print(f"Taste profile: {taste.prefs_path()}")
    print(taste.summary_text(prof))
    if not taste.pcfg(cfg)["enabled"]:
        print("Learning is OFF (taste.enabled: false): nothing new is recorded or used.")
    section = taste.taste_section(prof, cfg.get("niche"))
    if section:
        print("\nWhat the AI sees when picking moments:\n" + section)
    return 0


def cmd_bench(a) -> int:
    from .bench import (
        compare_results,
        default_cases_dir,
        describe_picks,
        format_compare,
        format_table,
        results_path,
        run_bench,
    )
    cfg = _cfg(a)
    # The benchmark measures selection itself: one user's learned taste must not change it.
    cfg["taste"] = {**(cfg.get("taste") or {}), "enabled": False}
    cases = Path(a.cases).expanduser().resolve() if a.cases else default_cases_dir()
    work = Path(a.work).expanduser().resolve() if a.work else cases.parent / ".work"
    mode = (a.ai or (cfg.get("ai") or {}).get("provider") or "heuristic").lower()
    if a.k < 1:
        raise ClipperError("--k must be 1 or more.")
    old = None
    if a.compare:
        old = read_json(Path(a.compare).expanduser())
        if not old or "cases" not in old:
            raise ClipperError(f"{a.compare} isn't a benchmark results file.")
    mdir = Path(a.moments_dir).expanduser().resolve() if a.moments_dir else None
    results = run_bench(cases, work, cfg, mode, a.k, moments_dir=mdir, force=a.force)
    out = results_path(work)
    write_json(out, results)
    print(f"\nBENCHMARK ({mode}, k={a.k}, clip length {cfg['min_seconds']:g}-{cfg['max_seconds']:g}s)")
    print(format_table(results))
    print("\nPicks:\n" + describe_picks(results))
    if old:
        print(f"\nCompared with {a.compare}:")
        print(format_compare(compare_results(results, old), results, old))
    print(f"\nResults: {out}")
    return 0


def cmd_frame(a) -> int:
    import cv2
    f = _folder(a.folder)
    meta = read_json(f / "meta.json")
    t = parse_time(a.at) if a.at else (meta["window"][0] + meta["window"][1]) / 2
    cap = cv2.VideoCapture(meta["video"])
    cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
    ok, img = cap.read()
    cap.release()
    if not ok:
        raise ClipperError("Couldn't read a frame at that time.")
    h, w = img.shape[:2]
    for k in range(1, 20):
        frac = k / 20
        major = k % 2 == 0
        col = (0, 255, 255) if major else (0, 160, 160)
        th = 2 if major else 1
        x, y = int(w * frac), int(h * frac)
        cv2.line(img, (x, 0), (x, h), col, th)
        cv2.line(img, (0, y), (w, y), col, th)
        if major:
            lab = f"{frac:.1f}"
            cv2.putText(img, lab, (x + 4, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 4)
            cv2.putText(img, lab, (x + 4, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
            cv2.putText(img, lab, (4, y - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 4)
            cv2.putText(img, lab, (4, y - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
    out = f / "frame_grid.jpg"
    # imencode+tofile instead of imwrite: imwrite silently fails on non-ASCII
    # paths on Windows, and its return value was ignored, so a failed save
    # printed "Saved ..." anyway.
    ok, buf = cv2.imencode(".jpg", img)
    saved = False
    if ok:
        try:
            buf.tofile(str(out))
            saved = True
        except OSError:
            saved = False
    if not saved:
        raise ClipperError(f"Couldn't save the frame image to {out}. Check the folder is writable.")
    print(f"Saved {out} (frame at {fmt_time(t)}). Gridlines every 0.05; labels every 0.1.")
    print("Read off the facecam's left, top, width and height as fractions, e.g. --facecam-box 0.70,0.02,0.28,0.30")
    return 0


def _analytics_root(a, cfg: dict) -> Path:
    root = a.root or (cfg.get("analytics") or {}).get("root") or "clips-output"
    return Path(root).expanduser().resolve()


def cmd_analytics_import(a) -> int:
    from .analytics import import_export
    cfg = _cfg(a)
    root = _analytics_root(a, cfg)
    s = import_export(Path(a.file).expanduser(), a.platform, root, cfg)
    print(f"Imported {s['rows']} {s['platform']} posts ({s['new']} new, {s['updated']} updated): "
          f"{s['matched']} matched to clips under {root}, {len(s['unmatched'])} unmatched.")
    if s["unmatched"]:
        print("\nUnmatched (link by hand: clipper_cli.py analytics link <row-id> <clip file>):")
        for r in s["unmatched"]:
            when = (r.get("published") or "")[:10]
            print(f"  {r['row_id']}  {when}  {(r.get('title') or r.get('url') or '')[:70]}")
            for c in r.get("candidates") or []:
                print(f"      maybe {c['file']} (similarity {c['score']:.2f})")
    print(f"\nSaved to {s['store']}. See `clipper_cli.py analytics report`.")
    return 0


def cmd_analytics_link(a) -> int:
    from .analytics import link
    rec = link(a.row_id, a.clip_file, _cfg(a))
    print(f"Linked {rec['row_id']} ({rec['platform']}: {(rec.get('title') or '')[:60]}) -> {rec['clip']['file']} "
          f"in {rec['clip']['folder']}")
    return 0


def cmd_analytics_report(a) -> int:
    from .analytics import build_report, load_store
    cfg = _cfg(a)
    print(build_report(load_store(cfg), cfg, top=a.top))
    return 0


# -------------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="clipper_cli.py", description="Clipsmith: long video -> captioned 9:16 clips")
    ap.add_argument("--version", action="version", version=f"ai-clipper {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p, clips=True):
        p.add_argument("--campaign", help="campaign name (./campaigns/<name>.yaml)")
        p.add_argument("--performance", choices=["auto", "lite", "normal"],
                       help="lite = lighter settings for weak computers (auto detects them)")
        p.add_argument("--model", help="whisper model: tiny, base, small, medium, large-v3")
        p.add_argument("--language", help="spoken language code, e.g. en")
        p.add_argument("--reframe", choices=["face", "blur", "split"])
        p.add_argument("--facecam-box", help="split mode: left,top,width,height fractions")
        p.add_argument("--gameplay-box", help="split mode: left,top,width,height fractions")
        p.add_argument("--min-seconds", type=float)
        p.add_argument("--max-seconds", type=float)
        p.add_argument("--aspect", choices=["9:16", "4:5", "1:1"],
                       help="output shape: 9:16 (1080x1920, default), 4:5 (1080x1350) or 1:1 (1080x1080)")
        p.add_argument("--no-burn", action="store_true",
                       help="don't burn captions into the video (the .srt next to each clip is still written)")
        p.add_argument("--no-variation", action="store_true", help="turn off anti-spam variation")
        p.add_argument("--headline", choices=["on", "off"], help="hook headline at the top for the first seconds")
        p.add_argument("--zoom-punch", choices=["auto", "off"], help="quick zoom-ins on emphasised moments")
        p.add_argument("--force", action="store_true", help="redo cached steps")
        if clips:
            p.add_argument("--clips", type=int, help="number of clips")

    p = sub.add_parser("check", help="check dependencies")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("probe", help="show title, duration and time estimate without downloading")
    p.add_argument("source")
    p.add_argument("--start")
    p.add_argument("--end")
    common(p)
    p.set_defaults(func=cmd_probe)

    p = sub.add_parser("prepare", help="download, extract audio, transcribe, loudness")
    p.add_argument("source", help="URL, local video file, or a .txt file with one link per line")
    p.add_argument("--out", help="output folder (default ./clips-output/<title>)")
    p.add_argument("--start", help="only this part: start time (e.g. 1:00:00)")
    p.add_argument("--end", help="only this part: end time (e.g. 2:30:00)")
    common(p)
    p.set_defaults(func=cmd_prepare)

    p = sub.add_parser("status", help="show progress of a running prepare/render")
    p.add_argument("folder")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("transcript", help="print the compact transcript for picking moments")
    p.add_argument("folder")
    p.add_argument("--chunk", help="chunk number to print (1-based) or 'all' (default)")
    p.add_argument("--minutes", type=float, default=10.0, help="chunk size in minutes (default 10)")
    p.add_argument("--rules", action="store_true", help="also print the selection rules")
    common(p)
    p.set_defaults(func=cmd_transcript)

    p = sub.add_parser("candidates", help="shortlist of strong clip windows to judge (for long videos)")
    p.add_argument("folder")
    p.add_argument("--k", type=int, default=30, help="how many candidates (default 30)")
    p.add_argument("--context", type=float, default=15.0, help="seconds of context shown before each (default 15)")
    p.add_argument("--after", type=float, default=10.0, help="seconds of context shown after each (default 10)")
    p.add_argument("--rules", action="store_true", help="also print the selection rules")
    common(p, clips=False)
    p.set_defaults(func=cmd_candidates)

    p = sub.add_parser("select", help="pick moments without Claude (heuristic or external LLM)")
    p.add_argument("folder")
    p.add_argument("--ai", help="heuristic, groq, gemini or openai")
    common(p)
    p.set_defaults(func=cmd_select)

    p = sub.add_parser("render", help="render clips from moments.json")
    p.add_argument("folder")
    p.add_argument("--moments", help="moments JSON file (default <folder>/moments.json)")
    p.add_argument("--dry-run", action="store_true", help="only show the snapped times")
    p.add_argument("--account", action="append", metavar="NAME",
                   help="render a separate, slightly different version for this account (repeat it)")
    common(p)
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("run", help="standalone: prepare + select + render in one go")
    p.add_argument("source")
    p.add_argument("--out")
    p.add_argument("--start")
    p.add_argument("--end")
    p.add_argument("--ai", help="heuristic, groq, gemini or openai")
    p.add_argument("--account", action="append", metavar="NAME",
                   help="render a separate, slightly different version for this account (repeat it)")
    common(p)
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("review", help="open the review page as an editor: adjust clips and re-render")
    p.add_argument("folder")
    p.add_argument("--port", type=int, help="port on 127.0.0.1 (default: review.port, 0 = any free port)")
    p.add_argument("--no-open", action="store_true", help="don't open the browser, just print the link")
    p.set_defaults(func=cmd_review)

    p = sub.add_parser("profile", help="show or reset what Clipsmith learned from your review edits")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--show", action="store_true", help="print the profile (the default)")
    g.add_argument("--reset", action="store_true", help="delete the profile and its edit log")
    p.set_defaults(func=cmd_profile)

    p = sub.add_parser("bench", help="score moment selection against hand-picked moments (bench/cases)")
    p.add_argument("--cases", help="folder of benchmark cases (default bench/cases)")
    p.add_argument("--work", help="where prepared cases and results go (default bench/.work)")
    p.add_argument("--ai", help="heuristic, groq, gemini, openai, file (score --moments-dir files), "
                                "or candidates (score the candidate shortlist)")
    p.add_argument("--k", type=int, default=5, help="score the top k picks per case (default 5)")
    p.add_argument("--moments-dir", help="with --ai file: folder of <case>.json or <case>/moments.json")
    p.add_argument("--compare", help="an older results-*.json to show changes against")
    common(p, clips=False)
    p.set_defaults(func=cmd_bench)

    p = sub.add_parser("analytics", help="import platform analytics exports and see what performed")
    asub = p.add_subparsers(dest="analytics_cmd", required=True)
    q = asub.add_parser("import", help="import a CSV/XLSX/JSON/ZIP you exported from TikTok, YouTube or Instagram")
    q.add_argument("file")
    q.add_argument("--platform", choices=["tiktok", "youtube", "instagram"],
                   help="which platform the export is from (detected from the columns when left out)")
    q.add_argument("--root", help="folder holding your clip folders (default ./clips-output)")
    q.set_defaults(func=cmd_analytics_import)
    q = asub.add_parser("link", help="match an imported row to a clip by hand")
    q.add_argument("row_id", help="row ID shown by `analytics import` / `analytics report`")
    q.add_argument("clip_file", help="the rendered clip, e.g. clips-output/<video>/clips/01_title.mp4")
    q.set_defaults(func=cmd_analytics_link)
    q = asub.add_parser("report", help="top and bottom clips, and which features go with retention and shares")
    q.add_argument("--top", type=int, default=5, help="how many top/bottom clips to show (default 5)")
    q.set_defaults(func=cmd_analytics_report)

    p = sub.add_parser("frame", help="save a screenshot with a grid (to find split-screen boxes)")
    p.add_argument("folder")
    p.add_argument("--at", help="time, e.g. 12:30")
    p.set_defaults(func=cmd_frame)
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    a = ap.parse_args(argv)
    try:
        return a.func(a) or 0
    except ClipperError as e:
        print(f"\nERROR: {e}", file=sys.stderr, flush=True)
        log(f"ERROR: {e}", echo=False)
        return 2
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        return 130
