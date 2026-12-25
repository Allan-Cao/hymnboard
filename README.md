# organ-recordings

Makes a YouTube video from an organ recording. With only a recording you get a slideshow of the words. Add a phone or
camera clip and you get that, blurred, darkened and synced, with the words on top, in landscape and portrait.

## Install

You need Linux, [uv](https://docs.astral.sh/uv/) and ffmpeg.

```
git clone https://github.com/Allan-Cao/organ-recordings
cd organ-recordings
uv sync
```

## Make a video

```
uv run hymn.py input/recording.wav input/clip.mp4   # the clip is optional
```

This asks for a title, subtitle and theme, then creates `hymns/<Title>/`. Fill in `slides.txt` there and build:

```
uv run hymn.py                                      # pick a hymn that has no video yet
uv run hymn.py "hymns/<Title>"                      # build or rebuild this one
uv run hymn.py "hymns/<Title>" --preview 1:00+15    # with a clip: only 15 s from 1:00, to check it first
```

The videos land in the hymn's folder, with a title and description to paste in `youtube.txt`. With a clip,
`--no-portrait` skips the portrait video and `--height 2160` makes 4K.

## slides.txt

```
title: The Sands of Time Are Sinking
subtitle: Anne R. Cousin, 1857
theme: hymnal

[0:14]
The sands of time are sinking;
the dawn of heaven breaks;

[0:58] refrain
O Christ, He is the fountain,
the deep sweet well of love!
```

Each `[m:ss]` is the time in the recording when that slide should be fully visible. Replace every `[?]` with a time
before building. A time with no words under it shows the title again; no times at all shows only the title.

Words that repeat exactly are shown as a refrain, in italics. If you mark any slide `refrain`, only marked ones are.
Over a clip, a verse longer than 4 lines is split into pages; put a time mid-verse to choose where.

For a photo behind a slideshow's title, put a jpg, png or webp in the hymn's folder.

## Video settings

With a clip, these can go below `theme:` in `slides.txt`, for example `dim: 0.3`.

| setting | default | |
| --- | --- | --- |
| `blur` | 14 | 0 is sharp |
| `dim` | 0.2 | 0 is unchanged, 1 is black |
| `style` | band | words on a dark `band`, or with a `shadow` |
| `crop`, `crop_portrait` | whole picture | part of the clip to show, in pixels: `left,top,width,height` |
| `offset` | automatic | seconds into the clip at which the recording starts; set it if syncing fails |
| `drift` | 0 | only with `offset`: how much faster the camera's clock runs, in parts per million |

## Themes

`hymnal` is cream with dark red titles, `night` is dark blue-grey, `frost` is pale grey with slate blue titles.

To make one, copy `themes/hymnal` to `themes/<name>` and edit its `theme.toml`; [docs/themes.md](docs/themes.md) lists
what can go in it. To share one, send the folder. To use one you were sent, put it in `themes/`.

## Licence

The code is [MIT](LICENSE). The fonts are under the SIL Open Font License, in each theme's `OFL.txt`.
