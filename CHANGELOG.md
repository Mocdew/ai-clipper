# Changelog

All notable changes to this project are documented here. Versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

- Per-account versions: `render --account <name>` (repeatable) or `accounts: [a, b]` in
  `clipper.yaml` / a campaign renders every clip once per account into `clips/<account>/`.
  The variation seed includes the account, so zoom, caption size/position, caption variant
  and hashtag order differ, plus a ±2% colour/brightness shift (`variation.color_jitter`)
  and start/end moved by up to ±0.2 s without cutting a word (`variation.trim_jitter`).
  The account is part of the render fingerprint. `post_queue.csv` has a new `account`
  column and `review.html` groups clips by account.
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
