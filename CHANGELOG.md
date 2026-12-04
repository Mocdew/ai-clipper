# Changelog

All notable changes to this project are documented here. Versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

- Judge + critic selection. Standalone LLM modes (`--ai groq|gemini|openai`) now score the
  candidate shortlist with a rubric (hook, standalone, payoff, emotion, brief fit; weighted
  total), break close scores with pairwise comparisons asked in both orders (a win counts only
  when both orders agree), and run a critic that keeps, fixes or replaces each pick (up to 2
  rounds). Results go to `judged.json`. `ai.selection` / `--selection oneshot` keeps the old
  one-request mode. The skill's step 2 follows the same three phases, and
  `candidates --rules` prints the rubric and critic questions. `bench` records the selection
  style.
- New `candidates` command for long videos: a shortlist of ~30 strong, distinct clip windows
  (`--k`), each printed with its score, the signals that fired, and 15 s of context before
  and 10 s after (`--context`, `--after`); saved to `candidates.json`. Near-duplicates are
  removed (non-maximum suppression) and no more than 30% of the list comes from any tenth of
  the video. Windows that change topic halfway are penalised, using a small local sentence
  embedding model (all-MiniLM-L6-v2, 23 MB, downloaded once with a checksum) or word overlap
  in lite mode; cached in `topics.json`. New `candidates.topic_model` setting. The heuristic
  picker now picks from this list, and the skill judges it instead of the full transcript for
  videos over ~30 minutes. `bench --ai candidates` measures the list's recall.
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
