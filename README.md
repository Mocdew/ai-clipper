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

Give Clipsmith a podcast, interview or stream. It finds the best moments, turns them into
vertical clips, and adds captions that light up word by word. You get clips ready to post.

- **Free and open source.** No subscription, no watermark, no API key.
- **Runs on your own computer.** Downloading, transcribing and editing all happen locally,
  and your video files are never uploaded. Only the transcript (and sometimes a few still
  frames) goes to the AI that picks the moments, and nothing at all in the no-AI mode.
- **Works inside Claude Code**, Antigravity CLI and Gemini CLI, or on its own.

*(Formerly AI Clipper. Install commands and settings are unchanged.)*

> **Only clip videos you have permission to use**: your own content, or videos from a
> clipping campaign (Whop Content Rewards, Vyro, Discord clipping agencies).

---

## Get started in 3 steps

**1. Install it** (in Claude Code):

```
/plugin marketplace add Mocdew/ai-clipper
/plugin install ai-clipper@ai-clipper
```

**2. Run the setup once.** It checks your computer and tells you exactly what to install if
anything is missing:

```
/ai-clipper:setup
```

**3. Make clips.** Paste a link (or a video file) and say how many clips you want:

```
/ai-clipper:clip https://www.youtube.com/watch?v=... 5
```

Or just ask in your own words: *"make 5 shorts from this video: <link>"*.

Your clips appear in a `clips-output` folder in the folder you ran it from.

## What you can do

### Make clips from anything
- **YouTube, Twitch, Kick and more**, or a video file on your computer.
- **Several videos at once:** give it a `.txt` file with one link per line.
- **Just part of a long stream:** say *"only 1:00:00 to 2:30:00"* and only that part is
  downloaded and processed.
- **Multi-hour streams:** for videos over about 30 minutes it first shortlists the ~30
  strongest moments from across the whole video, and the AI judges those.
- **Know how long it'll take:** before downloading, it tells you the video's length and
  roughly how long clipping will take.
- **Say what you want in plain English:** *"45 seconds max"*, *"at least 30 seconds"*,
  *"gaming split screen, facecam is top right"*, *"blur"*, *"fast"*.

### Get clips that look good
- **The AI picks the best moments.** It reads the whole video, scores the strongest moments
  for hook, payoff and emotion, then double-checks each pick and swaps out weak ones.
- **It hears the room.** Laughter, applause, raised voices and fast talking all help it
  find moments that land.
- **It looks at the video too,** so it skips black screens, slideshows and boring frames.
- **Clips stay on one topic.** Moments that change subject halfway through are passed over.
- **The camera follows whoever is talking.** In a two-person podcast it switches between
  people, and during fast back-and-forth it shows both faces, one above the other.
- **Streams with a facecam** get facecam on top, gameplay below.
- **No dead air.** "Um", "uh" and long pauses are cut out automatically.
- **Zoom punch-ins:** a quick zoom when someone gets loud, says something strong, or the
  room laughs.
- **Joined moments:** when a question and its answer are far apart, one clip can join them.
- **Even volume:** every clip is set to -16 LUFS, the loudness TikTok, Reels and Shorts
  expect.

### Style it your way
- **Caption styles:** bold (default), minimal or boxed, plus your own colours, and key words
  in a different colour.
- **Hook headline:** a few words at the top for the first seconds, like *"He quit on day
  one"*.
- **Cold opens:** start a clip with its best line, then cut back to the beginning.
- **Loop endings:** clips that flow back into their first line so they replay seamlessly.
- **Any shape:** tall 9:16 (default), 4:5 or square for feed posts.
- **Captions off the video:** every clip also gets an `.srt` subtitle file, so you can use
  the platform's own captions instead.

### Check and fix before you post
- **Automatic self-check:** every clip is checked for black or frozen picture, silence,
  bad volume, caption problems, a face cut off by the crop, and banned or missing campaign
  words. Each problem comes with a suggested fix.
- **Review page:** open `review.html` to watch every clip, see why it was picked, copy
  captions and tick a checklist before posting.
- **Edit in your browser:** ask Claude to *"open the review editor"* to move a clip's start
  and end, approve or reject clips, change titles and captions, then re-render only what
  changed.
- **It learns your taste.** The more clips you approve, reject or trim, the better its
  picks match what you like. This stays on your computer.

### Follow campaign rules
- **Save a campaign brief once** with `/ai-clipper:campaign <name>` and paste the brief.
  Every clip then follows it: length, required @mentions and hashtags, banned words.
- **Each clip is a little different** (caption variants, size, position, hashtag order) so
  posts don't get flagged as duplicates.
- **Posting plan:** `post_queue.csv` lists each clip with its caption, hashtags and a
  suggested posting time (choose how many posts a day and when under `schedule:`). Import
  it into a scheduler like Postiz or Buffer.

### See what worked
- **Import your analytics** from YouTube Studio, TikTok Studio or Meta Business Suite.
  Clipsmith matches each post to its clip and shows your best and worst clips, and what the
  winners have in common. It only reads the file you export; it never logs in to your
  accounts.

### Works on any computer
- **Fast on Apple Silicon Macs** (uses the Mac's graphics chip) and **NVIDIA PCs**.
- **Lite mode for slow or older computers** turns on by itself, so your computer stays
  usable while clipping. You can also say *"lite mode"*.
- **Re-runs are fast:** downloads, transcripts and finished clips are reused.
- **One-time setup** installs everything into its own folder, or run it with **Docker**.

## What you get

For each video, a folder in `clips-output/` with:

| File | What it is |
|---|---|
| `clips/01_<title>.mp4`, ... | Your finished clips, captions included (1080x1920 at 30 fps by default) |
| `clips/01_<title>.srt`, ... | The same captions as a subtitle file |
| `review.html` | Double-click to watch every clip and check it before posting |
| `post_queue.csv` | Caption, hashtags and posting time for each clip |
| `captions.txt` | All captions, ready to copy and paste |
| `qa.json` | Results of the self-check |
| `run_log.txt` | What happened during the run |

## What you need

| | Mac | Windows | Linux |
|---|---|---|---|
| [Claude Code](https://code.claude.com) (or Antigravity / Gemini CLI) | yes | yes | yes |
| Python 3.10+ | `brew install python@3.12` | `winget install Python.Python.3.12` | `sudo apt install python3 python3-venv` |
| ffmpeg with captions support | `brew install ffmpeg-full` | `winget install Gyan.FFmpeg` | `sudo apt install ffmpeg` |
| deno (for YouTube) | `brew install deno` | `winget install DenoLand.Deno` | `curl -fsSL https://deno.land/install.sh \| sh` |

Mac: install `ffmpeg-full`, not plain `ffmpeg` (the plain one can't add captions).
Setup tells you if anything is missing. You'll need about 1.5 GB of free disk space.

### Other ways to install

**Antigravity CLI:**

```
agy plugin install https://github.com/Mocdew/ai-clipper
```

Then run `/ai-clipper-setup` once and `/ai-clipping <link> 5` to make clips.

**Gemini CLI (legacy):**

```
gemini extensions install https://github.com/Mocdew/ai-clipper
```

Then ask *"set up Clipsmith"* once, and *"make 5 shorts from <link>"*.

**Docker** (no AI agent needed). Build the image from this repo, then run it. The second
`-v` keeps the Whisper model between runs, so it's only downloaded once:

```
docker build -t clipsmith .
docker run --rm -v "$PWD:/work" -v clipsmith-models:/opt/clipsmith/models clipsmith run "<url>" --clips 5 --ai heuristic
```

**Without an AI agent:** run `python3 scripts/clipper_cli.py run "<url>" --clips 5` with
`--ai heuristic` (no AI, free) or your own Groq, Gemini or OpenAI key, or a local model
(Ollama, LM Studio).

## Examples

Podcast or interview (follows the speaker's face):

```
/ai-clipper:clip https://www.youtube.com/watch?v=XXXXXXXXXXX 6
```

Gaming stream with a facecam, only part of the VOD:

```
/ai-clipper:clip https://www.twitch.tv/videos/123456789 8 gaming split screen, facecam is top right, only 1:00:00 to 2:30:00
```

Campaign clips:

```
/ai-clipper:campaign acme-podcast
/ai-clipper:clip https://youtu.be/XXXXXXXXXXX 5 campaign: acme-podcast, 45 seconds max
```

## Changing settings

Most things you can just ask for. To make a change stick, create a `clipper.yaml` file in
the folder you work from and add only the lines you want to change. For example:

```yaml
niche: gaming            # what you clip: podcast, gaming, finance... (helps it pick)
aspect: "4:5"            # feed-size clips
headline:
  enabled: true          # hook headline on every clip
cold_open: auto          # allow cold opens
loop_endings: auto       # allow loop endings
captions:
  preset: minimal        # bold, minimal or boxed
```

Every setting is listed in [`config.default.yaml`](config.default.yaml) with a plain-English
comment. The full [guide](docs/GUIDE.md) explains each feature in detail.

## Why Clipsmith never posts for you

Clipsmith does **not** upload, post or log in to your accounts, and it won't. Automated
posting is the fastest way to get clipping accounts flagged or banned, and campaigns don't
pay for views on banned accounts. Post from your phone, or import `post_queue.csv` into a
scheduler such as [Postiz](https://postiz.com) or [Buffer](https://buffer.com).

## Rules that keep you paid

1. **Follow the brief.** Save it with `/ai-clipper:campaign` so every clip follows it.
2. **Only clip content you're allowed to clip.** Otherwise you get copyright strikes and no pay.
3. **Don't post the same file to several accounts.** Render separate versions instead.
4. **Vary your captions.** Clipsmith does this for you; leave `variation` on.
5. **Check before posting.** Open `review.html`: strong hook in the first 2 seconds, no
   watermark, required tags present.

## Troubleshooting

| Problem | Fix |
|---|---|
| `STATUS: NOT READY` | Run `/ai-clipper:setup` and follow the steps it prints. |
| "can't burn in captions" | Mac: `brew install ffmpeg-full`. Windows: the Gyan build. Linux: your distro's ffmpeg. |
| Download failed | Re-run `/ai-clipper:setup` to update the downloader. YouTube also needs `deno`. Private, members-only or live videos can't be downloaded. |
| Computer freezes or is very slow | Say *"lite mode"*, or put `performance: lite` in `clipper.yaml`. |
| Out of memory while transcribing | Say *"fast"* for a smaller model. |
| Captions in the wrong language | Put `language: en` (or your language code) in `clipper.yaml`. |
| Clip starts or ends at the wrong spot | Ask Claude to *"open the review editor"* and nudge it, or ask Claude to fix it. |
| The camera follows the wrong person | Put `speakers: 2` (the real number of people) in `clipper.yaml`. |
| The self-check flags a clip | Follow the suggested fix, or ignore it if the clip looks fine. |
| Plugin updated, things broke | Run `/ai-clipper:setup` again. |

Everything Clipsmith stores lives on your computer: clips in `./clips-output/`, and its own
files in `~/Library/Application Support/ai-clipper` (Mac), `%LOCALAPPDATA%\ai-clipper`
(Windows) or `~/.local/share/ai-clipper` (Linux).

## More

- **[Full guide](docs/GUIDE.md):** every feature, setting and command in detail.
- **[Changelog](CHANGELOG.md):** what's new in each version.
- **[Discord](https://discord.gg/fg2UJSKNzs):** get help, share clips, hear about new
  features first.
- **[Contributing](CONTRIBUTING.md):** pull requests welcome (bug fixes, caption styles,
  translations, docs). Look for `good first issue`. Please follow the
  [Code of Conduct](CODE_OF_CONDUCT.md) and report security problems as described in
  [SECURITY.md](SECURITY.md).

Clipsmith is free and stays free. If it earns you money, you can support it with the
**Sponsor** button at the top of the GitHub page.

## License

MIT, see [LICENSE](LICENSE). You can use, change and sell work made with it, including
commercially. Uses yt-dlp, faster-whisper, OpenCV and ffmpeg under their own licenses.
