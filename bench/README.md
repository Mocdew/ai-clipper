# Moment-selection benchmark

Measures whether moment selection gets better or worse. Each case is a video plus the
moments a human picked as clip-worthy; `bench` runs selection on every case and scores the
picks against those moments.

Run it from the repo root with the venv python (see the main README):

```
python3 scripts/clipper_cli.py bench                       # selection from your config (default: heuristic)
python3 scripts/clipper_cli.py bench --ai groq --k 5       # an LLM provider (needs GROQ_API_KEY)
python3 scripts/clipper_cli.py bench --compare bench/.work/results-20261201-120000.json
```

| Flag | What it does |
|---|---|
| `--cases DIR` | folder of cases (default `bench/cases`) |
| `--work DIR` | where prepared cases and results go (default `bench/.work`) |
| `--ai MODE` | `heuristic`, `groq`, `gemini`, `openai`, `file`, or `candidates` (scores the unsnapped candidate shortlist: use a large `--k` such as 30 and read its recall, the ceiling for anything that judges the list) |
| `--k N` | score the top N picks per case (default 5) |
| `--moments-dir DIR` | with `--ai file`: folder of `<case>.json` or `<case>/moments.json` |
| `--compare OLD.json` | print the change against an earlier results file; regressions are marked |
| `--model`, `--min-seconds`, `--max-seconds`, `--performance`, `--force` | same as `prepare` |

## Metrics

A pick **hits** a gold moment when their overlap is at least 30% of their combined span
(IoU >= 0.3). Picks are snapped to word boundaries and trimmed to k first, exactly as `render`
would do.

- **P@k (precision):** share of the returned top-k picks that hit a gold moment.
- **R@k (recall):** share of gold moments hit by at least one pick.
- **hook err:** median distance in seconds between a matched pick's start and the gold
  `hook_at`. Lower is better. Snapping adds 0.3 s of padding before the first word, so a
  perfect start shows about 0.3 s.
- **length ok:** share of picks between `min_seconds` and `max_seconds`.

The AVERAGE row is the mean over cases (cases with no value for a metric are left out).
Each run writes `bench/.work/results-<time>.json` (settings, git commit, every pick) and
`bench/.work/<case>/bench_picks-<mode>.json`. `--compare` marks a metric as a REGRESSION when
it gets worse by more than rounding noise (0.05 s for hook error).

## Adding a real case

1. Make a folder `bench/cases/<case-name>/` with a `labels.json`:

   ```json
   {
     "source": "https://www.youtube.com/watch?v=...",
     "start": null,
     "end": null,
     "niche": "podcast",
     "gold": [
       {"start": "12:04", "end": "12:41", "hook_at": "12:06", "note": "the 'you're fired' story"},
       {"start": 1503.5, "end": 1540.0, "hook_at": 1503.5, "note": "loud argument about money"}
     ]
   }
   ```

   - `source`: a link, or a path to a video file (relative paths are read from the case folder).
   - `start` / `end`: optional, only use part of the video (same as `prepare --start/--end`).
   - `gold`: the moments you'd clip, in seconds or `m:ss` / `h:mm:ss` **of the original
     video** (also when `start` is set). `hook_at` is where the hook line starts; it defaults
     to `start`. `note` is for people only.
2. Pick gold moments by watching the video, before you look at what the selector picks, and
   include every moment you'd actually post (not just the ones you expect it to find).
3. Run `bench`. The first run downloads and transcribes the video into `bench/.work/<case>/`;
   later runs reuse it (changing `--model` or the language transcribes again).

**Never commit videos or transcripts.** Only `labels.json` goes in git; `bench/.work/` is
gitignored. Only add videos you have permission to use.

## Scoring Claude's picks (`--ai file`)

1. `python3 scripts/clipper_cli.py bench --ai file --moments-dir my-moments` prepares every
   case and lists the moment files that are missing.
2. For each case, have the agent read `clipper_cli.py transcript "bench/.work/<case>"` and write
   its moments.json to `my-moments/<case>.json` (the usual moments format).
3. Run the same command again to score them.

## Synthetic cases

`synthetic-*` cases have `"source": "synthetic"`: they use the same made-up transcript as
`tests/e2e_test.py` (with optional `"synthetic": {"seconds": 180, "loud": [[60, 70]]}` for
length and loud seconds), so they run with no network, ffmpeg or Whisper. They check that the
benchmark works, not how good selection is on real videos.
