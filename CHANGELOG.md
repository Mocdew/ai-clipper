# Changelog

All notable changes to this project are documented here. Versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

- Audio-first downloads: for links over 20 minutes, `prepare` downloads only the audio
  (`meta.json` has `"video": null`, `"video_mode": "deferred"`). `render` then downloads just
  the parts the clips use (each part ±2 s, close parts merged) into `sections/`, cached by
  link + range + `max_height`, maps clip times onto those files (checked against the audio, so
  an early keyframe cut can't shift captions), and logs the saving. `frame` downloads a few
  seconds; scene cuts are skipped until the video exists. Falls back to one full download if a
  site can't download parts. New setting `download: auto|full|sections`.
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
