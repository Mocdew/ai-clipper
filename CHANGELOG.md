# Changelog

All notable changes to this project are documented here. Versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

- Faster setup with uv: `setup_env.py` creates the venv and installs packages with
  [uv](https://docs.astral.sh/uv/) when it's on PATH (or after `--install-uv`, which puts it
  in the data folder), else with pip as before (`--no-uv` forces pip). An existing venv is
  upgraded in place, and setup falls back to pip if uv fails. Versions are pinned in
  `scripts/requirements.lock` (all platforms; re-pin with `setup_env.py --lock`); yt-dlp
  is always updated to the newest. Same venv location and `check` output.
- Docker image: `docker build -t clipsmith .` then
  `docker run --rm -v "$PWD:/work" clipsmith run "<url>" --clips 5 --ai heuristic`.
  CI builds it (not pushed) and runs setup with uv on all three OSes.
- Tests: `python3 tests/run_tests.py` runs every `tests/test_*.py` (pytest when installed,
  else each file as a script; `--coverage` prints coverage of `scripts/clipper`). CI uses it,
  so new test files run automatically. New unit tests for select.py, captions.py, render.py,
  outputs.py and util.py; `test_caption_presets.py` no longer needs pytest. Dev-only tools
  are in `scripts/requirements-dev.txt`. Lint now uses ruff's default rules plus import
  order and bugbear (`ruff.toml`).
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
