import subprocess
import sys

import pytest

from hymnboard import __main__ as cli
from hymnboard import hymn, web


@pytest.fixture
def ran(monkeypatch):
    """Which of the two the command handed over to."""
    calls = []
    monkeypatch.setattr(web, "main", lambda: calls.append("page"))
    monkeypatch.setattr(hymn, "main", lambda: calls.append("terminal"))

    def ran(*argv):
        calls.clear()
        monkeypatch.setattr(sys, "argv", ["hymnboard", *argv])
        cli.main()
        return calls

    return ran


def test_no_arguments_open_the_page(ran):
    assert ran() == ["page"]


@pytest.mark.parametrize("argv", [["rec.wav"], ["Hark"], ["--pick"], ["--no-portrait"], ["--help"]])
def test_arguments_are_for_the_terminal(ran, argv):
    assert ran(*argv) == ["terminal"]


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["--no-portrait"], "add a recording, a hymn folder or --pick"),
        (["--height", "720"], "add a recording, a hymn folder or --pick"),
        (["--preview", "60"], "add a recording, a hymn folder or --pick"),
        (["--title", "Hark"], "add a recording, a hymn folder or --pick"),
        (["--pick", "Hark"], "leave out PATH"),
        (["--pick", "--title", "Hark"], "not building a folder"),
    ],
)
def test_flags_that_cannot_be_used(monkeypatch, capsys, argv, message):
    monkeypatch.setattr(sys, "argv", ["hymnboard", *argv])
    with pytest.raises(SystemExit) as exit:
        hymn.main()
    assert exit.value.code == 2 and message in capsys.readouterr().err


def test_terminal_use_does_not_load_the_server():
    code = "import sys; from hymnboard.__main__ import main; sys.argv = ['hymnboard', '--help']\n"
    code += "try: main()\nexcept SystemExit: print('bottle' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], check=True, capture_output=True, text=True).stdout
    assert out.startswith("usage: hymnboard") and out.endswith("False\n")
