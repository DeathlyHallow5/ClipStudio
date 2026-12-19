# ClipStudio

**English** · [Русский](README.ru.md)

> **Status: work in progress.** Clip editing and word-by-word subtitles work; scheduled uploads and the
> other features are still being polished.

A Windows app that turns long videos — podcasts, interviews, streams — into vertical 1080×1920 clips for
YouTube Shorts and TikTok, and posts them on a schedule to several channels.

- **Finds the best moments itself.** From YouTube's most-replayed graph, Twitch chat activity or the speech —
  or an AI model reads the transcript and picks complete stories, arguments and strong lines. Clips start and
  end on phrase boundaries.
- **Word-by-word subtitles.** Whisper on an NVIDIA GPU; the spoken word lights up, swear words are masked.
  Five ready-made styles and a hook title at the start.
- **The frame follows people.** A window on whoever is speaking, or "podcast" mode: two people stacked one
  above the other with the subtitles on the seam between them.
- **A farm of channels.** A project (say, one podcast) is a set of YouTube and TikTok channels, each with its
  own schedule, look and title wording. Uploads go through a real browser window; the app never sees passwords.
- **See what works.** Channel statistics by topic and project, reports and errors in Telegram, a list of paid
  clipping campaigns.

![The video timeline: analysis and the moments found](docs/timeline.gif)

![Editing: moments picked by the AI](docs/editing.png)

## Screenshots

| | |
|---|---|
| ![Library](docs/library.png) Library of finished clips | ![Uploads](docs/upload.png) Channels, projects and schedules |
| ![Statistics](docs/stats.png) Channel and topic statistics | ![Campaigns](docs/campaigns.png) Paid clipping campaigns |
| ![AI](docs/settings-ai.png) AI settings | ![Light theme](docs/light.png) Light theme |

![Five subtitle and title styles](docs/styles.png)

<sub>The interface is in Russian. Screenshots use demo data: the channels, statistics and clips are made up
and the clips show an abstract background. The campaign list is real, from the public Content Rewards page.</sub>

## Install

You need Windows 10 or 11 and Python 3.11, 3.12 or 3.13 x64 with the Python Launcher (if several are
installed, the oldest one is used).

```powershell
git clone https://github.com/DeathlyHallow5/ClipStudio
cd ClipStudio
.\Start.cmd
```

Or download the archive, unpack it and double-click `Start.cmd`. The first run creates `.venv` and installs
the dependencies; with an NVIDIA graphics card it also installs the CUDA libraries for Whisper (about
1.5 GB). If it installed FFmpeg through winget, close the window and run `Start.cmd` again. You can also put
`ffmpeg.exe` and `ffprobe.exe` next to the app.

For a quick check pick `example.mp4`, set 1 clip, turn on subtitles and run the analysis; `example.vtt` is
its test subtitle track.

## How it works

1. **Source.** Paste a link (YouTube, a Twitch VOD or clip) or drop an MP4 / MKV / MOV file.
2. **Moments.** The app takes the video's subtitles or transcribes it with Whisper, then picks moments by the
   replay graph, the Twitch chat or the transcript — or lets the AI choose. Lead-up lines a moment depends on
   ("And then he…", the question it answers) can be added in front. "Cut into parts" splits the whole video
   into equal parts at phrase ends instead.
3. **Clips.** Only the needed pieces of a linked video are downloaded. Output is MP4 1080×1920 at 30 or
   60 fps with speaker-following or podcast framing, subtitles, a hook title, hashtags and an optional ad
   banner. If one clip fails, the others are still made.
4. **Uploads.** Finished clips go to the queue of every channel in the chosen project and are posted on each
   channel's schedule, in its own look and with its own title.

## AI

Settings → «Искусственный интеллект». Services: NVIDIA (free key at build.nvidia.com), Google Gemini, Groq,
OpenRouter, any other OpenAI-compatible address, or Ollama on your own computer (no key, nothing leaves the
machine). The key is stored only in the local settings. The model reads the transcript in 15-minute windows,
marked where viewers replayed or the chat came alive; the app snaps every clip to phrase boundaries and checks
length and overlaps, and writes 3 titles per clip so the channels of a project get different ones. If the
service fails, the moments are found the usual way. With a cloud service the transcript text and the video
title are sent to it.

## Uploads

Each channel has its own browser profile: press «Войти» and sign in yourself in the Edge window. Schedules
are "one video every N hours" within active hours or "N videos a day", with an offset so the channels of a
project don't post at the same minute. The app keeps working from the tray.

> YouTube's and TikTok's terms forbid this kind of automation, so a channel may be restricted. If a site
> changes its upload page, the steps are in `uploader.py` (`SELECTORS`); on an error a screenshot of the
> page is saved to `%LOCALAPPDATA%\ClipStudio\upload-logs`.

## Inside

| File | What it does |
|---|---|
| `app.py` | the window and all its pages |
| `downloader.py`, `selection.py`, `twitch.py` | fetching pieces of a video, picking moments, Twitch chat |
| `ai.py` | moment picking and titles through an AI service |
| `whisper_engine.py`, `spoken_captions.py`, `subtitles.py` | speech recognition and subtitles |
| `reframe.py`, `splitscreen.py`, `clipper.py` | speaker framing, podcast split screen, ffmpeg rendering |
| `uploader.py`, `publish_queue.py`, `channel_style.py` | browser uploads, the queue, per-channel looks |
| `stats.py`, `notify.py`, `campaigns.py` | statistics, Telegram, clipping campaigns |
| `themes.py`, `motion.py` | themes and interface animation |

The Russian README has the full guide to every option.

## Credits

AI moment picking, the podcast split screen, YuNet face detection and the campaign list are based on the open
project [PeakCut](https://github.com/haziqahmedqasmi/PeakCut) (MIT). Details and licence texts are in
[THIRD_PARTY.md](THIRD_PARTY.md) and `models/LICENSE-yunet.txt`.

## License

Copyright (C) 2026 DeathlyHallow5. Licensed under [GPL-3.0-or-later](LICENSE): you may use, change and share
ClipStudio, but copies and modified versions you distribute must keep the copyright notice, stay under the same
licence and come with their source code. The third-party parts listed in [THIRD_PARTY.md](THIRD_PARTY.md) keep
their own MIT licences.
