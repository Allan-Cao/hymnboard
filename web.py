"""The local page for making hymn videos: `uv run web.py` serves it on this computer only and opens the browser.

slides.txt stays the only record of a hymn; this edits it and calls hymn.py. JSON in and out; errors are
{"error": message for the user}: 400 for a mistake to correct, 404 for no such hymn, 409 for a file changed on disk.

NAME is a hymn's folder name. HEADER is {key: text} of slides.txt's header lines (title, subtitle, theme and the
settings blur, dim, style, crop, crop_portrait, offset, drift): in a request, a key left out stays as it is and a blank
setting is removed. WORDS is everything from the first [m:ss] / [?] marker on, "" for title slide only; if it doesn't
start with a marker, [?] is put in front. Times (built, saved) are seconds since 1970, or null.

GET    /api/hymns              {hymns: [{name, title, subtitle, theme, duration, slides, untimed, built, files}],
                               themes: [{name, blur, dim, style...}]}; one that can't be read is {name, error}
POST   /api/uploads/FILENAME   raw file as the body (fetch(url, {method: "POST", body: file})) -> {id}
POST   /api/hymns              {title, subtitle, theme, words, audio: id, video: id or null} -> {name}
                               the uploads are gone afterwards, also after an error: send them again
GET    /api/hymns/NAME         {name, folder, header, words, version, saved, audio, clip (file names; clip or null),
                               duration, built, files: [paths]}
PUT    /api/hymns/NAME         {version, header, words} -> {version}; 409 if version isn't the file on disk: nothing is
                               saved; GET it again for that version, or for the version to overwrite it with
GET    /api/hymns/NAME/audio   the recording (range requests work)
GET    /api/hymns/NAME/peaks   {peaks: [2000 numbers, 0 to 1]}
POST   /api/hymns/NAME/open    shows the folder in the file manager -> {}
POST   /api/words              {text: pasted lyrics} -> {words}
POST   /api/preview            {name (null: a hymn not created yet), header, words, slide: 0 title, 1 first marker...,
                               shape: "landscape" or "portrait" (only used with a clip)} -> PNG
POST   /api/youtube            {name, header, words} as for a preview -> {title, description}, worked out from them. Not
                               read from youtube.txt: each build writes that anew
POST   /api/hymns/NAME/build   as PUT: saves, then starts the build -> {version}; 400 if one is running
GET    /api/build              the last build: {name, state: "running" / "done" / "failed", progress: 0 to 1, error}, or
                               {state: null}. With a clip, landscape is the first half of progress, portrait the second
DELETE /api/build              stops it (it becomes "failed") -> {}
"""

import argparse
import errno
import hashlib
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import webbrowser
from pathlib import Path
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer

import numpy as np
from bottle import Bottle, abort, request, response, static_file

import hymn
import sync
import words
from lyrics import write_ass
from themes import DEFAULT, labels, load_theme, theme_names
from video import build_command, output_size

PAGE = Path(__file__).resolve().parent / "page"
PORT = 8437
UPLOAD = ".upload-"  # HYMNS/.upload-*/FILENAME: on the hymns' filesystem, so that hymn.create() can link the clip
KEPT = "title", "subtitle", "theme"  # header lines that stay when blank
SETTINGS = "blur", "dim", "style", "crop", "crop_portrait", "offset", "drift"
SPAN = 100.0  # s: a preview's made-up time per slide, as they may have none yet
LOCK = threading.Lock()  # one save or build start at a time
ERRORS = SystemExit, subprocess.CalledProcessError

app = Bottle()


def message(error):
    return hymn.failed(error) if isinstance(error, subprocess.CalledProcessError) else str(error.code)


@app.install
def report_errors(callback):
    """hymn.py's and themes.py's exit messages, and failed ffmpeg runs, are answers to the user."""

    def run(*args, **kwargs):
        try:
            return callback(*args, **kwargs)
        except ERRORS as e:
            abort(400, message(e))

    return run


@app.hook("before_request")
def only_this_page():
    """Other sites open in the browser must not reach the server, by its address or by a name pointing to it."""
    host, port = request.get_header("Host"), request.environ["SERVER_PORT"]
    if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
        abort(403, "Unknown host")
    if request.get_header("Origin", f"http://{host}") != f"http://{host}":
        abort(403, "Unknown origin")


@app.hook("after_request")
def revalidate():
    response.set_header("Cache-Control", "no-cache")


def error_json(error):
    response.content_type = "application/json"
    return json.dumps({"error": error.body})


app.default_error_handler = error_json


def body():
    return request.json if isinstance(request.json, dict) else abort(400, "Expected a JSON object")


def find(name):
    """The hymn's folder: name is only ever compared with the ones there are."""
    found = [p.parent for p in hymn.HYMNS.glob("*/slides.txt") if p.parent.name == name]
    return found[0] if found else abort(404, f"There is no hymn '{name}'")


def read(folder):
    """slides.txt's text and its version."""
    data = (folder / "slides.txt").read_bytes()
    return data.decode("utf-8-sig").replace("\r\n", "\n"), hashlib.sha256(data).hexdigest()


def split(text):
    """slides.txt's text -> (header part, from the first marker on)"""
    marker = hymn.MARKER.search(text)
    at = marker.start() if marker else len(text)
    return text[:at], text[at:]


def edit(text, header, new):
    """slides.txt's text with the changed header lines and the words replaced; comments and other lines stay."""
    head, tail = split(text)
    if head and not head.endswith("\n"):
        head += "\n"
    meta = dict(hymn.HEADER.findall(head))
    for key in (*KEPT, *SETTINGS):
        value = header.get(key)
        if value is None or value == meta.get(key, ""):
            continue
        value = " ".join(str(value).split())  # one line, whatever was sent
        line = f"{key}: {value}\n" if value or key in KEPT else ""
        head, found = re.subn(rf"^{key}:.*\n", lambda _, line=line: line, head, flags=re.M)
        if not found:
            at = max((m.end() + 1 for m in hymn.HEADER.finditer(head)), default=0)
            head = head[:at] + line + head[at:]
    new = "\n".join(new.splitlines()).strip("\n") if new.strip() else ""
    if new and not hymn.MARKER.match(new):
        new = f"[?]\n{new}"  # else they would be read as header lines
    if new != tail.strip("\n"):
        head += "\n" if new and not head.endswith("\n\n") else ""
        tail = new and f"{new}\n"
    return head + tail


def write(folder, text):
    new = folder / ".slides.txt.new"
    new.write_text(text, encoding="utf-8")
    new.replace(folder / "slides.txt")


def save(folder):
    """Save the request's edits, unless the file is no longer the version they were made to; returns the new version."""
    data, (text, version) = body(), read(folder)
    if data.get("version") != version:
        abort(409, "slides.txt was changed outside this page")
    new = edit(text, data["header"], data["words"])
    if new != text:
        write(folder, new)
    return {"version": read(folder)[1]}


def modified(path):
    return path.stat().st_mtime if path.is_file() else 0


def videos(folder):
    """{built, files}: when the newest video was written, and the videos' paths."""
    files = hymn.videos(folder)
    return {"built": max(map(modified, files), default=None), "files": [str(p) for p in files]}


def rows(names, describe):
    """The rows of a list; a hymn or theme with a mistake doesn't hide the others."""
    for name in sorted(names):
        try:
            yield {"name": name, **describe(name)}
        except ERRORS as e:
            yield {"name": name, "error": message(e)}


def summary(name):
    folder = hymn.HYMNS / name
    meta, slides, _ = hymn.parse(folder)
    counts = {"slides": len(slides), "untimed": sum(t is None for t, _ in slides)}
    duration = hymn.probe_duration(hymn.media(folder)[0])
    return {**{key: meta.get(key, "") for key in KEPT}, "duration": duration, **counts, **videos(folder)}


@app.get("/api/hymns")
def list_hymns():
    hymns = rows((p.parent.name for p in hymn.HYMNS.glob("*/slides.txt")), summary)
    return {"hymns": list(hymns), "themes": list(rows(theme_names(), lambda name: load_theme(name).video._asdict()))}


@app.post("/api/uploads/<filename>")
def receive(filename):
    if Path(filename).suffix.lower() not in hymn.AUDIO | hymn.VIDEO:
        abort(400, f"'{filename}' is not a recording or a video: {', '.join(sorted(hymn.AUDIO | hymn.VIDEO))}")
    hymn.HYMNS.mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=UPLOAD, dir=hymn.HYMNS))
    left = request.content_length
    try:
        with open(folder / filename, "wb") as file:  # not request.body: that is kept in /tmp, which may be memory
            while left > 0 and (chunk := request.environ["wsgi.input"].read(min(left, 1 << 20))):
                file.write(chunk)
                left -= len(chunk)
        if left:
            abort(400, f"'{filename}' did not arrive completely")
    except BaseException:
        shutil.rmtree(folder)
        raise
    return {"id": folder.name}


@app.post("/api/hymns")
def new_hymn():
    data = body()
    uploads = {p.name: p for p in hymn.HYMNS.glob(f"{UPLOAD}*")}
    sent = [uploads.get(data.get(key)) for key in ("audio", "video")]
    try:
        audio, video = (next(upload.iterdir()) if upload else None for upload in sent)
        if not audio:
            abort(400, "Choose the recording first")
        folder = hymn.create(audio, video, *(str(data.get(key) or "") for key in KEPT))
        write(folder, edit(read(folder)[0], {}, data.get("words") or ""))  # instead of the template's example verses
    finally:
        for upload in filter(None, sent):
            shutil.rmtree(upload)
    return {"name": folder.name}


@app.get("/api/hymns/<name>")
def open_hymn(name):
    folder = find(name)
    text, version = read(folder)
    head, tail = split(text)
    audio, clip = hymn.media(folder)
    return {
        "name": name,
        "folder": str(folder),
        "header": dict(hymn.HEADER.findall(head)),
        "words": tail.strip("\n"),
        "version": version,
        "saved": modified(folder / "slides.txt"),
        "audio": audio.name,
        "clip": clip and clip.name,
        "duration": hymn.probe_duration(audio),
        **videos(folder),
    }


@app.put("/api/hymns/<name>")
def save_hymn(name):
    with LOCK:
        return save(find(name))


@app.get("/api/hymns/<name>/audio")
def recording(name):
    folder = find(name)
    return static_file(hymn.media(folder)[0].name, root=folder)


@app.get("/api/hymns/<name>/peaks")
def peaks(name):
    sound = np.abs(sync.load_mono(hymn.media(find(name))[0]).astype(float))
    loudest = np.maximum.reduceat(sound, np.linspace(0, len(sound), 2000, endpoint=False, dtype=int))
    return {"peaks": (loudest / (loudest.max() or 1)).round(3).tolist()}


@app.post("/api/hymns/<name>/open")
def show_folder(name):
    subprocess.Popen(["xdg-open", find(name)])
    return {}


@app.post("/api/words")
def paste():
    return {"words": words.body(body()["text"])}


def unsaved(data):
    """(folder or None, meta, slides, refrains, theme) of a hymn with the request's edits, which aren't saved."""
    folder = find(data["name"]) if data.get("name") else None
    text = edit(read(folder)[0] if folder else "", data["header"], data["words"])
    meta, slides, refrains = hymn.parse_text(text, folder or hymn.HYMNS)
    return folder, meta, slides, refrains, load_theme(meta.get("theme") or DEFAULT)


@app.post("/api/youtube")
def youtube():
    _, meta, slides, _, theme = unsaved(body())
    title, _, description = hymn.youtube_text(meta, [text for _, text in slides if text], theme).partition("\n\n")
    return {"title": title, "description": description.strip()}


@app.post("/api/preview")
def preview():
    data = body()
    folder, meta, slides, refrains, theme = unsaved(data)
    tags, clip = labels(slides, refrains), folder and hymn.media(folder)[1]
    if data["slide"] not in range(len(slides) + 1):
        abort(404, "There is no such slide")
    slides = [(i * SPAN, text) for i, (_, text) in enumerate(slides, 1)]
    end, at = (len(slides) + 1) * SPAN, data["slide"] * SPAN + 1  # 1 s in: faded in, and on a long verse's first page
    response.content_type = "image/png"
    if clip:
        return still(meta, slides, tags, clip, theme, end, at, data["shape"])
    page = next(p for p in hymn.slideshow_pages(slides, tags, end, theme) if p.start <= at < p.end)
    photo = hymn.intro_photo(folder or theme.folder / "fonts", theme)  # no folder yet: only the theme's own
    words_page = page.verse or page.refrain
    image = hymn.verse_slide(page, theme) if words_page else hymn.intro_slide(meta, theme, photo)
    image.save(png := io.BytesIO(), "PNG")
    return png.getvalue()


def still(meta, slides, tags, clip, theme, end, at, shape):
    """The video's frame at time at, over the picture from the middle of the clip."""
    hymn.require_ffmpeg(filters=("ass", "gblur"))
    options = hymn.video_options(meta, theme)
    offset = hymn.probe_duration(clip, "v:0") / 2 - at
    with tempfile.TemporaryDirectory() as scratch:
        ass, out = Path(scratch, "lyrics.ass"), Path(scratch, "still.png")
        write_ass(ass, meta, slides, end, output_size(shape), theme, options["style"], tags)
        look = {"blur": options["blur"], "dim": options["dim"], "crop": options["crop"][shape], "orientation": shape}
        try:
            command = build_command(
                clip, None, ass, out, offset, 0, end, start=at, fonts=theme.folder / "fonts", **look
            )
        except ValueError as e:
            sys.exit(f"slides.txt: '{hymn.CROP_KEYS[shape]}': {e}")
        subprocess.run(command, check=True, stderr=subprocess.DEVNULL)
        return out.read_bytes()


class Build:
    """hymn.py building a folder, in its own process group: ffmpeg must end with it."""

    def __init__(self, folder):
        self.folder, self.progress, self.error = folder, 0.0, None
        audio, clip = hymn.media(folder)
        self.length, self.videos = hymn.probe_duration(audio), 2 if clip else 1
        self.process = subprocess.Popen(
            [sys.executable, hymn.__file__, folder],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            env=os.environ | {"PYTHONUNBUFFERED": "1"},  # so that an exit message is the last line
            start_new_session=True,
        )
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self):
        """Follow the output: "Rendering ..." before each video of a clip, ffmpeg's "time=0:01:02.5", the last line."""
        rendered, line = 0, ""
        for line in filter(str.strip, self.process.stdout):
            rendered += line.startswith("Rendering ")
            if found := re.search(r"time=(\d+:\d+:[\d.]+)", line):
                part = min(hymn.seconds(found[1]) / self.length, 1)
                self.progress = (max(rendered - 1, 0) + part) / self.videos
        if code := self.process.wait():
            self.error = line.strip() if code > 0 else "The build was stopped"

    def status(self):
        state = "running" if self.reader.is_alive() else "failed" if self.error else "done"
        return {"name": self.folder.name, "state": state, "progress": self.progress, "error": self.error}

    def stop(self):
        if self.process.poll() is None:
            os.killpg(self.process.pid, signal.SIGKILL)
        self.reader.join()


build = None  # the current or last Build


@app.post("/api/hymns/<name>/build")
def start_build(name):
    global build
    folder = find(name)
    with LOCK:
        if build and build.reader.is_alive():
            abort(400, f"'{build.folder.name}' is still being built")
        saved = save(folder)
        build = Build(folder)
    return saved


@app.get("/api/build")
def build_status():
    return build.status() if build else {"state": None}


@app.delete("/api/build")
def stop_build():
    if build:
        build.stop()
    return {}


@app.get("/")
@app.get("/<path:path>")
def page(path="index.html"):
    return static_file(path, root=PAGE)


class Server(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


def serve(port):
    server = Server(("127.0.0.1", port), Quiet)
    server.set_app(app)
    return server


def main():
    parser = argparse.ArgumentParser(description="Make hymn videos on a page in the browser. See README.md.")
    parser.add_argument("--port", type=int, default=PORT, help=f"default {PORT}")
    port = parser.parse_args().port
    url = f"http://127.0.0.1:{port}/"
    try:
        server = serve(port)
    except OSError as e:
        if e.errno != errno.EADDRINUSE:
            raise
        print(f"Already running at {url} (if that is another program, choose another --port)")
        webbrowser.open(url)
        return
    hymn.require_ffmpeg(filters=("xfade", "tpad"), encoders=("libx264",))
    for left_over in hymn.HYMNS.glob(f"{UPLOAD}*"):
        shutil.rmtree(left_over)
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: sys.exit())
    print(f"{url} (Ctrl+C to stop)")
    threading.Thread(target=webbrowser.open, args=[url], daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_build()


if __name__ == "__main__":
    main()
