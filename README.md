# organ-recordings

Turns an organ recording into a YouTube video with the original audio copied in untouched:

- **Slideshow** (recording only): intro slide, then one slide per verse, crossfading.
- **Video** (recording + phone/camera clip): the clip blurred and darkened, auto-synced to the recording, lyrics
  burnt in; landscape 16:9 and portrait 9:16.

## Quick start

```
git clone https://github.com/Allan-Cao/organ-recordings
cd organ-recordings
uv sync
```

Run every command from the clone. Hymn folders live in `hymns/` (gitignored).

Requires Linux, [uv](https://docs.astral.sh/uv/) and ffmpeg/ffprobe with libx264 and libass (`xfade`, `gblur`, `tpad`
are built in), plus libzimg (`zscale`) for HDR clips; distro packages have them. The tool exits naming anything
missing. CI: Ubuntu 24.04 (ffmpeg 6.1).

## Workflow

1. Set up a hymn folder (asks for the title, subtitle and theme):

   ```
   uv run hymn.py RECORDING.wav [CLIP.mp4]
   ```

   Creates `hymns/<Title>/` with a copy of the audio, the clip (hardlinked, else copied) and a `slides.txt` template.
   `--title "..." --subtitle "..." --theme NAME` skip the questions (`--subtitle ""` for none). Originals are left in
   place. Audio: wav/flac/aiff/mp3/m4a/ogg/opus; video: mp4/mov/m4v.

2. Edit `slides.txt` (below): type the words and replace every `[?]` with a time. Then build:

   ```
   uv run hymn.py                  # pick from the `hymns/` folders with no .mkv yet
   uv run hymn.py "hymns/<Title>"  # build that folder (any folder path works)
   ```

   `--preview` needs a video in the folder (slideshows exit with a message).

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

- `[m:ss]` starts a slide at that time **in the recording** (not the video). The intro shows from 0:00 to the
  first marker.
- `[?]` (or `[?] refrain`) is a slide without a time yet; the build stops until all of them have one.
- Times must increase, start after 0:00 and fit in the recording.
- Words that start a line with `[...]` need a space in front, or they are read as a marker.
- A marker with no text shows the intro again (e.g. postlude). No markers at all: intro only.
- Line breaks are kept as typed; slideshow text shrinks to fit.
- Refrains: text that occurs more than once is a refrain. Writing `refrain` after any marker (`[0:58] refrain`)
  switches to manual: only marked slides are refrains.
- Video lyrics: verses over 4 lines are split into balanced pages (8 → 4+4, 10 → 4+3+3), timed by line count.
  For exact page timing, add a `[m:ss]` marker mid-verse where the next page should start.
- A refrain right after a verse joins that verse's page (from the verse's marker) when it fits (video: 4 lines
  total); otherwise it gets its own page at its marker. Refrains are italic, in the accent colour.
- Corner labels: `VERSE n` / `REFRAIN`.
- Transitions (slide crossfades, lyric fades) take 0.5 s and finish at each marker.
- Slideshow: a jpg/png/webp in the hymn folder becomes the intro background.

## Themes

Set with `theme:` (default `hymnal`): the name of a folder in `themes/`.

| theme | look | font | use |
| --- | --- | --- | --- |
| `hymnal` | cream paper, dark red titles | Libre Caslon Text | Christmas pieces |
| `night` | dark blue-grey, warm light text | IM Fell English | Advent, or anything wanting a dark look |
| `frost` | pale grey, slate blue titles | Crimson Pro | cool light alternative |

### Make or share a theme

```
cp -r themes/hymnal themes/mytheme              # start a new one, then edit its theme.toml
(cd themes && zip -r ../mytheme.zip mytheme)    # share it
unzip mytheme.zip -d themes/                    # add one you were sent
```

```
themes/mytheme/          the folder name is the theme's name
  theme.toml
  fonts/Regular.ttf
  fonts/Italic.ttf
  OFL.txt                the font's licence
  background.jpg         optional (or .png / .webp)
```

`theme.toml`, with every key. The first five are required; the rest are optional and shown with their defaults:

```toml
background = "#EEE7D8"
lyrics = "#1F1B16"
accent = "#9A2B22"  # title and refrains
label = "#6F665A"   # corner label
size = 64           # lyrics, px on a 1920x1080 slide; everything else scales with it, except the label

[video]             # lyrics over a clip
blur = 14
dim = 0.2
style = "band"
lyrics = "#EEE9DF"
accent = "#D9C9A8"
label = "#8E99A3"

[youtube.hymn]      # youtube.txt for a recording with words
title = "{title} - Organ Accompaniment / Hymn / Lyrics"
description = """
Organ Hymns for Congregational Singing
{subtitle}

{lyrics}"""

[youtube.piece]     # without words
title = "{title} - {composer}"
description = """
{title}
{subtitle}"""
```

- `slides.txt` wins over the theme, the theme over the defaults (`blur`, `dim`, `style`).
- Colours are `#RRGGBB`. A mistake in `theme.toml` stops the build, naming the key.
- Fonts: static (not variable) TrueType Regular and Italic of one family, under exactly those file names. Only fonts
  go in `fonts/`; keep the licence beside `theme.toml`, and only share fonts whose licence allows it.
- `background.*` is the slideshow's intro background; a picture in the hymn folder wins over it.
- YouTube placeholders, usable in any title or description: `{title}`, `{subtitle}`, `{composer}` (the subtitle up to
  the first parenthesis) and `{lyrics}`.

## Video options

Optional `slides.txt` header keys, e.g. `dim: 0.3` below `theme:`. A theme can change the defaults of `blur`, `dim` and
`style`.

| key | default | |
| --- | --- | --- |
| `blur` | `14` | gaussian sigma at 1080p; 0 = sharp |
| `dim` | `0.2` | darken by this fraction (0-1) |
| `crop` | whole frame | `x,y,w,h` in displayed (rotated) pixels for landscape; trimmed to 16:9 around its centre |
| `crop_portrait` | whole frame | same for portrait (9:16) |
| `offset` | auto-sync | video time (s) at which the recording starts; skips auto-sync |
| `drift` | `0` | with `offset`: camera clock speed relative to recorder, ppm |
| `style` | `band` | `band` (text on a translucent dark box) or `shadow` (text with outline and shadow) |

- Crops must be at least 64 px each side. Without a crop, a source of matching shape fills the frame; otherwise
  it is centred over a blurred, darker copy of itself.
- If auto-sync fails it says so: set `offset:` by hand (a clap at the start helps both). HDR is tone-mapped to SDR.
- To pick crop boxes, grab a still and measure it: `ffmpeg -ss 30 -i clip.mp4 -frames:v 1 still.png`
  (e.g. 4K: `crop: 960,540,1920,1080`, `crop_portrait: 1312,0,1216,2160`).
- Rendering runs ~1.5-1.8x realtime per orientation at 1080p, ~4x slower at 4K (machine-dependent):
  check with `--preview` first.

## CLI flags

For building a folder in video mode:

| flag | |
| --- | --- |
| `--preview START[+LEN]` | render LEN s (default 15) from START (s or m:ss), e.g. `--preview 1:00+15` |
| `--height N` | short side in px, even, ≥ 240 (default 1080; 2160 = 4K) |
| `--no-portrait` | landscape only |

## Outputs

In the hymn folder:

| file | |
| --- | --- |
| `<Title>.mkv` | slideshow or landscape video; MKV because the audio is copied bit-exact (`-c:a copy`) |
| `<Title> (portrait).mkv` | video mode only |
| `preview.mkv`, `preview (portrait).mkv` | from `--preview`; don't count as built |
| `youtube.txt` | suggested title (first line) and description |
| `slides/`, `subtitles/` | rendered slide PNGs / ASS lyrics |

To rebuild, delete the `.mkv` or name the folder.

## Development

```
uv run ruff format && uv run ruff check && uv run pytest
uv run sync.py VIDEO AUDIO    # print offset, drift, confidence
```

Tests that need ffmpeg filters or encoders skip when they are missing.

## License

Code: MIT ([LICENSE](LICENSE)). Fonts: SIL OFL 1.1 (Google Fonts), copyrights in
`themes/<name>/OFL.txt`.
