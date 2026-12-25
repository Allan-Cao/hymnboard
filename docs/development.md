# Development

```
uv run ruff format && uv run ruff check && uv run pytest
uv run python -m hymnboard.sync VIDEO AUDIO    # print the offset, drift and confidence
```

Tests that need an ffmpeg filter or encoder you don't have are skipped.

## How it fits together

The code is in `hymnboard/`. `hymn.py` creates a hymn's folder and builds it. It reads `slides.txt`, loads the
theme and looks for a clip. Without one, it draws each slide as a PNG and has ffmpeg crossfade them. With one, `sync.py`
lines the clip up with the recording, `lyrics.py` writes the words as a subtitle file, and `video.py` runs ffmpeg to
blur the clip and burn them in.

`uv run hymnboard` starts `web.py` and opens the page in `hymnboard/page/`. Mithril draws the controls and
wavesurfer.js draws the recording. Both libraries and the fonts are served locally. There is no frontend build step.

The server edits `slides.txt`, draws previews with the same code as the real build, and builds by running `python -m hymnboard` as a
separate process, so that stopping a build also stops ffmpeg. Its API is described at the top of the file. It listens on
this computer only and refuses requests from other sites.

## Decisions worth knowing

`slides.txt` is the only record of a hymn. There is no database, so it can be edited by hand at any time. The page has
to send the version it started from, and its save is refused if the file has changed since.

The recording is copied into the video bit for bit, because its sound is the point. MP4 is a poor fit for WAV audio,
hence MKV.

Every time is a time in the recording. The clip is shifted and stretched to match, and its first or last frame is held
where it doesn't reach. The sound is never touched.

Transitions finish at the marker instead of starting there, so the words are readable when the singing starts.

Syncing compares when notes start, not the waveforms: a phone and a recorder sound too different, and a held organ note
matches itself at many offsets. It also measures drift, as two devices' clocks run at slightly different speeds. A weak
match stops the build and asks for `offset:`, since a video that is out of sync is worse than none.

HDR clips (recent iPhones record them) are converted to SDR, or the colours come out wrong. This happens after the picture is scaled
down for blurring, which at 4K is about 16 times cheaper and looks the same once blurred.

ffmpeg writes to `.unfinished.mkv`, which replaces the old video only on success. A failed or stopped rebuild costs
nothing.
