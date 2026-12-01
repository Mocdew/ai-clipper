# Contributing to Clipsmith

Thanks for helping. Clipsmith is MIT-licensed and contributions of every size are welcome:
bug reports, docs fixes, new reframe modes, caption styles, LLM providers, translations.

## Ground rules

- Be kind. See the [Code of Conduct](CODE_OF_CONDUCT.md).
- Never commit videos, clips, transcripts or campaign briefs (`.gitignore` already blocks
  the usual ones). Test with the synthetic video `tests/e2e_test.py` generates.
- Everything must keep working **locally and for free**. Paid APIs can be optional extras,
  never requirements.
- Keep Mac, Windows and Linux working. Paths with spaces are a supported case.

## Getting set up

1. Fork the repo and clone your fork.
2. Install Python 3.10+, ffmpeg with libass, and (optional) deno. See the README's
   Requirements table.
3. Create the environment:

   ```
   python3 scripts/setup_env.py
   ```

4. Run the end-to-end test (creates a 3-minute synthetic video and renders it in every mode):

   ```
   python3 tests/test_caches.py
   python3 tests/e2e_test.py
   ```

   Add `--lite` to test lite mode, `--keep` to look at the output afterwards.

5. Try the plugin from your checkout in Claude Code:

   ```
   claude --plugin-dir .
   ```

## Where things live

| Path | What it does |
|---|---|
| `scripts/clipper_cli.py` | Entry point; re-launches itself inside the private venv |
| `scripts/setup_env.py` | Dependency checks and venv setup (stdlib only) |
| `scripts/clipper/download.py` | yt-dlp downloads, time ranges, batch links |
| `scripts/clipper/transcribe.py` | Whisper (mlx-whisper / faster-whisper) with word timing |
| `scripts/clipper/select.py` | Moment picking: heuristic and OpenAI-compatible LLMs |
| `scripts/clipper/render.py` | Face / blur / split reframing with ffmpeg + OpenCV |
| `scripts/clipper/captions.py` | Word-by-word animated ASS captions |
| `scripts/clipper/outputs.py` | `review.html`, `post_queue.csv`, `captions.txt` |
| `scripts/clipper/perf.py` | Hardware detection and lite mode |
| `skills/`, `commands/` | Claude Code skill and slash commands |
| `antigravity/` | Antigravity CLI skills |
| `config.default.yaml` | Every setting, commented |

## Making a change

1. Open an issue first for anything bigger than a small fix, so we can agree on the approach.
2. Create a branch: `git checkout -b fix/short-description`.
3. Keep the change focused. Match the existing style (plain functions, type hints,
   no new heavy dependencies without discussion).
4. Run `python3 tests/e2e_test.py` and, if you touched the manifests,
   `claude plugin validate .`.
5. If you changed behaviour users see, update `README.md` and `CHANGELOG.md`.
6. Open a pull request using the template.

## Good first issues

Look for the `good first issue` label. Ideas that are always welcome:

- New caption styles (fonts, colours, positions) in `captions.py`
- More LLM providers in `select.py` (anything OpenAI-compatible is a few lines)
- Better heuristics for picking moments without an AI
- Docs: screenshots, GIFs, translations of the README

## Releasing (maintainers)

Bump the version in `.claude-plugin/plugin.json`, `.antigravity-plugin/plugin.json` and
`gemini-extension.json`, add a `CHANGELOG.md` entry, then tag `vX.Y.Z` and publish a
GitHub release.
