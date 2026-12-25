"""Make YouTube videos from organ recordings: slides, or a blurred phone/camera video, with lyrics. See README.md."""

import argparse
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
from contextlib import contextmanager
from functools import cache
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageOps

from hymnboard import sync
from hymnboard.constants import FADE, FPS, MIN_CROP, SIZE, STYLES, H, W
from hymnboard.lyrics import wrap, write_ass
from hymnboard.themes import (
    DEFAULT,
    LABEL,
    LINE_HEIGHT,
    SUBTITLE,
    TITLE,
    TRACKING,
    Page,
    font,
    font_path,
    labels,
    load_theme,
    pages,
    theme_names,
)
from hymnboard.video import HDR, framing, output_size, probe_color, probe_size, render

HYMNS = Path(__file__).resolve().parents[1] / "hymns"  # hymn folders live here (gitignored), wherever the CLI runs
AUDIO = {".wav", ".flac", ".aiff", ".aif", ".mp3", ".m4a", ".ogg", ".opus"}
IMAGES = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO = {".mp4", ".mov", ".m4v"}  # not .mkv: that is what we write, and an .mkv in a folder means "already built"
PREVIEW = "preview"  # --preview output name; these don't count as built
PREVIEWS = {f"{PREVIEW}.mkv", f"{PREVIEW} (portrait).mkv"}
PREVIEW_LENGTH = 15.0  # s
UNFINISHED = ".unfinished.mkv"  # what ffmpeg is writing; a killed run leaves it behind, the next one replaces it
CROP_KEYS = {"landscape": "crop", "portrait": "crop_portrait"}
MARKER = re.compile(r"^\[(.+?)\]([^\n]*)$", re.M)  # slides.txt: "[m:ss]" or "[m:ss] refrain", on its own line
HEADER = re.compile(r"^(\w+):[ \t]*(.*?)[ \t]*$", re.M)  # "key: value" lines above the first marker
TEMPLATE = """\
title: {title}
subtitle: {subtitle}
theme: {theme}

# Each [?] starts a new slide: replace the ? with its time in the recording, e.g. [0:12], and the text with the words.
# Refrains, photos and the video settings: see README.md.
# Organ piece with no words? Delete everything below this line.

[?]
First verse, one line of the slide per line here

[?]
Second verse
"""


MIN_FIT = 0.8  # slideshow: a refrain joins its verse's page only if the page then needs no smaller text than this
TEXT_AREA = W * 0.86, H * 0.78  # the most a slide's text may fill: clear of the corner label


def fitted(groups, theme, size, rows=None):
    """The largest size <= size (down to 24 px) at which groups [(lines, italic)] fit TEXT_AREA, rows lines high."""
    rows = rows or sum(len(lines) for lines, _ in groups)
    width, height = TEXT_AREA
    while size > 24 and (
        max(font(font_path(theme, italic), size).getlength(line) for lines, italic in groups for line in lines) > width
        or rows * size * LINE_HEIGHT > height
    ):
        size -= 2
    return size


def verse_size(verse, refrain, theme):
    """Font size of a page with verse lines and, one line below, refrain lines (either may be empty)."""
    groups = [(lines, italic) for lines, italic in [(verse, False), (refrain, True)] if lines]
    return fitted(groups, theme, theme.size, len(verse) + len(refrain) + (1 if verse and refrain else 0))


def draw_block(img, theme, groups, gap, band=None):
    """Draw groups [(lines, italic, size, colour)] centred on the slide, gap px between groups.
    band: draw them on a soft rounded box of this RGBA colour (photo background)."""
    total = sum(len(lines) * size * LINE_HEIGHT for lines, _, size, _ in groups) + gap * (len(groups) - 1)
    rows, y = [], H / 2 - total / 2
    for lines, italic, size, colour in groups:
        for line in lines:
            # baseline 0.3 em below the middle of the line's box: mixed-case text looks vertically centred
            rows.append((line, font(font_path(theme, italic), size), colour, y + size * LINE_HEIGHT / 2 + size * 0.3))
            y += size * LINE_HEIGHT
        y += gap
    draw = ImageDraw.Draw(img)
    if band:
        boxes = [draw.textbbox((W / 2, y), line, font=f, anchor="ms") for line, f, _, y in rows]
        x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
        x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
        px, py = theme.size * 0.9, theme.size * 0.6
        mask = Image.new("L", SIZE, 0)
        ImageDraw.Draw(mask).rounded_rectangle((x0 - px, y0 - py, x1 + px, y1 + py), theme.size * 0.4, fill=band[3])
        img.paste(Image.new("RGBA", SIZE, band[:3]), mask=mask.filter(ImageFilter.GaussianBlur(theme.size * 0.08)))
    for line, f, colour, y in rows:
        draw.text((W / 2, y), line, font=f, fill=colour, anchor="ms")


def draw_label(img, theme, text):
    """The corner label: small capitals, letter-spaced, bottom right."""
    f = font(font_path(theme), LABEL)
    text = text.upper()
    x = W - 72 - sum(f.getlength(c) for c in text) - LABEL * TRACKING * (len(text) - 1)
    draw = ImageDraw.Draw(img)
    for c in text:
        draw.text((x, H - 60), c, font=f, fill=theme.label, anchor="ls")
        x += f.getlength(c) + LABEL * TRACKING


def intro_slide(meta, theme, photo=None):
    """Title (accent) and subtitle (italic) on the theme's background, or over the photo on a soft band."""
    img = Image.new("RGB", SIZE, theme.background)
    if photo:
        img = ImageOps.fit(ImageOps.exif_transpose(Image.open(photo)).convert("RGB"), SIZE)
    groups = []
    for text, italic, size, colour in [
        (meta.get("title", ""), False, theme.size * TITLE, theme.accent),
        (meta.get("subtitle", ""), True, theme.size * SUBTITLE, theme.lyrics),
    ]:
        if text.strip():
            # Keep a large title legible at thumbnail size by wrapping before shrinking.
            lines = wrap(text, round(size * 0.8), TEXT_AREA[0], font_path(theme, italic))
            groups.append((lines, italic, fitted([(lines, italic)], theme, round(size)), colour))
    if groups:
        gap = theme.size * 0.5
        total = sum(len(lines) * size * LINE_HEIGHT for lines, _, size, _ in groups) + gap * (len(groups) - 1)
        if total > TEXT_AREA[1]:
            scale = TEXT_AREA[1] / total
            groups = [(lines, italic, max(1, int(size * scale)), colour) for lines, italic, size, colour in groups]
            gap *= scale
        band = (*ImageColor.getrgb(theme.background), 217) if photo else None
        draw_block(img, theme, groups, gap, band)
    return img


def verse_slide(page, theme):
    """A themes.Page: verse lines (lyrics colour) and/or refrain lines (accent, italic), and its corner label."""
    img = Image.new("RGB", SIZE, theme.background)
    size = verse_size(page.verse, page.refrain, theme)
    groups = [(page.verse, False, size, theme.lyrics), (page.refrain, True, size, theme.accent)]
    draw_block(img, theme, [g for g in groups if g[0]], size * LINE_HEIGHT)  # the refrain sits one line below
    if page.label:
        draw_label(img, theme, page.label)
    return img


def intro_photo(folder, theme):
    """The intro's background picture: a photo in the hymn folder (None: no folder yet), else the theme's
    background.jpg / png / webp."""
    files = [*sorted(folder.iterdir() if folder else ()), *sorted(theme.folder.glob("background.*"))]
    return next((p for p in files if p.suffix.lower() in IMAGES), None)


def seconds(t):
    """'1:23.5' -> 83.5"""
    return sum(float(x) * 60**i for i, x in enumerate(reversed(t.split(":"))))


def parse(folder):
    """parse_text() of the folder's slides.txt."""
    return parse_text((folder / "slides.txt").read_text(encoding="utf-8-sig"), folder)


def parse_text(text, folder):
    """Return (meta dict, [(start_seconds, slide_text), ...], refrains) from the text of folder's slides.txt.

    start_seconds is None for a "[?]" marker: no time yet.
    refrains: per slide, whether its marker says "[m:ss] refrain"; None if no marker does (then refrains are
    detected from repeated text, themes.labels()). Any other word after a marker is an error.
    """
    head, *rest = MARKER.split(text)
    meta = dict(HEADER.findall(head))
    if not meta.get("title"):
        sys.exit(f"'{folder}/slides.txt' needs a 'title:' line at the top, e.g. 'title: Hark! The Herald Angels Sing'")
    marks, words, bodies = rest[::3], [w.strip() for w in rest[1::3]], rest[2::3]
    times = []
    for t, word in zip(marks, words, strict=True):
        try:
            start = None if t.strip() == "?" else seconds(t)
            if start is not None and not math.isfinite(start):
                raise ValueError
        except ValueError:
            sys.exit(
                f"slides.txt: '[{t}]' should be a time, e.g. '[1:23]', or '[?]' for no time yet. If it belongs to the"
                " words, put a space in front of it"
            )
        times.append(start)
        if word and word.lower() != "refrain":
            sys.exit(f"slides.txt: '[{t}] {word}': after a time only 'refrain' is allowed, e.g. '[{t}] refrain'")
    refrains = [bool(w) for w in words] if any(words) else None
    return meta, [(t, body.strip()) for t, body in zip(times, bodies, strict=True)], refrains


def youtube_text(meta, verses, theme):
    """Suggested YouTube title (first line) and description, in the theme's wording."""
    subtitle = meta.get("subtitle", "")
    values = {
        "title": meta["title"],
        "subtitle": subtitle,
        "composer": re.sub(r"\s*\(.*", "", subtitle),  # "J. G. Walther (1684-1748)" -> "J. G. Walther"
        "lyrics": "\n\n".join(verses),
    }
    text = "{}\n\n{}\n".format(*theme.youtube["hymn" if verses else "piece"])
    return re.sub(rf"\{{({'|'.join(values)})\}}", lambda m: values[m[1]], text)


def create(audio, video=None, title=None, subtitle=None, theme=None):
    """Set up a hymn folder; title / subtitle / theme not given are asked for. Returns the folder."""
    if not audio.is_file() or audio.suffix.lower() not in AUDIO:
        sys.exit(f"Not an audio file ({', '.join(sorted(AUDIO))}): {audio}")
    if video and (not video.is_file() or video.suffix.lower() not in VIDEO):
        sys.exit(f"Not a video file ({', '.join(sorted(VIDEO))}): {video}")
    title = (input("Hymn name: ") if title is None else title).strip()
    if title.startswith("."):
        sys.exit("The hymn name can't start with '.': it names the folder")
    folder = HYMNS / title.replace("/", "-")
    if not title:
        sys.exit("The hymn name can't be empty: it names the folder and the video")
    if folder.exists():
        sys.exit(f"'{folder}/' already exists: pick another name, or delete or rename that folder first")
    if subtitle is None:
        subtitle = input("Subtitle shown under the title (author / composer): ")
    subtitle = subtitle.strip()
    if any(not c.isprintable() for c in title + subtitle):
        sys.exit("The hymn name and subtitle can't contain control characters (e.g. a newline)")
    if theme is None:
        names = theme_names()
        while theme not in names:
            theme = input(f"Theme ({', '.join(names)}): ").strip()
    load_theme(theme)  # exits if it is unknown or has a mistake
    folder.mkdir(parents=True)
    shutil.copy2(audio, folder)
    if video:
        try:
            os.link(video, folder / video.name)  # videos can be GBs: share the file instead of copying it
        except OSError:  # different filesystem, or links not supported
            shutil.copy2(video, folder)
    text = TEMPLATE.format(title=title, subtitle=subtitle, theme=theme)
    (folder / "slides.txt").write_text(text, encoding="utf-8")
    print(f"\nCreated '{folder}/'. Edit '{folder}/slides.txt', then run `uv run hymnboard --pick` to make the video.")
    if video:
        print(f"To check sync, framing and lyrics first: uv run hymnboard {shlex.quote(str(folder))} --preview 0:30+15")
    return folder


def probe_duration(path, stream="a:0"):
    """Duration of the file's first audio ("a:0") / video ("v:0") stream, else of the file; seconds."""
    probe = ["ffprobe", "-v", "error", "-select_streams", stream, "-show_entries", "stream=duration:format=duration"]
    info = json.loads(subprocess.check_output([*probe, "-of", "json", str(path)]))
    streams = info.get("streams", [])
    if not streams:
        raise subprocess.CalledProcessError(1, [*probe, str(path)], f"no {stream} stream")
    found = [streams[0].get("duration"), info.get("format", {}).get("duration")]
    duration = next((float(d) for d in found if d not in (None, "N/A")), None)
    if duration is None or not math.isfinite(duration) or duration <= 0:
        raise subprocess.CalledProcessError(1, [*probe, str(path)], "no duration")
    return duration


@cache
def ffmpeg_features():
    """(filter names, encoder names) of the installed ffmpeg; probed once per run."""
    names = []
    for what in ("-filters", "-encoders"):
        try:
            listing = subprocess.check_output(["ffmpeg", "-hide_banner", what], text=True)
        except (subprocess.CalledProcessError, OSError) as e:
            sys.exit(f"ffmpeg {what} failed: {e}")
        names.append({line.split()[1] for line in listing.splitlines() if len(line.split()) > 1})
    return names[0], names[1]


def require_ffmpeg(filters=(), encoders=()):
    """Exits naming everything the installed ffmpeg lacks of the given filters and encoders."""
    have_filters, have_encoders = ffmpeg_features()
    missing = [f"the '{f}' filter" for f in filters if f not in have_filters]
    missing += [f"the '{e}' encoder" for e in encoders if e not in have_encoders]
    if missing:
        sys.exit(f"Your ffmpeg lacks {', '.join(missing)}. Install a full build of ffmpeg (with libass and libx264).")


def failed(error):
    """Exit message for an ffmpeg/ffprobe run that failed, naming the files it read (e.g. a corrupt one)."""
    cmd = [str(a) for a in error.cmd]
    files = [b for a, b in zip(cmd, cmd[1:], strict=False) if a == "-i"] or cmd[-1:]
    return (
        f"{Path(cmd[0]).name} could not process {' / '.join(repr(f) for f in files)} (see any message above)."
        " Check that the file plays, isn't damaged and has finished copying."
    )


def videos(folder):
    """The folder's finished videos (preview.mkv / preview (portrait).mkv don't count)."""
    return sorted(p for p in folder.glob("*.mkv") if p.name not in {*PREVIEWS, UNFINISHED})


@contextmanager
def finished(out):
    """The path to render to, moved to out once that worked: a failed or stopped run leaves the last video alone."""
    unfinished = out.with_name(UNFINISHED)
    try:
        yield unfinished
        unfinished.replace(out)
    finally:
        unfinished.unlink(missing_ok=True)


def media(folder):
    """(recorder audio, phone/camera video or None) in folder; exits unless there is exactly one audio file."""
    files = sorted(p for p in folder.iterdir() if p.is_file())
    found = []
    for kind, extensions in [("audio", AUDIO), ("video", VIDEO)]:
        matches = [p for p in files if p.suffix.lower() in extensions]
        if len(matches) > 1:
            sys.exit(f"Several {kind} files in '{folder}/', keep only one: {', '.join(p.name for p in matches)}")
        found.append(matches[0] if matches else None)
    if not found[0]:
        sys.exit(f"No audio file in '{folder}/'")
    return tuple(found)


def number(meta, key, low=None, high=None, default=None):
    """slides.txt header value meta[key] as a float in [low, high], default if absent; exits if invalid."""
    if key not in meta:
        return default
    try:
        value = float(meta[key])
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or (low is not None and value < low) or (high is not None and value > high):
        limits = (
            f" from {low:g} to {high:g}" if high is not None else f" of at least {low:g}" if low is not None else ""
        )
        sys.exit(f"slides.txt: '{key}: {meta[key]}' should be a number{limits}")
    return value


def box(meta, key):
    """slides.txt header value 'x,y,w,h' as a tuple of ints, None if absent; exits if invalid."""
    if key not in meta:
        return None
    try:
        x, y, w, h = (int(v) for v in meta[key].split(","))
        valid = x >= 0 and y >= 0 and w > 0 and h > 0
    except ValueError:
        valid = False
    if not valid:
        sys.exit(
            f"slides.txt: '{key}: {meta[key]}' should be x,y,w,h in whole pixels: the top-left corner, width and"
            f" height of the part of the video to show, e.g. '{key}: 960,540,1920,1080'"
        )
    if min(w, h) < MIN_CROP:
        sys.exit(f"slides.txt: '{key}: {meta[key]}' is {w}x{h} pixels; it needs at least {MIN_CROP} on each side")
    return x, y, w, h


def video_options(meta, theme):
    """The video settings from a slides.txt header, validated, else the theme's. drift is a fraction (ppm / 1e6)."""
    options = {
        "blur": number(meta, "blur", 0, default=theme.video.blur),
        "dim": number(meta, "dim", 0, 1, default=theme.video.dim),
        "crop": {orientation: box(meta, key) for orientation, key in CROP_KEYS.items()},
        "offset": number(meta, "offset"),
        "drift": number(meta, "drift", -1000, 1000),  # ppm; real clocks are within ~100 ppm
        "style": meta.get("style", theme.video.style),
    }
    if options["style"] not in STYLES:
        sys.exit(f"slides.txt: 'style: {options['style']}' should be one of: {', '.join(STYLES)}")
    if options["drift"] is not None:
        if options["offset"] is None:
            sys.exit("slides.txt: 'drift:' only applies together with a manual 'offset:'")
        options["drift"] *= 1e-6
    return options


def preview_arg(text):
    """--preview value 'START[+LEN]' (seconds or m:ss) -> (start, length); LEN defaults to PREVIEW_LENGTH."""
    start, plus, length = text.partition("+")
    try:
        start, length = seconds(start), seconds(length) if plus else PREVIEW_LENGTH
    except ValueError:
        start = length = math.nan
    if not (math.isfinite(start) and math.isfinite(length) and start >= 0 and length > 0):
        raise argparse.ArgumentTypeError(f"'{text}' should be START or START+LENGTH in seconds or m:ss, e.g. 60+15")
    return start, length


def height_arg(text):
    if not text.isdigit() or int(text) % 2 or int(text) < 240:
        raise argparse.ArgumentTypeError(f"'{text}' should be an even number of pixels, e.g. 1080 or 2160")
    return int(text)


def frame_height(orientation, height):
    """Output frame height for a --height (the short side: 1080 = 1920x1080 / 1080x1920)."""
    if height is None or orientation == "landscape":
        return height
    return round(height * 8 / 9) * 2  # 16:9 of the short side, kept even


def coverage(start, end, offset, drift, video_length):
    """The part of the recording's [start, end] that the video covers; exits if none of it is.

    Sync convention (sync.py): video_time = offset + audio_time * (1 + drift).
    """
    rate = 1 + drift
    first, last = max(start, -offset / rate), min(end, (video_length - offset) / rate)
    if first >= last:
        sys.exit(
            f"Recording {start:.1f}-{end:.1f}s is at {offset + start * rate:.1f}-{offset + end * rate:.1f}s in the"
            f" video, which is only {video_length:.1f}s long: there is no picture to show. Check the sync"
            f" (offset/drift) or pick a --preview section inside the video."
        )
    return first, last


def make_video(
    folder, meta, slides, audio, video, duration, theme, tags=None, portrait=True, height=None, preview=None
):
    """Render the blurred lyrics video(s) from the folder's video; returns the output paths."""
    require_ffmpeg(filters=("ass", "gblur"))
    options = video_options(meta, theme)
    if options["offset"] is not None:
        offset, drift = options["offset"], options["drift"] or 0.0
        print(f"Sync from slides.txt: offset {offset:+.3f}s, drift {drift * 1e6:+.1f} ppm")
    else:
        print(f"Syncing '{video.name}' to '{audio.name}'...", flush=True)
        manual = (
            f" find the time in the video at which the recording starts (e.g. a clap) and add it to the header of"
            f" '{folder}/slides.txt' as 'offset: <seconds>'."
        )
        try:
            result = sync.find_sync(video, audio)
        except subprocess.CalledProcessError:  # e.g. the video has no sound track to sync with
            sys.exit(f"Auto-sync failed: could not read the sound of '{video.name}'. To sync by hand,{manual}")
        offset, drift = result.offset, result.drift
        print(f"Sync: offset {offset:+.3f}s, drift {drift * 1e6:+.1f} ppm, confidence {result.confidence:.2f}")
        if result.confidence < sync.MIN_CONFIDENCE:
            sys.exit(
                f"Auto-sync failed (confidence {result.confidence:.2f}, needs {sync.MIN_CONFIDENCE}). Are the video and"
                f" '{audio.name}' the same performance? If so,{manual}"
            )

    start, length = preview or (0.0, None)
    if start >= duration:
        sys.exit(f"--preview starts at {start:.1f}s, after the end of the recording ({duration:.1f}s)")
    end = duration if length is None else min(start + length, duration)
    first, last = coverage(start, end, offset, drift, probe_duration(video, "v:0"))
    if first > start + 0.5 or last < end - 0.5:
        print(f"Note: the video only covers {first:.1f}-{last:.1f}s of the recording; its edge frames are held.")

    source, color = probe_size(video), probe_color(video)
    if color["color_transfer"] in HDR:
        require_ffmpeg(filters=("zscale", "tonemap"))
        print(f"HDR video ({HDR[color['color_transfer']]}, {color['pix_fmt']}): tone-mapping it to SDR")
    subtitles = folder / "subtitles"
    subtitles.mkdir(exist_ok=True)
    name = PREVIEW if preview else folder.name
    outputs = []
    for orientation in ["landscape", "portrait"] if portrait else ["landscape"]:
        size = output_size(orientation, frame_height(orientation, height))
        crop = options["crop"][orientation]
        try:
            framing(source, size, crop)
        except ValueError as e:
            sys.exit(f"slides.txt: '{CROP_KEYS[orientation]}': {e}")
        ass = subtitles / f"{orientation}.ass"
        write_ass(ass, meta, slides, duration, size, theme, options["style"], tags)
        out = folder / (f"{name}.mkv" if orientation == "landscape" else f"{name} (portrait).mkv")
        section = f", {start:.1f}-{end:.1f}s" if preview else ""
        print(f"\nRendering '{out}' ({size[0]}x{size[1]}{section})", flush=True)
        with finished(out) as unfinished:
            render(
                video,
                audio,
                ass,
                unfinished,
                offset,
                drift,
                duration,
                blur=options["blur"],
                dim=options["dim"],
                start=start,
                length=length,
                orientation=orientation,
                height=size[1],
                crop=crop,
                source_size=source,
                color=color,
                fonts=font_path(theme).parent,
            )
        outputs.append(out)
    return outputs


def slideshow_pages(slides, tags, duration, theme):
    """The slideshow's pages, from 0:00: the intro first, consecutive identical pages merged into one."""
    joined = pages(slides, tags, duration, lambda v, r: verse_size(v, r, theme) >= theme.size * MIN_FIT)
    result = [Page(0.0, slides[0][0] if slides else duration, [], [], None)]
    for page in joined:
        if page[2:] == result[-1][2:]:
            result[-1] = result[-1]._replace(end=page.end)
        else:
            result.append(page)
    return result


def crossfades(spans):
    """Per boundary between consecutive spans: the crossfade length, FADE unless the outgoing span is shorter than 2x.

    A fade ends at its boundary, so it runs inside the outgoing span: at most half of it, so that slide is shown in
    full for at least half its span and the fade never starts before the previous one ended (or before 0)."""
    return [min(FADE, (a[1] - a[0]) / 2) for a in spans[:-1]]


def slideshow_command(images, spans, audio, duration, out):
    """ffmpeg argv: image i shows over spans[i] (audio time); each crossfade ends at its boundary."""
    before = [0.0, *crossfades(spans)]
    inputs, graph, last = [], [], "[0:v]"
    for i, (image, (start, end)) in enumerate(zip(images, spans, strict=True)):
        length = end - start + before[i]  # each image starts with the fade into it, before its marker
        inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{length:.6f}", "-i", str(image)]
        graph.append(f"[{i}:v]format=yuv420p,setsar=1[s{i}]")
        if i:
            graph.append(
                f"{last}[s{i}]xfade=transition=fade:duration={before[i]:.6f}:offset={start - before[i]:.6f}[x{i}]"
            )
            last = f"[x{i}]"
        else:
            last = "[s0]"
    graph.append(f"{last}tpad=stop=-1:stop_mode=clone[v]")
    return (
        ["ffmpeg", "-y", "-loglevel", "warning", "-stats", *inputs, "-i", str(audio)]
        + ["-filter_complex", ";".join(graph), "-map", "[v]", "-map", f"{len(images)}:a"]
        + ["-r", str(FPS), "-c:v", "libx264", "-tune", "stillimage", "-crf", "18", "-pix_fmt", "yuv420p"]
        + ["-c:a", "copy", "-t", f"{duration:.6f}", str(out)]  # audio is copied bit-for-bit, never re-encoded
    )


def slideshow(folder, meta, slides, audio, duration, theme, tags=None):
    """Render the slides + audio video; returns its path. tags: themes.labels() per slide."""
    out = folder / "slides"
    out.mkdir(exist_ok=True)
    for old in out.glob("*.png"):
        old.unlink()
    photo = intro_photo(folder, theme)
    images, spans, made = [], [], {}
    for page in slideshow_pages(slides, tags or labels(slides), duration, theme):
        look = (tuple(page.verse), tuple(page.refrain), page.label)
        if look not in made:  # a repeated page (e.g. the same refrain) reuses its image
            made[look] = out / f"{len(made):02}.png"
            slide = verse_slide(page, theme) if page.verse or page.refrain else intro_slide(meta, theme, photo)
            slide.save(made[look])
        images.append(made[look])
        spans.append((page.start, page.end))
    video = folder / f"{folder.name}.mkv"
    with finished(video) as unfinished:
        subprocess.run(slideshow_command(images, spans, audio, duration, unfinished), check=True)
    return video


def generate(folder, portrait=True, height=None, preview=None):
    meta, slides, refrains = parse(folder)
    if untimed := sum(t is None for t, _ in slides):
        sys.exit(
            f"{untimed} of {len(slides)} slides in '{folder}/slides.txt' still need a time: replace each [?] with the"
            " time it starts in the recording, e.g. [1:23]"
        )
    theme = load_theme(meta.get("theme") or DEFAULT)
    tags = labels(slides, refrains)
    audio, video = media(folder)
    duration = probe_duration(audio)
    times = [0.0, *(t for t, _ in slides), duration]
    if any(a >= b for a, b in zip(times, times[1:], strict=False)):
        sys.exit(
            f"Timings in '{folder}/slides.txt' must increase and fit in the audio ({duration:.0f}s): {times[1:-1]}"
        )
    if video:
        outputs = make_video(folder, meta, slides, audio, video, duration, theme, tags, portrait, height, preview)
    elif preview:
        sys.exit(f"--preview needs a video (mp4/mov/m4v) in '{folder}/'; without one it makes a slideshow")
    else:
        if height or not portrait:
            print("Note: --height and --no-portrait are for videos; this folder has none, so they're ignored.")
        outputs = [slideshow(folder, meta, slides, audio, duration, theme, tags)]
    wrote = "".join(f"\nWrote '{p}'" for p in outputs)
    if preview:
        return print(wrote)
    text = youtube_text(meta, [body for _, body in slides if body], theme)
    (folder / "youtube.txt").write_text(text, encoding="utf-8")
    print(f"{wrote}\n\n--- YouTube title + description (saved to '{folder}/youtube.txt') ---\n{text}")


def main():
    parser = argparse.ArgumentParser(
        prog="hymnboard",
        description=__doc__,
        epilog="examples: hymnboard (open the page in the browser) | hymnboard rec.wav [clip.mp4] (set up) |"
        " hymnboard --pick (choose a folder to build) |"
        " hymnboard 'Hark! The Herald Angels Sing' --preview 1:00+15 (build that folder)",
    )
    parser.add_argument(
        "paths",
        nargs="*",
        type=Path,
        metavar="PATH",
        help="RECORDING [VIDEO]: set up a new hymn folder | FOLDER: build that hymn folder",
    )
    parser.add_argument("--pick", action="store_true", help="choose a hymn that has no video yet, and build it")
    parser.add_argument("--no-portrait", action="store_true", help="video: build landscape only, not also portrait")
    parser.add_argument("--height", type=height_arg, help="video: short side in pixels (default 1080; 2160 = 4K)")
    parser.add_argument(
        "--preview",
        type=preview_arg,
        metavar="START[+LEN]",
        help=f"video: render only LEN (default {PREVIEW_LENGTH:g}) seconds from START (s or m:ss) to preview*.mkv",
    )
    parser.add_argument("--title", help="set up: the hymn name, instead of asking")
    parser.add_argument("--subtitle", help='set up: the subtitle (author / composer), instead of asking; "" for none')
    parser.add_argument("--theme", help="set up: the theme (a folder in themes/), instead of asking")
    args = parser.parse_args()
    if args.pick and args.paths:
        parser.error("--pick lets you choose the folder: leave out PATH")
    if not (args.pick or args.paths):
        parser.error("add a recording, a hymn folder or --pick (only `hymnboard` on its own opens the page)")
    for path in args.paths:
        if not path.exists():
            sys.exit(f"No such folder or file: '{path}'")
    if args.paths and not args.paths[0].is_dir():
        audio = [p for p in args.paths if p.suffix.lower() in AUDIO]
        video = [p for p in args.paths if p.suffix.lower() in VIDEO]
        if len(audio) != 1 or len(video) > 1 or len(audio) + len(video) != len(args.paths):
            parser.error(f"to set up a hymn, give one recording ({', '.join(sorted(AUDIO))}) and optionally one video")
        if args.no_portrait or args.height or args.preview:
            parser.error("--no-portrait, --height and --preview are for building a folder, not setting one up")
        create(audio[0], video[0] if video else None, args.title, args.subtitle, args.theme)
        return
    if any(a is not None for a in (args.title, args.subtitle, args.theme)):
        parser.error("--title, --subtitle and --theme are for setting up a hymn, not building a folder")
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        sys.exit("ffmpeg not found. Install ffmpeg (with ffprobe) with your system's package manager.")
    require_ffmpeg(filters=("xfade", "tpad"), encoders=("libx264",))
    if args.paths:
        if len(args.paths) > 1:
            parser.error("give one hymn folder to build")
        folder = args.paths[0].resolve()
        if not (folder / "slides.txt").is_file():
            sys.exit(f"No slides.txt in '{folder}/': not a hymn folder")
    else:
        pending = sorted(p.parent for p in HYMNS.glob("*/slides.txt") if not videos(p.parent))
        if not pending:
            sys.exit("No folders waiting for a video. Start one with: uv run hymnboard recording.wav [video.mp4]")
        for i, folder in enumerate(pending, 1):
            print(f"{i}. {folder.name}")
        choice = input("Generate which? [1]: ").strip() or "1"
        while not (choice.isdigit() and 0 < int(choice) <= len(pending)):
            choice = input(f"Type a number from 1 to {len(pending)}: ").strip()
        folder = pending[int(choice) - 1]
    try:
        generate(folder, portrait=not args.no_portrait, height=args.height, preview=args.preview)
    except subprocess.CalledProcessError as e:  # ffprobe/ffmpeg on a corrupt or unreadable file
        sys.exit(failed(e))
