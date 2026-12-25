import re
import shutil

import pytest
from PIL import Image, ImageFont

from organ_recordings import hymn, themes
from organ_recordings.themes import ass_scale, font, font_path, load_theme, theme_names

SHIPPED = themes.THEMES
META = {"title": "Hark", "subtitle": "J. G. Walther (1684-1748)"}


@pytest.fixture
def mine(tmp_path, monkeypatch):
    """A themes folder holding "mine", a copy of hymnal; returns its path."""
    shutil.copytree(SHIPPED / "hymnal", tmp_path / "themes" / "mine")
    monkeypatch.setattr(themes, "THEMES", tmp_path / "themes")
    return tmp_path / "themes" / "mine"


def add(folder, text):
    with (folder / "theme.toml").open("a", encoding="utf-8") as f:
        f.write(text)


def test_shipped_themes():
    assert theme_names() == ["frost", "hymnal", "night"]
    families = {"frost": "Crimson Pro", "hymnal": "Libre Caslon Text", "night": "IM FELL English"}
    for name, family in families.items():
        theme = load_theme(name)
        assert theme.family == family and (theme.folder / "OFL.txt").is_file()
        assert theme.video == themes.Video() and theme.youtube == themes.YOUTUBE
        for italic in (False, True):
            path = font_path(theme, italic)
            assert ImageFont.truetype(path, 20).getname() == (family, "Italic" if italic else "Regular")
            assert 1.1 < ass_scale(path) < 1.4
    assert ass_scale(font_path(load_theme("hymnal"))) == pytest.approx((1940 + 520) / 2000)


@pytest.mark.parametrize("name", ["Night", "", ".", "../themes/night", str(SHIPPED / "night")])
def test_unknown_theme(name):
    with pytest.raises(SystemExit, match="should be one of: frost, hymnal, night"):
        load_theme(name)


def test_theme_is_read_again_after_an_edit(mine):
    before = load_theme("mine")
    assert before.accent == "#9A2B22"
    old = font(font_path(before), 40).getlength("Gloria"), ass_scale(font_path(before))
    text = (mine / "theme.toml").read_text().replace("#9A2B22", "#123456").replace("size = 64", "size = 50.5")
    (mine / "theme.toml").write_text(text)
    for style in ("Regular", "Italic"):
        shutil.copy(SHIPPED / "night" / "fonts" / f"{style}.ttf", mine / "fonts")
    after = load_theme("mine")
    assert (after.accent, after.size, after.family) == ("#123456", 50.5, "IM FELL English")
    assert (font(font_path(after), 40).getlength("Gloria"), ass_scale(font_path(after))) != old


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('colour = "#000000"\n', "mine/theme.toml: unknown key 'colour'; it should be one of: background, lyrics"),
        ("[video]\nsize = 3\n", r"\[video\] unknown key 'size'; it should be one of: blur, dim, style, lyrics"),
        ('[youtube]\ntitle = "x"\n', r"\[youtube\] unknown key 'title'; it should be one of: hymn, piece"),
        ('[youtube.hymn]\ntags = "x"\n', r"\[youtube.hymn\] unknown key 'tags'"),
        ("[youtube.piece]\ntitle = 3\n", r"\[youtube.piece\] 'title = 3' should be text in quotes"),
        ("video = 3\n", r"'video' should be a section: a line \[video\]"),
        ('[video]\nlyrics = "white"\n', "'lyrics = 'white'' should be a #RRGGBB colour, e.g. lyrics = "),
        ("[video]\nblur = -1\n", "'blur = -1' should be a number of at least 0, e.g. blur = 14"),
        ("[video]\nblur = inf\n", "blur"),
        ("[video]\ndim = 1.5\n", "'dim = 1.5' should be a number from 0 to 1"),
        ("[video]\ndim = true\n", "dim"),
        ('[video]\nstyle = "Band"\n', "'style = 'Band'' should be one of: band, shadow"),
        ("[video]\nlyrics = #FFFFFF\n", r"mine/theme.toml can't be read: .*line \d+.*should look like"),
    ],
)
def test_bad_theme(mine, text, message):
    add(mine, text)
    with pytest.raises(SystemExit, match=message):
        load_theme("mine")


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ('accent = "#9A2B22"', "", "'accent' is missing; it should be a #RRGGBB colour, e.g. accent = "),
        ("size = 64", "size = 0", "'size = 0' should be a number of at least 1"),
        ("size = 64", 'size = "64"', "size"),
        ("#9A2B22", "#9A2B2", "'accent = '#9A2B2'' should be a #RRGGBB colour"),
    ],
)
def test_bad_look(mine, old, new, message):
    path = mine / "theme.toml"
    path.write_text(path.read_text().replace(old, new))
    with pytest.raises(SystemExit, match=message):
        load_theme("mine")


def test_bad_fonts(mine):
    italic = mine / "fonts" / "Italic.ttf"
    shutil.copy(SHIPPED / "night" / "fonts" / "Italic.ttf", italic)
    with pytest.raises(SystemExit, match="Regular.ttf is 'Libre Caslon Text' but Italic.ttf is 'IM FELL English'"):
        load_theme("mine")
    italic.write_bytes(b"not a font")
    with pytest.raises(SystemExit, match="Italic.ttf' is not a usable TrueType font"):
        load_theme("mine")
    italic.unlink()
    with pytest.raises(SystemExit, match="Italic.ttf' is missing: a theme needs fonts/Regular.ttf"):
        load_theme("mine")


def test_video_defaults_come_from_the_theme(mine):
    add(mine, '[video]\nblur = 20\ndim = 0\nstyle = "shadow"\naccent = "#ABCDEF"\n')
    theme = load_theme("mine")
    options = hymn.video_options({"blur": "3"}, theme)  # slides.txt wins
    assert (options["blur"], options["dim"], options["style"]) == (3, 0, "shadow")
    hymn.write_ass(mine / "x.ass", META, [(1.0, "One")], 9.0, (1920, 1080), theme)
    text = (mine / "x.ass").read_text()
    assert re.search("^Style: Title,Libre Caslon Text,[^,]+,&H00EFCDAB,", text, flags=re.M)
    assert re.search("^Style: Verse,Libre Caslon Text,[^,]+,&H00DFE9EE,", text, flags=re.M)  # not set: the default
    assert "Band,,0,0,0," not in text


def test_background_picture(mine, tmp_path):
    folder = tmp_path / "Hark"
    folder.mkdir()
    Image.new("RGB", (8, 8)).save(mine / "a preview.png")  # only background.* counts
    theme = load_theme("mine")
    assert hymn.intro_photo(folder, theme) is None
    Image.new("RGB", (8, 8)).save(mine / "background.jpg")
    assert hymn.intro_photo(folder, theme) == mine / "background.jpg"
    Image.new("RGB", (8, 8)).save(folder / "photo.png")
    assert hymn.intro_photo(folder, theme) == folder / "photo.png"


def test_youtube_text(mine):
    theme = load_theme("mine")
    assert hymn.youtube_text(META, ["One\n{title}", "Two"], theme) == (
        "Hark - Organ Accompaniment / Hymn / Lyrics\n\nOrgan Hymns for Congregational Singing\n"
        "J. G. Walther (1684-1748)\n\nOne\n{title}\n\nTwo\n"
    )
    assert hymn.youtube_text(META, [], theme) == "Hark - J. G. Walther\n\nHark\nJ. G. Walther (1684-1748)\n"
    add(mine, '[youtube.hymn]\ntitle = "{title} ({composer}) {x}"\n[youtube.piece]\ndescription = "Organ: {title}"\n')
    theme = load_theme("mine")
    assert hymn.youtube_text(META, ["One"], theme).startswith("Hark (J. G. Walther) {x}\n\nOrgan Hymns for")
    assert hymn.youtube_text(META, [], theme) == "Hark - J. G. Walther\n\nOrgan: Hark\n"
