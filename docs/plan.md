# Themes as folders, pasted words, and a local page for church staff

## Context

The tool works well for organ pieces (title slide only). Hymns are slow: words are split by hand and every `[m:ss]`
is typed. Themes are hardcoded in `themes.py`, so nobody else can add or share one. Allan wants church staff to be
able to use it, without a codebase that is a burden to maintain.

Decided with Allan:
- The project should be usable from a local browser page. The CLI should remain functiona.
- Layout: **words beside the real slide**, **waveform** along the bottom, **tap along** to set verse times.
- **Mithril** (25 KB) and **wavesurfer.js** (56 KB), each one vendored file. No CDN, no build step. Tailwind CSS if it will cut down on custom CSS>
- A theme can also set **video defaults, YouTube wording and a background image**.
- **Backend:** as little as possible. **UI:** properly designed; Allan is a web designer and approves it before it's
  built.

`slides.txt` stays the only record of a hymn. The page edits it and calls the existing code: no database, second
format or second renderer.

## 1. Themes as folders

```
themes/hymnal/
  theme.toml
  fonts/Regular.ttf, Italic.ttf    # only font files here: libass loads everything in it
  OFL.txt                          # the font's licence travels with the theme
  background.jpg                   # optional title-slide picture; a photo in the hymn folder wins
```

```toml
background = "#EEE7D8"
lyrics = "#1F1B16"
accent = "#9A2B22"
label = "#6F665A"
size = 64

[video]                      # optional, as is each key: blur, dim, style, lyrics, accent, label
blur = 14

[youtube.hymn]               # optional; [youtube.piece] is for recordings with no words
title = "{title} - Organ Accompaniment / Hymn / Lyrics"
description = "..."          # {title} {subtitle} {composer} {lyrics}
```

- **Add a theme:** copy a folder and edit it. **Share one:** zip the folder; the other person unzips it into `themes/`.
- `themes.py`: `load_theme(name)` and `theme_names()` replace `THEMES` (stdlib `tomllib`). The font family is read
  from the font file. Exit clearly on unknown keys, colours that aren't `#RRGGBB`, or missing fonts. Placeholders are
  filled by plain text replacement.
- Precedence: hymn's `slides.txt` > theme > code defaults. `VIDEO_COLORS` becomes fixed defaults, so editing `night`
  can't change every video.
- `lyrics.write_ass` and `hymn.slideshow` take a `Theme`; `video.build_command` takes the theme's fonts folder;
  `hymn.youtube_text` uses the theme's wording, with today's text as the default.
- `git mv` fonts and licences; update `license-files` in `pyproject.toml`. The `theme:` key and three names stay, so
  existing hymn folders build unchanged.

## 2. Pasted words

- New `words.py`: pasted lyrics -> `slides.txt` body. Blank lines or verse numbers separate verses. Numbers and
  "Verse 1" / "Refrain" / "Chorus" headings are removed, and refrains are marked `refrain`. A refrain given once is
  repeated after every verse. Unrecognised headings are kept as text, so nothing is lost.
- `[?]` is a new marker meaning "no time yet". `parse()` accepts it; `generate()` exits saying how many verses still
  need times. It replaces the template's `[0:00]` placeholders.
- Shorten `TEMPLATE` to title, subtitle, theme and a pointer to the README. `create()` asks for the theme
  (`--theme` skips the question) and no longer assumes `hymnal`.

## 3. UI design, then stop for Allan

A design subagent makes a static local mockup (scratchpad, not published) with Mithril-ready markup, a real rendered
slide, a real waveform and the words of "Angels We Have Heard on High".

- Brief: a working tool, not a landing page. The slide is the largest and only decorated thing. Type, alignment and
  spacing carry the hierarchy. One clear main action per state. No card grids, gradients, icon rows, pills, taglines,
  welcome screen or default AI typefaces. Keyboard-first tapping, visible focus, AA contrast, readable at 1366x768.
- On the page: hymn picker / new hymn; title, subtitle and theme above the slide; the words; the waveform with
  draggable verse marks; video settings only when there is a clip; build.
- States to show: empty, words just pasted, tapping, clip with video settings, building, built, error.
- Two or three type and colour treatments of this one layout, with typefaces that can be bundled, for Allan to choose
  from or replace.

**Stop here** until Allan approves. No page code before that.

## 4. The page

- `web.py` (`uv run web.py` starts it and opens the browser) and `page/` (HTML, CSS, JS, vendored libraries, fonts).
- Server: **Bottle**, one new dependency: a single file that handles the range requests needed to seek in audio. It
  runs threaded, bound to 127.0.0.1, and rejects a foreign Host or Origin.

| Action | Reuses |
| --- | --- |
| New hymn: recording + optional clip | `hymn.create()` |
| Edit | rewrites only changed `slides.txt` header lines and the body; refuses if the file changed on disk |
| Paste | `words.py` |
| Slide preview | `slideshow_pages()`, `verse_slide()`, `intro_slide()` |
| Preview with a clip | one still from `video.build_command()` with a new still-image output, landscape or portrait |
| Waveform | peaks from `sync.load_mono()`, so the browser doesn't decode the whole WAV |
| Tap | fills the next `[?]`, to 0.1 s; drag a mark to correct it |
| Build | runs `hymn.py FOLDER` as a subprocess; shows its progress and its own error messages |
| Done | file location, YouTube title and description to copy |

Themes are re-read on each preview, so editing `theme.toml` shows up at once. That replaces a theme editor.

## 5. Docs

README: staff section first (open, paste, tap, build), then "Make or share a theme", then the CLI; terse, with a
`.desktop` launcher snippet. Update CLAUDE.md for the new modules and conventions.

## Left out on purpose

Theme editor or gallery, logo, accounts, network access, Windows/Mac, automatic verse detection.

## How the build runs

- Subagents do all implementation, rendering and checking, each with its own files:
  - first, in parallel: themes (1), `words.py` with its tests (2), UI mockup (3)
  - then the `hymn.py` part of 2, once 1 is in
  - after Allan approves the UI: `web.py`, then the page, then docs
  - last: a separate review agent, and an end-to-end agent
- Agents report in a few lines: done or not, test result, open questions. The main session does the same for Allan.
- Questions and decisions are collected and asked together through the question interface, not in prose. Save this and
  the "UI must be designed, backend minimal" preference to memory when the build starts.
- Nothing is committed until Allan asks. User media and `hymns/` are never modified in testing; use scratchpad copies.

## Verification

- `uv run ruff format && uv run ruff check && uv run pytest` at the END of build, as a testing step with a testing agent.
- **Themes:** slides and ASS files for copies of all built hymns must be identical before and after. Copy a theme
  folder, change its colours and font, and build with it. Test each bad-theme message.
- **Words:** unit tests for numbered, headed, unnumbered and single-refrain lyrics, and for `[?]`. Existing
  `slides.txt` files still parse the same.
- **Page:** route tests against a live local server, including Host/Origin rejection and the changed-on-disk case.
  Then, in a real browser on a scratch copy of the repo, take one slideshow hymn and one with the `harktheheraldCCA`
  clip from new to built. Check the slides appear at the tapped times, the audio is bit-exact, the page makes no
  outside requests, and it matches the approved mockup.
