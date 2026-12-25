# hymnboard

Turns organ recordings (recorder WAV) into YouTube videos: a slideshow, or, when the hymn folder also has a
phone/camera clip, the clip blurred and darkened for privacy, synced to the WAV, framed to landscape 16:9 and
portrait 9:16, with the lyrics burnt in. For users: README.md, docs/themes.md (every theme.toml key). The why behind the
design: docs/development.md. Keep all three very short and written for a human reader.

## Modules

The package is `hymnboard/` (absolute imports); `themes/`, `hymns/` and `input/` are the user's folders at the
repo root. One command, `hymnboard` = `python -m hymnboard` (`__main__.py`): no arguments -> `web.main()`, else
`hymn.main()`, which wants a PATH or `--pick`. Those `main()`s must return None: it is the exit status.

- `hymn.py`: CLI and orchestration. `create()` sets up `hymns/<Title>/` (`HYMNS`, at the repo root whatever the cwd,
  gitignored; `--pick` lists it, a folder path argument works from anywhere): asks for whatever `--title`,
  `--subtitle` and `--theme` don't give, copies the audio, hardlinks the video (else copies), writes `slides.txt` from
  `TEMPLATE` (two `[?]` verses; it points to README.md for refrains, photos and video settings, so keep those
  documented there). `parse()` reads slides.txt (utf-8, BOM ok; exits without `title:`; header `key: value` lines +
  `[m:ss]` verse markers, a marker optionally followed by `refrain`; any other word exits) -> (meta, slides, refrains
  or None); a `[?]` marker (no time yet) parses to a start of None, and `generate()` exits while any is left.
  `video_options(meta, theme)` validates the video header keys (blur, dim, crop, crop_portrait, offset, drift, style),
  falling back to `theme.video` for blur, dim and style; `generate()` checks the times increase and fit the audio,
  builds the slideshow (`slideshow()`: PIL slides, ffmpeg `xfade` crossfades; `intro_photo()`: a picture in the hymn
  folder, else the theme's `background.*`) or the video (`make_video()`), then `youtube.txt` (`youtube_text()`, in the
  theme's wording: `hymn` if there are words, else `piece`).
- `words.py`: `body(text)` turns pasted lyrics into the slides.txt body, every marker `[?]` / `[?] refrain`: splits on
  blank lines, verse numbers and Verse/Stanza/Refrain/Chorus headings, and repeats a refrain given once after every
  verse. Pure text, no imports from the other modules; only web.py uses it.
- `web.py`: local server (bottle, 127.0.0.1 only) for a browser page in `hymnboard/page/`; the API is
  in its docstring. Edits slides.txt (`edit()` keeps comments and unknown lines; a save must name the version it was
  made to, else 409), draws previews with hymn.py's and video.py's own functions, and builds by running `python -m
  hymnboard` on the folder in its own process group (`Build`, one at a time), reading progress from its output: the
  "Rendering " lines and ffmpeg's `time=`.
- `page/`: Mithril 2.3.8 and wavesurfer.js 7.12.12 (vendored minified distributions with licences), local
  fonts, plain JS and CSS. No CDN or bundler. Upload on Create only. Serialize saves using each returned version.
  Use detailed peaks, red errors and titles that shrink to 22px before truncation.
- `constants.py`: `SIZE` (slideshow frame), `FPS`, `FADE`, `STYLES`, `MIN_CROP`, shared so the modules don't import
  each other circularly (hymn -> lyrics -> themes -> video).
- `themes/<name>/`: a theme is a folder: `theme.toml`, `fonts/Regular.ttf` + `Italic.ttf`, the font's licence,
  optional `background.jpg/png/webp`. Shipped: hymnal, night, frost. Only font files in `fonts/` (libass tries to load
  every file there). Libre Caslon Text and Crimson Pro are variable upstream (google/fonts), instanced once at wght 400
  with fontTools (not a dependency).
- `themes.py`: `load_theme(name) -> Theme` reads the folder on every call (clearing the font caches) and exits on an
  unknown theme, an unknown/invalid/missing key (`KEYS`: validator, description, example per key) or unusable fonts;
  `theme_names()` lists the folders, `DEFAULT` is hymnal. `Theme` = folder, family (read from the font: name ID 1, what
  libass matches), the required `LOOK` keys (four colours, lyrics size at 1080p), `video` (`Video`: its field defaults
  are the defaults) and `youtube` (`Wording` per `YOUTUBE` key). A new key goes in `KEYS` and in docs/themes.md.
  Also size ratios (title 2.5x, subtitle 0.8x, line pitch 1.45 em, label 26 px), `labels()` (per slide: `VERSE n` /
  `REFRAIN` / None; refrains are the `refrain`-marked slides if any marker says so, else slides whose text occurs more
  than once; verse numbers skip refrains) and `pages()` (a refrain right after a verse joins its page, one line below,
  keeping the verse's label, if the renderer's `fits` allows; else it is its own page). PIL loads fonts by path
  (`font_path(theme, italic)`); libass via `fontsdir=` (`build_command(fonts=)`, the theme's `fonts/`) and
  `Theme.family`. `ass_scale(path)` reads OS/2 win metrics: libass sizes fonts by usWinAscent + usWinDescent, PIL by em.
- `sync.py`: `find_sync(video, audio) -> SyncResult(offset, drift, confidence)` by cross-correlating onset
  envelopes. Below `MIN_CONFIDENCE` the result is treated as failed.
- `lyrics.py`: `write_ass(path, meta, verses, duration, size, theme, style=None, labels=None)` writes the title card +
  verses as ASS subtitles, in the theme's font and size ratios but the `theme.video` colours (light on dark); refrains
  accent italic; the corner label is one event per run of pages with the same label (bottom right; top left in
  portrait, clear of the Shorts UI). A refrain joins its verse's page only if both total <= `MAX_LINES` source lines.
  Sizes are em internally, converted to ASS `\fs` with `ass_scale()`. `style` is "band" or "shadow"
  (`constants.STYLES`, drawn per `LOOKS`), None = `theme.video.style`. Band: back-to-back pages get abutting box events
  (overlapping half-faded boxes would dip in opacity), so the box stays steady and is resized at the cut while the text
  is out. Verses longer than `MAX_LINES` (4) are split into balanced pages with the verse's time divided by line
  count; users add mid-verse `[m:ss]` markers for exact page timing.
- `video.py`: `framing()` decides what part of the source fills the frame; `build_command()` / `render()` run
  ffmpeg (blur, frame, dim, burn in ASS, copy audio). `probe_color()` reads the stream's color_transfer /
  primaries / space / pix_fmt; for HDR (`arib-std-b67` = HLG, `smpte2084` = PQ) `to_sdr()` tone-maps on the CPU
  (`setparams` with the source tags, then zscale to linear, hable `tonemap`, zscale to BT.709). It runs right after
  the first downscale to the ~540p working size in `picture()`, not on the full source (cost). Outputs are always tagged
  BT.709 via a `setparams` in the graph (ffmpeg 8 writes the frames' tags over `-color_*` flags, kept as well). Like
  `source_size`, `color` is injected into `build_command()` by `make_video()`, probed when omitted.

## Conventions

- Sync: `video_time = offset + audio_time * (1 + drift)`; offset > 0 means the camera started first. `drift` is
  a fraction internally, ppm in slides.txt and printed output.
- The audio timeline is master: slides.txt times, the ASS file and the output are all in recorder time. The video
  is retimed (setpts) to fit; its first/last frame is held where it doesn't cover the audio.
- Audio is `-c:a copy`, which is why outputs are MKV. Never re-encode it.
- The ASS `size` must equal the output frame: `video.output_size(orientation, height)`.
- Framing modes: `crop` (user box from the header, trimmed to the output aspect), `cover` (source aspect within 3%
  of the output: fill), `fill` (otherwise: whole source centred over a blurred darker copy).
- `--height` is the short side; portrait height is derived (`hymn.frame_height`).
- Both orientations are built by default (`--no-portrait` = landscape only).
- Transitions finish at the marker: the new slide/page is fully in at its `[m:ss]` time. Slideshow crossfades
  (`FADE` 0.5 s) run from marker - fade to marker, the fade at most half the outgoing slide's span (so it never
  starts before the previous change finished, or before 0). Each distinct page is one looped image input, `-t` its
  span plus the fade into it; `xfade` offsets are marker - fade; the output is `-t` the audio duration. Identical
  consecutive pages are merged (no fade), and repeated pages share one PNG. ASS (lyrics.py, same `FADE`, at most a
  third of the page): at a joined boundary the old text fades out, then the new in, half a fade each, cutting over
  (band resized) at marker - fade/2; a page after a gap fades in over the fade before its marker (not before 0 or
  the previous page's end). The first fade-in at 0 and the final fade-out are unchanged.
- Preview: `--preview START[+LEN]` renders that audio section to `preview.mkv` / `preview (portrait).mkv` with
  the full-length ASS. `hymn.videos()` lists a folder's finished videos: every `*.mkv` but those two (`PREVIEWS`) and
  `UNFINISHED`; `--pick` lists a folder as pending while there are none. Inputs are `.mp4/.mov/.m4v` only, never `.mkv`.
- Render through `hymn.finished(out)`: ffmpeg writes `.unfinished.mkv`, which replaces `out` only on success.
- A section the video doesn't overlap at all would give ffmpeg no frames; `hymn.coverage()` guards against it,
  using the video stream's duration (`probe_duration(video, "v:0")`, falling back to the container's).
- ffmpeg features: `main()` calls `require_ffmpeg()` before a build (xfade, tpad, libx264; `make_video()`
  adds ass, gblur, and zscale, tonemap for HDR) and exits listing what is missing; `ffmpeg_features()` probes `-filters` and
  `-encoders` once. Tests that run the real ffmpeg carry `@pytest.mark.ffmpeg(filters=..., encoders=...)`;
  `tests/conftest.py` skips them when it or a named filter/encoder is missing.
- Crops: at least `MIN_CROP` (64) px each side, checked in `hymn.box()` and, after trimming to the output aspect,
  in `video.framing()`.
- Errors: a failed ffprobe/ffmpeg (corrupt/unreadable file; the probes also raise `CalledProcessError` when a
  stream or duration is missing) is caught once in `hymn.main()` around `generate()` and reported by `failed()`,
  naming the input files. Don't add try/except around individual probes.

## Commands

```
uv run ruff format && uv run ruff check && uv run pytest
```

Run the CLI from the clone: `uv run hymnboard "hymns/<folder>" --preview 60+15`; from elsewhere,
`uv run --project <clone> hymnboard "<folder>" --preview 60+15`.

`hymns/`, `input/` (the user's source recordings; never touch either) and all media are gitignored; scratch renders go
outside the repo.

## Working together

Read AGENTS.local.md when present for private workspace notes. Keep reports short and group questions.
Use only Terra subagents for delegated work, including implementation, renders and browser checks.
Keep the backend minimal. Check playback and editing in a real browser. Use small conventional commits on main when asked. Ask before pushing.
