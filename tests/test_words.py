import re

import pytest

from organ_recordings.words import body

V1 = "Angels we have heard on high\nSweetly singing o'er the plains"
V2 = "Shepherds, why this jubilee?\nWhy your joyous strains prolong?"
V3 = "Come to Bethlehem and see\nHim whose birth the angels sing"
R = "Gloria in excelsis Deo"


def verses(*texts):
    """The expected body: a refrain for R, a verse for any other text."""
    return "\n".join(f"[?]{' refrain' if text == R else ''}\n{text}\n" for text in texts)


@pytest.mark.parametrize("text", ["", " \r\n\t\n", "1.\n\n2.\n"])
def test_empty(text):
    assert body(text) == ""


@pytest.mark.parametrize("gap", ["\n\n", "\n \t\n\n", "\r\n\r\n"])
def test_blank_lines_separate_verses(gap):
    assert body(f"\n{V1}{gap}{V2}\n\n") == "[?]\n" + V1 + "\n\n[?]\n" + V2 + "\n"


@pytest.mark.parametrize("number", ["{}. ", "{}.", "{}) ", "({}) ", "{} ", "{}\t", "{}\n", "{}.\n"])
@pytest.mark.parametrize("gap", ["\n", "\n\n"])
def test_verse_numbers(number, gap):
    text = gap.join(number.format(n) + verse for n, verse in enumerate([V1, V2, V3], 1))
    assert body(text) == verses(V1, V2, V3)


def test_skipped_verse_numbers():
    assert body(f"1. {V1}\n2. {V2}\n4. {V3}") == verses(V1, V2, V3)


@pytest.mark.parametrize(
    "text",
    [
        "10,000 reasons",
        "3 wise men came riding",
        "1 Lord, 1 faith, 1 birth",
        "We three kings\n3 wise men\n2 by 2",
        "Refrain from sorrow",
        "Verse and song",
    ],
)
def test_numbers_and_words_of_the_lyrics_stay(text):
    assert body(f"{text}\n\n{V2}") == verses(text, V2)


def test_numbers_inside_numbered_verses_stay():
    first, second = "We three kings\n3 wise men came riding", "Born a King\n10,000 angels sing"
    assert body(f"1 {first}\n2 {second}") == verses(first, second)
    first = "We three kings\n2 by 2 came riding"
    assert body(f"1 {first}\n\n2 {second}") == verses(first, second)


@pytest.mark.parametrize(
    "heading", ["Verse {}\n", "[Verse {}]\n", "VERSE {}:\n", "Verse {}\n\n", "verse {}: ", "Stanza {}.\n"]
)
def test_verse_headings(heading):
    assert body(f"{heading.format(1)}{V1}\n\n{heading.format(2)}{V2}") == verses(V1, V2)


@pytest.mark.parametrize(
    "heading",
    ["Refrain\n", "Refrain:\n", "REFRAIN: ", "Chorus\n", "(Chorus)\n", "[Chorus]\n", "(Refrain) ", "Refrain\n\n"],
)
def test_single_refrain_is_repeated(heading):
    assert body(f"1. {V1}\n\n{heading}{R}\n\n2. {V2}\n\n3. {V3}") == verses(V1, R, V2, R, V3, R)


def test_refrain_without_blank_lines():
    assert body(f"1 {V1}\nRefrain: {R}\n2 {V2}") == verses(V1, R, V2, R)


def test_refrain_first():
    assert body(f"Refrain\n{R}\n\n{V1}\n\n{V2}") == verses(R, V1, R, V2, R)


def test_refrain_of_a_single_verse_is_not_repeated():
    assert body(f"Refrain\n{R}\n\n{V1}") == verses(R, V1)


def test_bare_refrain_heading_sings_it_there():
    assert body(f"{V1}\n\nRefrain:\n{R}\n\n{V2}\nRefrain\n\n{V3}\n\n(Refrain)") == verses(V1, R, V2, R, V3, R)
    assert body(f"{V1}\n\nRefrain\n\n{V2}\n\nRefrain: {R}") == verses(V1, R, V2, R)


def test_full_refrains_under_separate_headings():
    text = f"Verse 1\n\n{V1}\n\nChorus\n\n{R}\n\nVerse 2\n\n{V2}\n\nChorus\n\n{R}"
    assert body(text) == verses(V1, R, V2, R)


def test_two_refrains_stay_where_they_are():
    text = f"{V1}\n\nRefrain\n{R}\n\n{V2}\n\nRefrain\nAlleluia\n\n{V3}"
    assert body(text) == verses(V1, R, V2) + "\n[?] refrain\nAlleluia\n\n" + verses(V3)


def test_every_copy_of_a_marked_refrain_is_marked():
    assert body(f"{V1}\n\nRefrain: {R}\n\n{V2}\n\n{R}") == verses(V1, R, V2, R)


def test_repeated_text_without_a_heading_is_left_to_labels():
    assert "refrain" not in body(f"{V1}\n\n{R}\n\n{V2}\n\n{R}")


def test_refrain_heading_without_any_refrain_stays():
    assert body(f"1. {V1}\n\nRefrain\n\n2. {V2}") == verses(V1, "Refrain", V2)


def test_unknown_headings_stay():
    assert body(f"{V1}\n\nBridge\n{V2}\n\nTag:\n{V3}") == verses(V1, f"Bridge\n{V2}", f"Tag:\n{V3}")


def test_bracketed_lines_are_not_markers():
    result = body(f"[Bridge]\n{V1}\n[0:15] {V2}")
    assert re.findall(r"^\[(.+?)\]([^\n]*)$", result, flags=re.M) == [("?", "")]
    assert "[Bridge]" in result and "[0:15] Shepherds" in result
    assert body("\n".join(result.splitlines()[1:])) == result
