<p align="center">
  <img src="assets/logo-256.png" alt="Clipsmith logo" width="120">
</p>

# Clipsmith

**Turn any long video into a week of Shorts, Reels and TikToks, with one command.**

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![CI](https://github.com/Mocdew/ai-clipper/actions/workflows/ci.yml/badge.svg)](https://github.com/Mocdew/ai-clipper/actions/workflows/ci.yml)
[![GitHub stars](https://img.shields.io/github/stars/Mocdew/ai-clipper?style=social)](https://github.com/Mocdew/ai-clipper)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)
[![Discord](https://img.shields.io/badge/Discord-join-5865F2?logo=discord&logoColor=white)](https://discord.gg/fg2UJSKNzs)

<p align="center">
  <img src="assets/demo.gif" alt="Clipsmith demo: one command turns a long video into captioned vertical clips" width="300">
</p>

Paste a podcast, interview or stream VOD. Clipsmith finds the best moments, frames them vertically and burns in word-by-word captions. It's free and open source, it runs on your own computer, and it adds no watermark and needs no subscription or upload. It works inside Claude Code, Antigravity CLI and Gemini CLI, or on its own.

*(Formerly AI Clipper. Install commands and settings are unchanged.)*

Make 5 clips from a YouTube video:

```
/ai-clipper:clip https://www.youtube.com/watch?v=... 5
```

Claude reads the transcript and picks the moments itself, so there's **no API key and no
subscription**. Everything else runs free on your own computer: yt-dlp downloads,
Whisper transcribes with word-level timing (mlx-whisper on the GPU of Apple Silicon Macs,
faster-whisper elsewhere), OpenCV finds faces, and ffmpeg renders.

You get:

- `clips/01_<title>.mp4`, ... at 1080x1920, 30 fps, with word-by-word animated captions
  (or 1080x1350 / 1080x1080, see [Feed sizes and .srt captions](#feed-sizes-and-srt-captions))
- `clips/01_<title>.srt`, ...: the same captions as a subtitle file, for the platforms' own
  caption upload
- `review.html`: double-click it to watch every clip, see why it was picked, copy captions,
  and tick a pre-posting checklist
- `post_queue.csv`: file, caption, hashtags, platform and a suggested post time for each post
  (import it into a scheduler like Postiz or Buffer)
- `captions.txt`: all captions, copy-paste friendly
- `run_log.txt`: what happened

> **Only clip content you have permission to use**, such as videos from a clipping
> campaign (Whop Content Rewards, Vyro, Discord clipping agencies) or your own content.

---

## Requirements

| | Mac | Windows | Linux |
|---|---|---|---|
| [Claude Code](https://code.claude.com) (or Antigravity CLI, see below) | yes | yes | yes |
| Python 3.10+ | `brew install python@3.12` | `winget install Python.Python.3.12` | `sudo apt install python3 python3-venv` |
| ffmpeg **with libass** (captions) | `brew install ffmpeg-full` | `winget install Gyan.FFmpeg` | `sudo apt install ffmpeg` |
| deno (YouTube downloads, optional) | `brew install deno` | `winget install DenoLand.Deno` | `curl -fsSL https://deno.land/install.sh \| sh` |

Mac note: Homebrew's plain `ffmpeg` formula is built without libass and can't burn in
captions. Install `ffmpeg-full`; Clipsmith finds it automatically even though Homebrew
doesn't put it on your PATH.

Apple Silicon Macs (M1 and newer) transcribe on the Mac's GPU with mlx-whisper, about 4x
faster than the CPU. Setup installs it automatically. An NVIDIA GPU on Windows/Linux is
also detected automatically (CUDA, float16). Otherwise Whisper runs on the CPU (int8).
To force the CPU, set `whisper_device: cpu` in `clipper.yaml`.

Disk: the Python environment is ~1 GB, the "small" Whisper model ~500 MB (downloaded once).

## Install

In Claude Code:

```
/plugin marketplace add Mocdew/ai-clipper
/plugin install ai-clipper@ai-clipper
```

Then run the one-time setup, which checks Python and ffmpeg, tells you the exact install
command for anything missing, and installs the Python packages into a private environment
in your user data folder (not inside the plugin, so updates don't wipe it):

```
/ai-clipper:setup
```

Setup uses [uv](https://docs.astral.sh/uv/) when it's installed (much faster), otherwise
pip; both install the pinned versions in `scripts/requirements.lock`. To add uv just for
Clipsmith (into its data folder): `python3 scripts/setup_env.py --install-uv`.

### Docker

Prefer a container? The image has Python, ffmpeg with libass, deno and the packages
ready. It runs the standalone CLI, so pick moments with `--ai heuristic` (or an LLM
provider, see [Running without Claude](#running-without-claude-standalone)):

```
docker build -t clipsmith .
docker run --rm -v "$PWD:/work" clipsmith run "<url>" --clips 5 --ai heuristic
```

Clips land in `./clips-output`. A local file works too if it's in the current folder
(`run "my video.mp4"`). Add `-v clipsmith-models:/opt/clipsmith/models` to keep the Whisper
model between runs. The container uses the CPU (no GPU passthrough).

### Antigravity CLI (Google's Gemini agent)

Gemini CLI was replaced by Antigravity CLI (`agy`). The same repo installs there as a
native plugin:

```
agy plugin install https://github.com/Mocdew/ai-clipper
```

Then, in an `agy` session, run the setup and clip:

```
/ai-clipper-setup
/ai-clipping https://www.youtube.com/watch?v=... 5
/ai-clipper-campaign acme-podcast
```

Everything else in this README applies; where it says `/ai-clipper:clip`, use
`/ai-clipping` (or just ask: *"make 5 shorts from <link>"*), and Gemini picks the moments
instead of Claude.

### Gemini CLI (legacy)

If you still have Gemini CLI (e.g. through Gemini Code Assist for enterprise):

```
gemini extensions install https://github.com/Mocdew/ai-clipper
```

Then ask *"set up Clipsmith"* once, and *"make 5 shorts from <link>"*.

## Usage

```
/ai-clipper:clip <video-url-or-file> [number-of-clips] [anything else in plain English]
```

Run it from the folder where you want the clips; output goes to `./clips-output/<video-title>/`.

**1. Podcast or interview** (follows the speaker's face):

```
/ai-clipper:clip https://www.youtube.com/watch?v=XXXXXXXXXXX 6
```

**2. Gaming stream with a facecam** (facecam on top, gameplay below):

```
/ai-clipper:clip https://www.twitch.tv/videos/123456789 8 gaming split screen, facecam is top right, only 1:00:00 to 2:30:00
```

**3. Campaign mode** (follows a brief, adds required tags, avoids banned words):

```
/ai-clipper:campaign acme-podcast
```

Paste the campaign brief when asked. It's saved to `./campaigns/acme-podcast.yaml`. Then:

```
/ai-clipper:clip https://youtu.be/XXXXXXXXXXX 5 campaign: acme-podcast, 45 seconds max
```

You can also just ask: *"clip this video into 5 shorts: <url>"*. The skill triggers on its own.

More extras Claude understands: `blur` (full frame over a blurred background),
`fast` (smaller Whisper model), `at least 30 seconds`, a local file path instead of a URL,
or a `.txt` file with one link per line to clip several videos in one go.

### Tighter clips and joined moments

Clipsmith cuts filler words ("um", "uh", and "you know" / "I mean" between pauses) and
shortens pauses longer than 0.45 s inside every clip, and the captions follow the cuts.
`review.html` shows how much each clip was tightened. To turn it off or change the word list,
add a `tighten:` section to `clipper.yaml` (see `config.default.yaml`):

```yaml
tighten:
  enabled: false
```

When the setup and the payoff of a moment are far apart, Claude can join up to 3 parts of
the video into one clip (for example a question at 12:40 and its answer at 14:05). It only
does this when the joined clip still makes sense on its own. In `moments.json` such a clip
has a `segments` list:

```json
{"start": 760.0, "end": 861.0, "segments": [[760.0, 776.5], [845.0, 861.0]], "title": "...", ...}
```

### Editing clips in the browser (review)

Opening `review.html` by double-clicking shows the clips read-only. To fix clips, run
`review` (or ask Claude to *"open the review editor"*):

```
python3 "<plugin>/scripts/clipper_cli.py" review "clips-output/<name>"
```

It starts a small web server on your own computer only (`127.0.0.1`, with a random secret in
the link) and opens the review page as an editor. For each clip you can:

- move the start and end (±0.5 s, ±2 s, or click a word in the transcript strip under the
  clip), with an optional *Snap to sentence*; for a joined clip, adjust or remove each part;
- preview the new times on the source video, see which words are in, out, or cut by
  tightening;
- approve or reject it (with a reason: weak hook, needs context, boring, wrong crop, other)
  and add a note; rejected clips are left out of `post_queue.csv` and `captions.txt`;
- edit the title, headline and post captions;
- adjust (±0.5 s) or remove a clip's cold open, and turn its loop ending on or off (when
  `cold_open` / `loop_endings` are on).

*Re-render changed clips* renders only what changed (everything else comes from the render
cache) with the same settings as the last render (reframe, `--aspect`, `--headline`, `--no-burn`,
campaign, ...). Edits are saved to `moments.json` (the
version from before the session is kept as `moments.prev.json`) and logged in `edits.jsonl`
in the clip folder. Press Ctrl+C in the terminal to stop the server. Set `review.port` in
`clipper.yaml` for a fixed port.

### Hook headline

Many shorts open with a few words at the top ("He quit on day one") to make people stay.
Turn it on with `--headline on`, by asking Claude for a headline, or in `clipper.yaml`:

```yaml
headline:
  enabled: true
  seconds: 3.0          # how long it stays on screen
  box_color: "#E11D48"  # white text on this box
```

Claude writes a short curiosity hook for each clip (the `headline` field in `moments.json`);
without one, the clip's title is used. It is burned in with the captions (no extra render
pass), wraps to at most 2 lines, and fades out. Font, size, colours and position are under
`headline:` in `config.default.yaml`.

### Zoom punch-ins

Clips get a quick, smooth zoom-in (about 12%) when the speaker gets loud, raises their
voice, says something strong ("never", "insane", a "!") or the room laughs or claps. At most
one every 4 seconds, never in the first second, and in split mode only the facecam zooms.
Turn them off with `--zoom-punch off` or `zoom_punch: off` in `clipper.yaml`.

### Cold opens and loop endings (optional)

Two optional tricks, both off by default. Turn them on in `clipper.yaml`:

```yaml
cold_open: auto      # start some clips with their best line, then cut back to the beginning
loop_endings: auto   # let some clips end where they flow back into their first line
```

- **Cold open:** when a clip's best line is more than 5 s in but the clip needs its setup,
  Claude can add `"cold_open": [start, end]` (2-6 s). The clip opens with that line, cuts
  back to the start and plays in full, so the line is heard twice (the clip gets 2-6 s longer).
- **Loop ending:** for a clip marked `"loop": true`, the end moves to a nearby sentence end
  followed by a pause (preferring endings like a question or "and he said...") and the
  padding around the clip is trimmed to 0.1 s before / 0.15 s after (faded out), so when the
  video replays, the last frame cuts cleanly into the first.

### Feed sizes and .srt captions

Clips are 9:16 (1080x1920) by default. For feed posts, ask for *"4:5"* or *"square"*, or
pass `--aspect 4:5` (1080x1350) or `--aspect 1:1` (1080x1080) to `render`. Face tracking,
blur, split screen, zoom and caption position all adapt to the shape. To make it your
default, put it in `clipper.yaml` (keep the quotes):

```yaml
aspect: "4:5"
```

Every clip also gets an `.srt` next to it with the same timing as the burned-in captions
(filler cuts and joined parts included), at most 2 lines of 42 characters. Upload it as the
platform's own captions. If you'd rather not have captions burned into the video at all,
say *"no captions on the video"* or pass `--no-burn` (`captions: {burn: false}` in
`clipper.yaml`); the `.srt` is still written.

### Self-check after rendering

Every render ends with an automatic check of each finished clip: black or frozen picture,
long silences, loudness (clips are normalised to -16 LUFS, the level TikTok, Reels and Shorts
play at; `video.normalize_audio`), picture and sound of the same length, captions (the first
one within 0.5 s, at most 2 lines on screen, in sync with the `.srt`, restarting after a cold
open), the face cut off by the crop in face mode, banned words, and words your campaign must
show (`required_terms`). Problems are printed with a suggested fix, saved in `qa.json` and
shown on `review.html`. Nothing is changed or deleted. Skip it with `--no-qa`, re-check with
`python3 scripts/clipper_cli.py qa <folder>`, and tune the limits under `qa:` in
`clipper.yaml`.

### Learning your taste from review edits

When you approve, reject or adjust clips in the review editor, Clipsmith learns from it,
on your computer only:

- new clips' start/end are moved by your typical adjustment before they snap to sentences
  (at most 1.5 s, and only after at least 3 reviewed clips);
- when Claude (or `--ai groq|gemini|openai`) picks moments, it sees a short *"This user's
  taste"* note: the clip length you approve, your most common reject reasons, and a few
  approved and rejected clips (title + first line + reason).

**What is stored and where:** every editor save is appended to `edits.jsonl` in the clip
folder and to `profile/edits.jsonl` in Clipsmith's data folder (see *Where things live*
below), and summed up in `profile/preferences.json`. That is clip titles, first lines, your
reasons and notes, times, the video's title and link/path, and a few numbers about each clip.
Nothing is uploaded. `clipper_cli.py profile --show` prints it; `profile --reset` deletes
the profile (the per-folder `edits.jsonl` files stay). Turn it off with `taste: {enabled:
false}` in `clipper.yaml`.

### Finding the facecam box numbers (split mode)

Boxes are `[left, top, width, height]` as fractions of the frame (0 to 1). The easy way:
say *"facecam is top right"* and Claude takes a screenshot with a grid and reads the numbers
off it. To do it yourself:

```
python3 "<plugin>/scripts/clipper_cli.py" frame "clips-output/<name>" --at 10:00
```

Open `frame_grid.jpg` (lines every 0.05, labels every 0.1) and read the facecam's left
edge, top edge, width and height. Example for a cam in the top-right corner:
`0.72, 0.02, 0.27, 0.30`. Save it in a `clipper.yaml` in your working folder so you don't
need it again:

```yaml
reframe: split
split:
  facecam_box: [0.72, 0.02, 0.27, 0.30]
  gameplay_box: [0.0, 0.0, 1.0, 1.0]
  facecam_share: 0.35
```

## Settings

Defaults live in [`config.default.yaml`](config.default.yaml), every setting commented
in plain English. To change one, create `clipper.yaml` in the folder you work from and copy
just the lines you want to change. Campaign files override both.

### Long videos: a candidate shortlist

For videos over about 30 minutes Claude doesn't read every line first. It runs
`clipper_cli.py candidates "<folder>"`, which lists the ~30 strongest clip windows (scored
with the signal map and the words, with near-duplicates removed and no more than 30% of the
list from any tenth of the video), each with 15 s of context before and 10 s after, and
saves them to `candidates.json`. Claude judges those and still reads any part of the
transcript it wants. Windows that change subject halfway lose points: sentences are compared
with a small local embedding model ([all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2),
Apache-2.0, 23 MB, downloaded once with a checksum; word overlap is used instead in lite mode
or if it can't load). Set `candidates.topic_model` in `clipper.yaml` to change this.

### Letting Claude see the video

`clipper_cli.py frames "<folder>" --ids 3,7,12` (candidate ids), `--at 12:30,45:10-46:00`
(times or ranges) or `--clip clips/01_name.mp4` (a rendered clip) saves small contact sheets
in `<folder>/frames/`: 6 frames spread across the window in a 3x2 grid, each labelled with its
time, at most 1600 px wide. Claude looks at the sheets of its best candidates and marks down
black or static screens, slideshows, other people's watermarks, an empty frame where the
speaker should be, or gameplay where nothing happens. Sheets are cached.

## Signal map

While preparing, Clipsmith also writes `signals.json` in the clip folder: per-second talking
speed, voice pitch, loudness, laughter / applause / cheering / music, and scene cuts with a
motion level. They become marks in the transcript (`😂 LAUGH`, `👏 APPLAUSE`, `⚡ FAST`,
`↑ PITCH`, `✂ CUT`) and feed the no-AI heuristic. Everything runs on your computer. The sound
recognizer is [CED-tiny](https://huggingface.co/mispeech/ced-tiny) (Apache-2.0, 7 MB), downloaded
once into the data folder and checked against a fixed checksum; if it can't be used, laughter is
read from the transcript as before. Turn signals on or off one by one under `signals:` in
`clipper.yaml`.

## Who is speaking

Clipsmith also tells the voices apart while preparing (`speakers.json`), so the transcript
reads `S1: ...` / `S2: ...` when the speaker changes and rapid back-and-forth is marked
`⇄ BACK-AND-FORTH`. It uses the [WeSpeaker ResNet34](https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34)
voice model (Apache-2.0, 27 MB, downloaded once and checksum-checked) on ONNX Runtime, which
is already installed with Whisper: no extra install, account or token. It takes about 2 minutes
per hour of speech on a recent laptop and is off in lite mode. Set `diarization: off` to skip
it, or `speakers: 2` (any number) if it mixes people up.

In face mode the speaker labels also steer the camera: Clipsmith finds every face with the
small [YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet)
model (MIT, 0.2 MB, downloaded once), works out whose mouth moves while each person talks,
frames that person, pans smoothly and cuts when the speaker changes to someone across the
room. During rapid back-and-forth between two people it stacks both faces (top and bottom).
Settings under `face:` (`detector`, `max_pan_speed`, `two_speaker`).

## Weak or older computers (lite mode)

Clipsmith checks the computer on every run. On a machine without an Apple Silicon or
NVIDIA GPU that has 4 or fewer CPU threads (or 8 GB RAM or less with 4 or fewer cores), it
switches to **lite** mode automatically:

- Whisper `base` with greedy decoding (beam 1) and one CPU core left free
- Whisper and ffmpeg run at low priority, so the computer stays usable
- 720p downloads, and face tracking checks one frame per second with the simpler detector
  (the biggest face, no speaker-aware camera)
- Clips are encoded on the graphics chip (Intel Quick Sync, AMD or NVIDIA) when it works,
  otherwise with a faster x264 preset
- No laughter/applause model and no motion signal (laughter is read from the transcript)
- No speaker labels (`diarization: on` turns them back on)
- No zoom punch-ins

The trade-off: captions can have a few more transcription mistakes, and face-tracked clips
are a little softer (cropped from 720p). `probe` and `check` say which mode is active. To
choose it yourself, say "lite mode" / "my PC is slow" to Claude, pass `--performance lite`
or `--performance normal`, or put `performance: lite` (or `normal`) in `clipper.yaml`. Any
setting in `clipper.yaml` (for example `max_height: 1080`) overrides the lite value.

## Speed tips

- **Long VODs:** use a time range (`only 1:00:00 to 2:30:00`): only that part is
  downloaded and transcribed.
- **Smaller model:** say `fast` (uses Whisper `base`). `small` is the default; `medium`
  is more accurate but ~3x slower.
- **NVIDIA GPU:** detected automatically, often 5-10x faster transcription.
- **Slow computer:** see lite mode above (`--performance lite`).
- **Re-runs are cached:** download, transcription and finished clips are reused. Ask for
  different clips from the same video and only the rendering runs again.
- Rough timing (Apple M2, `small`, measured): on the Mac's GPU, transcription takes about a
  tenth of the video's length (a 34-min video: 3 min). On a CPU it's roughly a third to
  two thirds (34-min video: 11-24 min, slower when the computer is low on memory). The
  first GPU run also downloads the model once (~480 MB). Rendering takes ~10-30 s per clip.
  Downloads depend on your connection and the site.

## Running without Claude (standalone)

```
python3 scripts/clipper_cli.py run "<url-or-file>" --clips 5 --ai heuristic
python3 scripts/clipper_cli.py run "<url-or-file>" --clips 5 --ai groq      # needs GROQ_API_KEY
python3 scripts/clipper_cli.py run "<url-or-file>" --clips 5 --ai gemini    # needs GEMINI_API_KEY
python3 scripts/clipper_cli.py run "<url-or-file>" --clips 5 --ai openai    # needs OPENAI_API_KEY
```

`heuristic` uses loudness, laughter, applause, pitch, talking speed, strong words and speech
density, with no AI (weights in `HEURISTIC_WEIGHTS` at the top of `scripts/clipper/select.py`).
The LLM modes use any OpenAI-compatible endpoint through plain HTTP; set `ai.model` or
`ai.base_url` in `clipper.yaml` to use another model or a local server (Ollama, LM Studio).
They pick like an editor would, in three steps: score a shortlist of candidates on a rubric
(hook, stands alone, payoff, emotion, fits the brief), compare close calls head to head
(asked in both orders, so the model's bias towards the first option doesn't count), then a
critic tries to break each pick and fixes or replaces it. Every score and note is saved in
`judged.json`. That's about 10-25 requests per video; `--selection oneshot` (or
`ai.selection: oneshot`) uses the older single request per part of the transcript.
Step by step: `prepare`, `transcript` (or `candidates` for long videos), `select`, `render`.
See `clipper_cli.py --help`.

## Analytics import (which clips actually performed)

Export your analytics from the platform yourself, then import the file. Clipsmith never logs
in to, scrapes, or calls the API of TikTok, YouTube or Instagram; it only reads the file you
give it.

```
python3 "<plugin>/scripts/clipper_cli.py" analytics import "~/Downloads/Table data.csv"
python3 "<plugin>/scripts/clipper_cli.py" analytics link yt-1a2b3c4d "clips-output/<video>/clips/03_title.mp4"
python3 "<plugin>/scripts/clipper_cli.py" analytics report
```

Each row is matched to one of your rendered clips by its caption or title (fuzzy, against
`clips.json` and `post_queue.csv` in every folder under `./clips-output`, or `--root`), with
the posting date as a tie-breaker. Rows it can't match with confidence are listed with an ID
for `analytics link`. `analytics report` shows the top and bottom clips on each platform and
which clip features (length, seconds tightened, joined parts, reframe mode, signal-map
features) go with completion rate and shares per view. It says "not enough data" below 30
posts (`analytics.min_samples`).

| Platform | Where to export | Columns read (first match wins) |
|---|---|---|
| YouTube | Studio > Analytics > Advanced mode > Content > Export current view > CSV (a .zip; import the .zip or the `Table data.csv` inside) | `Content` (video ID), `Video title`, `Video publish time`, `Duration`, `Views`, `Average view duration`, `Average percentage viewed (%)`, `Likes`, `Shares`, `Comments added`, `Subscribers gained` |
| TikTok | TikTok Studio (desktop) > Analytics > Content > Export (CSV or XLSX), or the `user_data_tiktok.json` from "Download your data" (likes only) | `Video title` / `Video name`, `Video link`, `Post time`, `Video views` / `Total views`, `Average watch time`, `Watched full video`, `Likes`, `Shares`, `Comments`, `New followers`, `Saves` |
| Instagram | Meta Business Suite > Insights > Content > Export data (CSV) | `Post ID`, `Description`, `Publish time`, `Permalink`, `Duration (sec)`, `Views` / `Plays` / `Impressions`, `Reach`, `Likes`, `Shares`, `Comments`, `Follows`, `Saves` |

These column names come from the platforms' help pages and third-party guides, not from
verified export files, and the platforms rename columns often. The platform is detected from
the headers (or use `--platform`). If a column isn't found, the error lists the columns in your
file; map them in `clipper.yaml`:

```yaml
analytics:
  columns:
    tiktok:
      views: "Video Views"
      completion_rate: ["Watched full video", "Full watch rate"]
```

**What is stored, and where:** one record per imported post in
`<data folder>/profile/analytics.json` (macOS `~/Library/Application Support/ai-clipper`,
Windows `%LOCALAPPDATA%\ai-clipper`, Linux `~/.local/share/ai-clipper`): the post's title,
link, publish time and metrics, the matched clip's file and folder, and that clip's features.
Nothing leaves your computer. To start over, delete that file. Set `analytics.store` to keep a
separate file per project.

## Why Clipsmith never posts for you

Clipsmith does **not** upload, post, log into accounts, or drive a browser, and it won't.

- Bot or automated posting is the fastest way to get clipping accounts flagged, shadowbanned
  or banned, and campaigns don't pay for views on banned accounts.
- The official posting APIs (TikTok Content Posting API, Instagram Graph API, YouTube Data
  API) need an approved developer app, and unapproved apps can only post privately.

Post manually from your phone, or import `post_queue.csv` into a scheduler such as
[Postiz](https://postiz.com) or [Buffer](https://buffer.com) that posts through approved
integrations.

## Rules that keep you paid

1. **Follow the brief.** Use the campaign's required @mentions and hashtags, length and
   topics. Save the brief with `/ai-clipper:campaign` so every clip follows it.
2. **Only clip content you're permitted to clip.** Campaign videos or your own content.
   Unpermitted clips get copyright strikes and aren't paid.
3. **Don't post the same file to multiple accounts.** Duplicate uploads get flagged as spam
   and often disqualified. Render separate versions if a campaign allows several accounts.
4. **Vary your captions.** Every clip gets 3 caption variants, slightly different caption
   size/position and a tiny zoom, and hashtags in a different order on each post. Keep it
   that way (`variation.enabled: true`).
5. **Check before posting.** Open `review.html`: hook in the first 2 seconds, no
   watermark, required tags present, follows the brief.

### Caption presets

Use `captions: {preset: minimal}` in `clipper.yaml` for smaller mixed-case text
with a thin outline. Choose `boxed` for a semi-transparent background or
`bold` for the existing defaults. Explicit caption settings, such as
`captions: {preset: boxed, font_size: 58}`, take precedence over the preset.

To color the important words differently from the rest, set
`captions: {keyword_color: "#00E5FF", keywords: [money, free]}`: numbers and
the listed words (whole words, case-insensitive) get `keyword_color`, while
the word being spoken still gets the karaoke `highlight_color`. Empty
`keyword_color` (the default) turns the feature off, so existing captions
look exactly as before.

## Troubleshooting

| Problem | Fix |
|---|---|
| `STATUS: NOT READY` | Run `/ai-clipper:setup` and follow the steps it prints. |
| "can't burn in captions (built without libass)" | Mac: `brew install ffmpeg-full`. Windows: the Gyan build has it. Linux: distro ffmpeg has it. |
| Download failed | Update yt-dlp: re-run `/ai-clipper:setup`. YouTube also needs `deno`. Check the video isn't private, members-only or still live. |
| Out of memory while transcribing | Say `fast` or use `--model base` (or `tiny`). |
| Computer freezes or is very slow while clipping | Use lite mode: `--performance lite` or `performance: lite` in `clipper.yaml`. |
| Captions in the wrong language | Set `language: en` (or your language code) in `clipper.yaml`. |
| Face mode shows a blurred background | Faces were found in under 30% of frames (gameplay, B-roll), so it fell back to blur. Use split mode for streams. |
| Clip cut too early or too late | Run `review` and nudge it in the browser, ask Claude to adjust it, or edit `moments.json` and render again. Times snap to word and sentence boundaries. |
| Self-check flags a clip | Each problem comes with a fix (move the start/end, try `--reframe blur`, ...). Render again, or ignore it if the clip looks fine. `--no-qa` skips the check. |
| Windows: path with spaces | Supported; keep quotes around paths if you run commands yourself. |
| Plugin updated, packages outdated | `check` says "re-run setup"; run `/ai-clipper:setup`. |

Where things live: outputs in `./clips-output/`; the Python environment in
`~/Library/Application Support/ai-clipper` (Mac), `%LOCALAPPDATA%\ai-clipper` (Windows) or
`~/.local/share/ai-clipper` (Linux); set `AI_CLIPPER_HOME` to move it.

## Development

```
claude plugin validate .
agy plugin validate --strict .     # Antigravity manifest (.antigravity-plugin/plugin.json)
python3 tests/run_tests.py         # every unit test file (tests/test_*.py); add --coverage
python3 tests/test_signals.py      # or one file on its own
python3 tests/e2e_test.py          # run with the venv python, see the file header
ruff check scripts tests           # lint (rules in ruff.toml)
```

Run the tests with the venv python (see [CONTRIBUTING.md](CONTRIBUTING.md)). Test tools
(pytest, coverage, ruff) are optional and listed in `scripts/requirements-dev.txt`.

### Benchmarking moment selection

`bench` scores moment selection against moments a human picked, so you can tell whether a
change to selection made it better or worse:

```
python3 scripts/clipper_cli.py bench --ai heuristic --k 5
python3 scripts/clipper_cli.py bench --ai groq --compare bench/.work/results-<time>.json
python3 scripts/clipper_cli.py bench --ai file --moments-dir my-moments/   # moments.json made by Claude
python3 scripts/clipper_cli.py bench --ai candidates --k 30   # recall of the candidate shortlist
```

It prints precision@k, recall@k, hook error and length compliance per case, writes
`bench/.work/results-<time>.json`, and with `--compare` marks regressions. Two synthetic
cases run offline; add real ones by hand. See [bench/README.md](bench/README.md).

## Community

Join the [Clipsmith Discord](https://discord.gg/fg2UJSKNzs) to get help, share clips you
made and hear about new features first.

## Contributing

Pull requests are welcome: bug fixes, caption styles, reframe modes, LLM providers,
docs and translations. Start with [CONTRIBUTING.md](CONTRIBUTING.md) and look for issues
labelled `good first issue`. Please follow the [Code of Conduct](CODE_OF_CONDUCT.md) and
report security problems privately as described in [SECURITY.md](SECURITY.md).

## Support the project

Clipsmith is free and stays free. If it earns you money from clipping campaigns, you can
support development with the **Sponsor** button at the top of the GitHub page.

## License

MIT, see [LICENSE](LICENSE). You can use, modify and sell work made with it, including
commercially. Uses yt-dlp, faster-whisper, OpenCV and ffmpeg under their
own licenses.
