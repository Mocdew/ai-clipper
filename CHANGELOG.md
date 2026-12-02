# Changelog

All notable changes to this project are documented here. Versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

- New `bench` command: scores moment selection (heuristic, an LLM provider, or moments.json
  files made by Claude with `--ai file --moments-dir`) against hand-picked moments in
  `bench/cases/`. Reports precision@k, recall@k, hook error and length compliance, saves
  `bench/.work/results-<time>.json`, and `--compare` highlights regressions. Two synthetic
  cases run offline in CI.

- Preserve completed LLM selections when a later transcript chunk hits an HTTP error, retrying transient responses before falling back to heuristic selection.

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
