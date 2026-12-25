"""Turn pasted hymn words into the body of slides.txt, every slide still without a time ("[?]")."""

import re

# A heading alone on its line, or closed by ":" or a bracket before the words: "Verse 1", "(Chorus)", "Refrain: Gloria"
HEADING = re.compile(r"[\[(]?\s*(?:(refrain|chorus)|verse|stanza)\s*\d*\s*(?:[\])]:?|:|\.?$)\s*(.*)", re.I)
# "1.", "1)", "(1)" or a number alone on its line, but not "10,000 reasons" or "3.5"
NUMBER = re.compile(r"(?:\(?\d{1,2}[.)](?!\d)|\d{1,2}$)\s*(.*)")


def bare_numbers(lines: list[str]) -> set[int]:
    """Indices of the lines that open a verse with a bare "1 ", "2 "...: only a run counting up from 1, at least two
    long, and only at the start of a paragraph if there are any blank lines. Other numbers belong to the words."""
    run = []
    for i, line in enumerate(lines):
        if line.split()[:1] == [str(len(run) + 1)] and (i == 0 or not lines[i - 1] or "" not in lines):
            run.append(i)
    return set(run) if len(run) > 1 else set()


def split(text: str) -> list[tuple[str | None, list[str]]]:
    """The pasted slides as (heading, lines): "Refrain" or "Chorus", "" for a verse heading or number, None if none."""
    lines = [line.strip() for line in text.strip().splitlines()]
    bare = bare_numbers(lines)
    slides = [(None, [])]
    for i, line in enumerate(lines):
        if heading := HEADING.match(line):
            slides.append((heading[1] or "", []))
            line = heading[2]
        elif number := NUMBER.match(line):
            slides.append(("", []))
            line = number[1]
        elif i in bare:
            slides.append(("", []))
            line = line.split(maxsplit=1)[1]
        elif not line and (slides[-1][0] or slides[-1][1]):  # a blank line below "Verse 1" doesn't end the verse
            slides.append((None, []))
        if line:
            slides[-1][1].append(line)
    return [(heading, lines) for heading, lines in slides if heading or lines]


def body(text: str) -> str:
    """The slides.txt body for pasted lyrics: a "[?]" or "[?] refrain" marker above each slide. A refrain given once is
    repeated after every verse; a "Refrain" heading without words repeats it there. Unknown headings stay as text."""
    slides = split(text)
    given = [lines for heading, lines in slides if heading and lines]  # the refrains' words
    for (heading, lines), (following, words) in zip(slides, slides[1:], strict=False):
        # "Refrain", a blank line, then its words
        if heading and not lines and following is None and (not given or words in given):
            lines += words
            given.append(lines)
            words.clear()
    result, sung = [], given[0] if given else None
    for heading, lines in slides:
        if heading and not lines:
            lines = sung or [heading]  # no refrain anywhere: keep the heading, so it's seen
        if lines:
            refrain = lines in given
            sung = lines if refrain else sung
            result.append((refrain, lines))
    if len(given) == 1 and sum(not refrain for refrain, _ in result) > 1:
        for i in range(len(result), 0, -1):  # backwards, as inserting shifts what follows
            if not result[i - 1][0] and not (i < len(result) and result[i][0]):
                result.insert(i, (True, given[0]))
    # A leading space keeps a "[Bridge]" line from being read as a marker; slides ignore it
    return "\n".join(
        "\n".join(["[?] refrain" if refrain else "[?]", *(f" {x}" if x[0] == "[" else x for x in lines), ""])
        for refrain, lines in result
    )
