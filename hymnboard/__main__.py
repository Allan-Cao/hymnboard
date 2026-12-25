"""The `hymnboard` command: on its own it opens the browser page (web.py), with arguments it is the CLI (hymn.py)."""

import sys


def main():
    if len(sys.argv) > 1:
        from hymnboard import hymn

        hymn.main()
    else:
        from hymnboard import web  # only here: terminal use has no need of the server

        web.main()


if __name__ == "__main__":
    main()
