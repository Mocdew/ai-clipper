# Changelog

All notable changes to this project are documented here. Versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

- Document how to start `prepare` in the background on Bash and PowerShell when the
  output folder does not exist yet.
- README: clearer wording on what is sent to the AI, Docker example keeps the Whisper model
  between runs, and mentions of topic checks, the long-video shortlist, time estimates,
  output size and `niche:`. The guide now explains `niche:`.
- Preserve completed LLM selections when a later transcript chunk hits an HTTP error,
  retrying transient responses before falling back to heuristic selection.

## [0.5.0] - 2026-12-05

- README rewritten in plain language around what you can do; the detailed reference moved
  to `docs/GUIDE.md`.
- Faster setup with uv: `setup_env.py` creates the venv and installs packages with
  [uv](https://docs.astral.sh/uv/) when it's on PATH (or after `--install-uv`, which puts it
  in the data folder), else with pip as before (`--no-uv` forces pip). An existing venv is
  upgraded in place, and setup falls back to pip if uv fails. Versions are pinned in
  `scripts/requirements.lock` (all platforms; re-pin with `setup_env.py --lock`); yt-dlp
  is always updated to the newest. Same venv location and `check` output.
- Docker image: `docker build -t clipsmith .` then
  `docker run --rm -v "$PWD:/work" clipsmith run "<url>" --clips 5 --ai heuristic`.
  CI builds it (not pushed) and runs setup with uv on all three OSes.
- Post-render self-check. After rendering, every clip is checked for black or frozen
  picture, long silence, loudness, clipping, picture/sound length, the expected length and
  size (joined, tightened, cold-open and loop clips included), captions (first caption within
  0.5 s, at most 2 lines on screen, inside the clip, `.srt` in step with the burned captions,
  restarting after a cold open), the face cut off by the crop in face mode, banned words and
  the new `campaign.required_terms`. Problems print with a suggested fix and go to `qa.json`,
  `clips.json` and `review.html`. New `qa <folder>` command, `--no-qa` flag and `qa:`
  settings; cached per clip. The skill looks at contact sheets of the finished clips
  (`frames --clip`) before reporting.
- Clips are loudness-normalised to -16 LUFS (`video.normalize_audio`, on by default).
- Face mode records how often the face sticks out of the crop (`face_cutoff` in
  `clips.json`).
- New `frames` command: contact sheets for the AI to look at. `--ids 3,7` (from
  `candidates.json`), `--at 12:30,45:10-46:00` or `--clip clips/01_x.mp4` saves
  `<folder>/frames/<name>.jpg` with 6 timestamped frames in a 3x2 grid (max 1600 px wide,
  JPEG quality 80), cached in `frames/index.json`, and warns about black frames. The skill
  looks at the sheets of its top candidates before scoring them.
- Judge + critic selection. Standalone LLM modes (`--ai groq|gemini|openai`) now score the
  candidate shortlist with a rubric (hook, standalone, payoff, emotion, brief fit; weighted
  total), break close scores with pairwise comparisons asked in both orders (a win counts only
  when both orders agree), and run a critic that keeps, fixes or replaces each pick (up to 2
  rounds). Results go to `judged.json`. `ai.selection` / `--selection oneshot` keeps the old
  one-request mode. The skill's step 2 follows the same three phases, and
  `candidates --rules` prints the rubric and critic questions. `bench` records the selection
  style.
- Speaker-aware face framing: face mode finds faces with OpenCV's YuNet model (FaceDetectorYN,
  MIT, 0.2 MB, downloaded once with a checksum), links them into tracks across frames, and
  frames whoever is talking: mouth movement is matched with the word timings and, with
  diarization, each speaker label is mapped to the face whose mouth moves while they talk.
  The choice is held for `min_shot_seconds`; the camera follows with a smoothed path (dead
  zone, `face.max_pan_speed`) and cuts instead of panning when the speaker changes to
  someone far away. Rapid back-and-forth between two people stacks both faces top/bottom
  (`face.two_speaker: auto|off`, tall formats only). Works on joined, tightened and cold-open
  clips (faces are mapped onto the clip timeline). Falls back to the Haar path with a one-line
  log when the model can't be used; lite mode keeps the Haar path (`face.detector: haar`).
  The detector, its version and the clip's speaker labels are part of the render fingerprint.
- Speaker diarization: `prepare` writes `speakers.json` (who speaks when) using a WeSpeaker
  ResNet34 voice model (ONNX, Apache-2.0, 27 MB, downloaded once with a checksum; runs on
  ONNX Runtime, which is already installed) and numpy clustering that estimates the number
  of speakers. No torch, no Hugging Face token. The transcript shows `S2: ...` when the
  speaker changes, `signals.json` gets a `turn_rate` series (speaker changes per minute), and
  rapid exchanges are marked `⇄ BACK-AND-FORTH` and score in the heuristic. New settings
  `diarization: auto|on|off` (auto skips lite mode) and `speakers:` (known count).
  `transcript.json` is never changed: speaker labels are merged in when it's read.
- New `candidates` command for long videos: a shortlist of ~30 strong, distinct clip windows
  (`--k`), each printed with its score, the signals that fired, and 15 s of context before
  and 10 s after (`--context`, `--after`); saved to `candidates.json`. Near-duplicates are
  removed (non-maximum suppression) and no more than 30% of the list comes from any tenth of
  the video. Windows that change topic halfway are penalised, using a small local sentence
  embedding model (all-MiniLM-L6-v2, 23 MB, downloaded once with a checksum) or word overlap
  in lite mode; cached in `topics.json`. New `candidates.topic_model` setting. The heuristic
  picker now picks from this list, and the skill judges it instead of the full transcript for
  videos over ~30 minutes. `bench --ai candidates` measures the list's recall.
- Learning from review edits: each save in the review editor also records the clip's
  features (length, parts, cold open / loop, words per second, first line, hook question /
  number, judge rubric when present, signal-map averages); `edits.jsonl` is now format v2.
  The edits are aggregated across runs into `<data folder>/profile/preferences.json`
  (typical start/end adjustment, approved length, reject reasons per niche, 10-20 short
  examples). `snap_moments` applies the typical adjustment as a prior (capped at ±1.5 s, not
  to hand-set times), and `transcript` and the LLM prompt get a "This user's taste" section.
  New `profile [--show|--reset]` command and `taste:` settings. Everything stays local; the
  benchmark ignores the profile.
- Review editor: `clipper_cli.py review <folder> [--port 0] [--no-open]` serves `review.html`
  from a local server (127.0.0.1 only, secret token in the link) and turns it into an editor:
  nudge start/end (±0.5 s / ±2 s, or click a transcript word), snap to sentence, adjust or
  remove the parts of a joined clip, adjust or remove a cold open, toggle a loop ending,
  preview on the source video, approve/reject with a reason, edit title, headline and post
  captions, then *Re-render changed clips* (unchanged
  clips come from the render cache). Edits go to `moments.json` (previous version kept as
  `moments.prev.json`) and an append-only `edits.jsonl`. Rejected clips are left out of
  `post_queue.csv`. Renders save their command-line settings in `render_args.json` so
  re-renders match. New `review:` settings. Opening `review.html` directly stays read-only.
- Tests: `python3 tests/run_tests.py` runs every `tests/test_*.py` (pytest when installed,
  else each file as a script; `--coverage` prints coverage of `scripts/clipper`). CI uses it,
  so new test files run automatically. New unit tests for select.py, captions.py, render.py,
  outputs.py and util.py. The pytest-only test files (caption presets, caption keywords,
  batch, post queue CSV, regressions) are unittest now and run without pytest. Dev-only tools
  are in `scripts/requirements-dev.txt`. Lint now uses ruff's default rules plus import
  order and bugbear (`ruff.toml`).
- Auto zoom punch-ins: a quick, smooth zoom-in (1.0 to 1.12x in 0.25 s, held, eased back)
  on loudness / raised-voice peaks and laughter / applause / cheering from `signals.json`,
  and on strong words, `!` and CAPS in the transcript, mapped onto the clip's timeline after
  filler cuts and joined segments. At most one per 4 s and none in the first second. Part of
  the same ffmpeg filtergraph (zoompan) in face, blur and split mode (split zooms only the
  facecam). New `zoom_punch: auto|off` setting and `--zoom-punch`; off in lite mode. The
  punch-in times are part of the render fingerprint and listed in `clips.json`.
- Hook headline overlay: an optional headline at the top of each clip for its first seconds
  (white text on a coloured box, at most 2 lines, fades out), from the moment's new
  `"headline"` field or its title. Burned in from the same .ass file as the captions (no
  extra ffmpeg pass), with the same size/position variation. New `headline:` settings (off
  by default) and `--headline on|off`; shown in `review.html` and `clips.json`.
- Cold open (`cold_open: auto`, off by default): a moment can add `"cold_open": [start, end]`,
  a 2-6 s line from inside the clip that plays first, then a hard cut to the clip's start
  (the line is heard twice). Snapped to word boundaries; ignored with a warning when it is
  outside the clip, in its first 3 s, or can't be 2-6 s. Rendered as one more joined part;
  captions show the line twice, with a new caption line after the cut.
- Loop endings (`loop_endings: auto`, off by default): a moment with `"loop": true` ends at the
  best sentence end within 3 s that is followed by a pause (preferring a question, a colon or
  "...said"), with 0.1 s padding before the first word and a 0.15 s faded-out tail after the
  last, so the clip replays seamlessly.
- The selection rules (`transcript --rules`, the LLM prompt) describe these fields only when
  the setting is on.
- Export formats: every clip gets `clips/<name>.srt` (built from the same remapped words as the
  burned captions, so it stays in sync on tightened and joined clips; 1-2 lines, max 42
  characters). New `aspect: "9:16" | "4:5" | "1:1"` setting and `--aspect` flag (1080x1920,
  1080x1350, 1080x1080): face crop, blur, split, zoom and caption layout adapt, and the size is
  part of the render cache key. New `captions.burn` setting and `--no-burn` flag render without
  burned-in captions (the .srt is still written). `clips.json` and `review.html` show the size
  and the .srt path.
- Analytics import: `analytics import <export>` reads the CSV/XLSX/JSON you export from YouTube
  Studio, TikTok Studio or Meta Business Suite (no logins, scraping or APIs), detects the
  platform from the headers, matches rows to clips by caption/title and date, and stores
  views, watch time, completion, likes, shares, comments, follows and the clip's features
  (length, seconds tightened, joined parts, reframe mode, signal features) in
  `<data folder>/profile/analytics.json`. `analytics link` fixes unmatched rows by hand;
  `analytics report` shows top/bottom clips per platform and feature correlations (only with
  30+ posts). New `analytics:` settings, including `analytics.columns` for renamed columns.
- Tighter clips: filler words (um, uh, erm, and "you know" / "I mean" / "sort of" / "kind of"
  between pauses) and pauses longer than `tighten.max_pause` are cut inside each clip, in the
  same single ffmpeg pass, with 10 ms audio fades at each splice. Captions are remapped to
  the new timeline. New `tighten:` settings; `clips.json`, `review.html` and the render
  summary show the seconds saved.
- Multi-segment clips: a moment can join up to 3 parts of the video with
  `"segments": [[start, end], ...]`. Each part is snapped to sentence boundaries, parts that
  touch are merged, and the total is kept within min/max. Overlap checks use the parts.
  The skill and the LLM prompt explain when to join parts.
- Signal map: `prepare` now writes `signals.json` with per-second speech rate, pitch
  (z-score and range), energy, laughter / applause / cheering / music from a small local
  audio model (CED-tiny ONNX, 7 MB, downloaded once with a checksum, falls back to the
  transcript text), and scene cuts + motion from ffmpeg `scdet`. Each signal is cached on its
  own and can be turned off under `signals:`; lite mode skips the audio model and motion.
- Transcript marks `👏 APPLAUSE`, `⚡ FAST`, `↑ PITCH`, `✂ CUT`, and model-detected `😂 LAUGH`.
- The heuristic picker uses the new signals; all its weights live in `HEURISTIC_WEIGHTS`.
- New `bench` command: scores moment selection (heuristic, an LLM provider, or moments.json
  files made by Claude with `--ai file --moments-dir`) against hand-picked moments in
  `bench/cases/`. Reports precision@k, recall@k, hook error and length compliance, saves
  `bench/.work/results-<time>.json`, and `--compare` highlights regressions. Two synthetic
  cases run offline in CI.
- Add bold, minimal and boxed caption presets with per-setting overrides.
- Fix `post_queue.csv` cells starting with `@`, `=`, `+` or `-` showing `#NAME?` or being
  evaluated as formulas in Excel; such cells now start with `'` (#22).

- Renamed to **Clipsmith** (formerly AI Clipper). Plugin ID, install commands and the data folder are unchanged.
- Open-source community files: contributing guide, code of conduct, security policy,
  issue and pull request templates, CI checks, sponsor links.

## [0.4.0]

- Lite mode for weak or older computers (smaller Whisper model, low priority, hardware
  encoding, 720p).

## [0.3.0]

- Antigravity CLI and Gemini CLI support.

## [0.2.0]

- Transcription on the Apple Silicon GPU with mlx-whisper.

## [0.1.0]

- Initial release as a Claude Code plugin.
