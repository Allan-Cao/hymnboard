"""Slide themes: the folders in themes/ (colours, fonts, video and YouTube defaults), refrain detection and labels."""

import math
import re
import struct
import sys
import tomllib
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import NamedTuple

from PIL import ImageFont

from organ_recordings.constants import STYLES
from organ_recordings.video import BLUR, DIM

THEMES = Path(__file__).resolve().parents[1] / "themes"  # themes/<name>/theme.toml, fonts/, background.jpg (optional)
DEFAULT = "hymnal"
LINE_HEIGHT = 1.45  # line pitch, in font sizes (em)
TITLE = 1.7  # title size, in lyrics sizes
SUBTITLE = 0.8  # subtitle size, in lyrics sizes
LABEL = 26  # corner label size at 1080p (short side), px
TRACKING = 0.12  # extra space between the label's capitals, in label sizes


class Video(NamedTuple):
    """A theme's [video] section: defaults for slides.txt's keys, and the lyric colours (light, over dimmed video)."""

    blur: float = BLUR
    dim: float = DIM
    style: str = "band"
    lyrics: str = "#EEE9DF"
    accent: str = "#D9C9A8"
    label: str = "#8E99A3"


class Wording(NamedTuple):
    """youtube.txt, with {title} {subtitle} {composer} {lyrics} to fill in."""

    title: str
    description: str


YOUTUBE = {  # a recording with words / without
    "hymn": Wording(
        "{title} - Organ Accompaniment / Hymn / Lyrics",
        "Organ Hymns for Congregational Singing\n{subtitle}\n\n{lyrics}",
    ),
    "piece": Wording("{title} - {composer}", "{title}\n{subtitle}"),
}


class Theme(NamedTuple):
    folder: Path
    family: str  # family name inside the font files (what libass matches)
    background: str
    lyrics: str
    accent: str  # title and refrains
    label: str  # the corner label
    size: float  # lyrics font size (em, px) at 1920x1080
    video: Video
    youtube: dict[str, Wording]  # keys as YOUTUBE


def _number(low, high=math.inf):
    return lambda v: type(v) in (int, float) and math.isfinite(v) and low <= v <= high


# theme.toml: key -> (is a value valid, what it should be, example), or a section's keys
COLOUR = (lambda v: isinstance(v, str) and re.fullmatch("#[0-9A-Fa-f]{6}", v), "a #RRGGBB colour", '"#9A2B22"')
TEXT = (lambda v: isinstance(v, str), "text in quotes", '"{title} - {composer}"')
LOOK = {
    **dict.fromkeys(["background", "lyrics", "accent", "label"], COLOUR),
    "size": (_number(1), "a number of at least 1", "64"),
}
KEYS = {
    **LOOK,
    "video": {
        "blur": (_number(0), "a number of at least 0", "14"),
        "dim": (_number(0, 1), "a number from 0 to 1", "0.2"),
        "style": (lambda v: v in STYLES, f"one of: {', '.join(STYLES)}", '"band"'),
        **dict.fromkeys(["lyrics", "accent", "label"], COLOUR),
    },
    "youtube": dict.fromkeys(YOUTUBE, dict.fromkeys(Wording._fields, TEXT)),
}


def _check(file, data, keys, section=""):
    """Exits at the first key in data (theme.toml, or a section of it) that is unknown or has an invalid value."""
    where = f"{file}: [{section}]" if section else f"{file}:"
    for key, value in data.items():
        if key not in keys:
            sys.exit(f"{where} unknown key '{key}'; it should be one of: {', '.join(keys)}")
        if isinstance(keys[key], dict):
            name = f"{section}.{key}".lstrip(".")
            if not isinstance(value, dict):
                sys.exit(f"{where} '{key}' should be a section: a line [{name}] with its keys below it")
            _check(file, value, keys[key], name)
            continue
        valid, what, example = keys[key]
        if not valid(value):
            sys.exit(f"{where} '{key} = {value!r}' should be {what}, e.g. {key} = {example}")


def theme_names() -> list[str]:
    return sorted(p.parent.name for p in THEMES.glob("*/theme.toml"))


def load_theme(name: str) -> Theme:
    """The theme in themes/<name>/, read from disk on every call; exits if there is none or it has a mistake."""
    if name not in theme_names():
        sys.exit(f"No theme '{name}' in '{THEMES}/'. 'theme:' should be one of: {', '.join(theme_names())}")
    folder, file = THEMES / name, f"themes/{name}/theme.toml"
    try:
        data = tomllib.loads((folder / "theme.toml").read_text(encoding="utf-8-sig"))
    except ValueError as e:  # TOML or utf-8
        sys.exit(f'{file} can\'t be read: {e}. Lines should look like: accent = "#9A2B22"')
    _check(file, data, KEYS)
    for key, (_, what, example) in LOOK.items():
        if key not in data:
            sys.exit(f"{file}: '{key}' is missing; it should be {what}, e.g. {key} = {example}")
    font.cache_clear()  # the files may have been replaced
    ass_scale.cache_clear()
    regular, italic = (_family(folder / "fonts" / f"{style}.ttf") for style in ("Regular", "Italic"))
    if regular != italic:
        sys.exit(f"themes/{name}/fonts/: Regular.ttf is '{regular}' but Italic.ttf is '{italic}'; use one font family")
    youtube = data.get("youtube", {})
    return Theme(
        folder,
        regular,
        **{key: data[key] for key in LOOK},
        video=Video(**data.get("video", {})),
        youtube={form: wording._replace(**youtube.get(form, {})) for form, wording in YOUTUBE.items()},
    )


def font_path(theme: Theme, italic: bool = False) -> Path:
    return theme.folder / "fonts" / f"{'Italic' if italic else 'Regular'}.ttf"


@cache
def font(path: Path, size: float) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def _tables(data):
    """Table tag -> offset in a TrueType file."""
    count = struct.unpack_from(">H", data, 4)[0]
    return {data[12 + 16 * i : 16 + 16 * i]: struct.unpack_from(">I", data, 20 + 16 * i)[0] for i in range(count)}


def _family(path):
    """The font's family name (name ID 1, Windows): what libass matches, unlike PIL's getname() ("EB Garamond" for
    EB Garamond Medium). Exits if the file is missing or not a font."""
    if not path.is_file():
        sys.exit(f"'{path}' is missing: a theme needs fonts/Regular.ttf and fonts/Italic.ttf")
    try:
        ImageFont.truetype(path, 20)
        data = path.read_bytes()
        table = _tables(data)[b"name"]
        count, strings = struct.unpack_from(">HH", data, table + 2)
        for i in range(count):
            platform, _, _, name_id, length, offset = struct.unpack_from(">6H", data, table + 6 + 12 * i)
            if (platform, name_id) == (3, 1):
                start = table + strings + offset
                return data[start : start + length].decode("utf-16-be")
    except (OSError, KeyError, ValueError, struct.error):
        pass
    sys.exit(f"'{path}' is not a usable TrueType font (.ttf)")


@cache
def ass_scale(path: Path) -> float:
    """ASS font size per em for this font: libass sizes a font by its OS/2 usWinAscent + usWinDescent."""
    data = path.read_bytes()
    offsets = _tables(data)
    units_per_em = struct.unpack_from(">H", data, offsets[b"head"] + 18)[0]
    ascent, descent = struct.unpack_from(">HH", data, offsets[b"OS/2"] + 74)
    return (ascent + descent) / units_per_em


def normalise(text: str) -> str:
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def labels(slides: list[tuple[float, str]], refrains: list[bool] | None = None) -> list[tuple[str | None, bool]]:
    """Per slide: (corner label, is refrain). refrains: the slides marked "[m:ss] refrain"; None to detect them: a
    slide whose text occurs more than once in the hymn is a refrain. The other slides with text are numbered verses;
    an empty slide (the intro again) has no label."""
    texts = [normalise(text) for _, text in slides]
    if refrains is None:
        refrains = [texts.count(t) > 1 for t in texts]
    result, verse = [], 0
    for text, refrain in zip(texts, refrains, strict=True):
        if not text:
            result.append((None, False))
        elif refrain:
            result.append(("REFRAIN", True))
        else:
            verse += 1
            result.append((f"VERSE {verse}", False))
    return result


class Page(NamedTuple):
    """What one slide shows from start to end. Both line lists empty: the intro (title card) again."""

    start: float
    end: float
    verse: list[str]  # lines in the lyrics colour
    refrain: list[str]  # lines in the accent colour, italic: below the verse, one line apart, or on their own
    label: str | None  # corner label


def pages(
    slides: list[tuple[float, str]],
    tags: list[tuple[str | None, bool]],
    duration: float,
    fits: Callable[[list[str], list[str]], bool] = lambda verse, refrain: True,
) -> list[Page]:
    """The slides (with their labels()) as pages. A refrain right after a verse joins the verse's page (keeping its
    label, so the refrain's marker changes nothing) when fits(verse, refrain) says they fit on one page."""
    result = []
    ends = [*(t for t, _ in slides[1:]), duration]
    for (start, text), end, (label, refrain) in zip(slides, ends, tags, strict=False):  # no slides: ends is [duration]
        lines = normalise(text).splitlines()
        last = result[-1] if result else None
        if refrain and last and last.verse and not last.refrain and fits(last.verse, lines):
            result[-1] = last._replace(end=end, refrain=lines)
        else:
            result.append(Page(start, end, [] if refrain else lines, lines if refrain else [], label))
    return result
