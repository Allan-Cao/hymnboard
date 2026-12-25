# Next steps

Handover, 25 December 2026. Done and on `main`: themes as folders, pasted words, `[?]` markers, the server
(`hymnboard/web.py`), the `hymnboard` command, docs. Not started: the browser page. Full plan: [plan.md](plan.md)
(older names: `hymn.py` and `web.py` now live in `hymnboard/`, the page goes in `hymnboard/page/`).

## Waiting on Allan

He was asked these and has not answered. Don't build the page before he approves the design.

1. Build the page from the design as it is, edit it first, or another round?
2. Waveform: the recording's detailed peaks (suggested: gaps between verses show better) or the smooth outline drawn?
3. Errors: dark green block as drawn (suggested), or add a red?
4. Very long titles: shrink to 22px, then "..." (as drawn), or wrap?

## The design

Exported to `docs/design/`, so the Claude canvas isn't needed:

- `screens/`: a picture of every screen and part. Start here.
- `canvas/*.dc.html`: the source, with exact sizes, colours and wording. `/_blob/` links in
  them only work on the canvas. It is the last version Claude published; later edits by Allan on the canvas aren't in it.
- `fonts/`: Prata and Figtree (woff2, OFL licences) to bundle with the page.
- `first-mockup/index.html`: the earlier look, but clickable; useful for how the states follow each other.

Screens showing the real clip are gitignored: this repository is public and they come from church footage.

Fixed: Prata only for the hymn's own words and the "Hymns" heading, Figtree elsewhere, never bold Prata. Background
#F7F5F1, surface #E4DFD6, text #1C2E25, muted #536058, primary #2A4A3A, accent #A88656 (hover and pressed only: too weak
for text), border #D0D6D3.

## To do

1. Build `hymnboard/page/` with Mithril and wavesurfer.js, one vendored file each, plus a small hand-written
   stylesheet. No CDN, Tailwind or build step. The API is described at the top of `hymnboard/web.py`.
   - Space marks the next verse. While playing, Pause, Back, Undo and a click on the waveform return focus to Mark; Esc
     in the words does too, without marking.
   - Autosave one at a time, each with the version the last save returned. On a 409, "keep mine" means load again, then
     save with that version.
   - Send files only when Create is pressed. Before that, draw the waveform from the chosen file in the browser.
   - Show the year on dates that aren't this year.
   - The server's name-taken, unreadable-file and sync errors need the design's wording.
   - Browsers can't play .aiff recordings: say so.
2. Docs: a short README section for the page first, with a `.desktop` launcher; update `development.md` and CLAUDE.md.
3. Review the code, then test in a real browser on a copy of the repo: one slideshow, and one full build with
   `input/harktheheraldCCA.*` (no full build of a real clip has been run since these changes). Check slide times,
   bit-exact audio and that the page makes no outside requests.
4. Push: nothing has been pushed. The GitHub repository is already renamed to hymnboard.

Delete this file, `plan.md` and `docs/design/` when the page is done.

## How Allan likes to work

Small conventional commits straight to `main`, no branches; ask before pushing. Very short docs. Minimal backend, a
properly designed page. Short reports, with questions asked together. Never change anything in `hymns/` or `input/`.
