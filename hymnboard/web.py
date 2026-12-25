"""The local page for making hymn videos: `uv run hymnboard` serves it on this computer only and opens the browser.

slides.txt stays the only record of a hymn; this edits it and calls hymn.py. JSON in and out; errors are
{"error": message for the user}: 400 for a mistake to correct, 404 for no such hymn, 409 for a file changed on disk.

NAME is a hymn's folder name. HEADER is {key: text} of slides.txt's header lines (title, subtitle, theme and the
settings blur, dim, style, crop, crop_portrait, offset, drift): in a request, a key left out stays as it is and a blank
setting is removed. WORDS is everything from the first [m:ss] / [?] marker on, "" for title slide only; if it doesn't
start with a marker, [?] is put in front. built (the newest video) and saved (slides.txt) are seconds since 1970.

GET    /api/hymns              {hymns: [{name, title, subtitle, theme, duration, untimed, built or null}],
                               themes: [{name, blur, dim, style...}]}; one that can't be read is {name, error}
POST   /api/uploads/FILENAME   raw file as the body (fetch(url, {method: "POST", body: file})) -> {id}
POST   /api/hymns              {title, subtitle, theme, words, audio: id, video: id or null} -> {name}
                               after an error the uploads are still there: send the same ids again
GET    /api/hymns/NAME         {header, words, version, saved, duration, clip: file name or null, built or null,
                               files: [paths of the videos]}
PUT    /api/hymns/NAME         {version, header, words} -> {version}; 409 if version isn't the file on disk: nothing is
                               saved; GET it again for that version, or for the version to overwrite it with
GET    /api/hymns/NAME/audio   the recording (range requests work)
GET    /api/hymns/NAME/peaks   {peaks: [up to 32000 numbers, 0 to 1]}
POST   /api/hymns/NAME/open    shows the folder in the file manager -> {}
POST   /api/words              {text: pasted lyrics} -> {words}
POST   /api/preview            {name (null: a hymn not created yet), header, words, slide: 0 title, 1 first marker...,
                               shape: "landscape" or "portrait" (only used with a clip)} -> PNG
POST   /api/youtube            {name, header, words} as for a preview -> {title, description}, worked out from them. Not
                               read from youtube.txt: each build writes that anew
POST   /api/hymns/NAME/build   as PUT: saves, then starts the build -> {version}; 400 if one is running
GET    /api/build              the last build: {name, running, video, time, error or null}; {} if none or stopped.
                               time: seconds of the video done. video, with a clip: 0 syncing, 1 landscape, 2 portrait
DELETE /api/build              stops it -> {}
"""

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
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

import numpy as np
from bottle import Bottle, abort, request, response, static_file

from hymnboard import hymn, sync, words
from hymnboard.lyrics import write_ass
from hymnboard.themes import DEFAULT, labels, load_theme, theme_names
from hymnboard.video import build_command, output_size

PAGE = Path(__file__).resolve().parent / "page"
PORT = 8437
UPLOAD = ".upload-"  # HYMNS/.upload-*/FILENAME: on the hymns' filesystem, so that hymn.create() can link the clip
KEPT = "title", "subtitle", "theme"  # header lines that stay when blank
SETTINGS = "blur", "dim", "style", "crop", "crop_portrait", "offset", "drift"
SPAN = 100.0  # s: a preview's made-up time per slide, as they may have none yet
LOCK = threading.Lock()  # one save or build start at a time
ERRORS = SystemExit, subprocess.CalledProcessError  # how hymn.py and themes.py report a mistake or a bad file

app = Bottle()


def message(error):
    return hymn.failed(error) if isinstance(error, subprocess.CalledProcessError) else str(error.code)


@app.install
def report_errors(route):
    def run(*args, **kwargs):
        try:
            return route(*args, **kwargs)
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


def find(name):
    """The hymn's folder: name is only ever compared with the ones there are."""
    found = [p.parent for p in hymn.HYMNS.glob("*/slides.txt") if p.parent.name == name]
    return found[0] if found else abort(404, f"There is no hymn '{name}'")


def read(folder):
    return (folder / "slides.txt").read_text(encoding="utf-8-sig")


def write(folder, text):
    new = folder / ".slides.txt.new"
    new.write_text(text, encoding="utf-8")
    new.replace(folder / "slides.txt")


def version(text):
    return hashlib.sha256(text.encode()).hexdigest()


def split(text):
    """slides.txt's text -> (header part, from the first marker on)"""
    marker = hymn.MARKER.search(text)
    at = marker.start() if marker else len(text)
    return text[:at], text[at:]


def edit(text, header, new):
    """slides.txt's text with the changed header lines and the words replaced; comments and other lines stay."""
    head = split(text)[0].rstrip("\n") + "\n"
    old = dict(hymn.HEADER.findall(head))
    for key in (*KEPT, *SETTINGS):
        value = " ".join(header.get(key, "").split())  # one line, whatever was sent
        if key not in header or value == old.get(key, ""):
            continue
        line = f"{key}: {value}\n" if value or key in KEPT else ""
        if key in old:
            head = re.sub(rf"^{key}:.*\n", lambda _, line=line: line, head, flags=re.M)
        else:
            at = max((m.end() + 1 for m in hymn.HEADER.finditer(head)), default=0)
            head = head[:at] + line + head[at:]
    new = new.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if not new.strip():
        return head
    if not hymn.MARKER.match(new):
        new = f"[?]\n{new}"  # else they would be read as header lines
    return f"{head}\n{new}\n"


def save(folder):
    """Save the request's edits, unless the file is no longer the version they were made to; returns the new version."""
    data, text = request.json, read(folder)
    if data["version"] != version(text):
        abort(409, "slides.txt was changed outside this page")
    new = edit(text, data["header"], data["words"])
    if new != text:
        write(folder, new)
    return {"version": version(new)}


def built(folder):
    return max((p.stat().st_mtime for p in hymn.videos(folder)), default=None)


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
    return {
        **{key: meta.get(key, "") for key in KEPT},
        "duration": hymn.probe_duration(hymn.media(folder)[0]),
        "untimed": sum(time is None for time, _ in slides),
        "built": built(folder),
    }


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
    with open(folder / filename, "wb") as file:  # not request.body: that is kept in /tmp, which may be memory
        while left > 0 and (chunk := request.environ["wsgi.input"].read(min(left, 1 << 20))):
            file.write(chunk)
            left -= len(chunk)
    return {"id": folder.name}


@app.post("/api/hymns")
def new_hymn():
    data = request.json
    with LOCK:
        uploads = {p.parent.name: p for p in hymn.HYMNS.glob(f"{UPLOAD}*/*")}
        audio, video = uploads.get(data["audio"]), uploads.get(data["video"])
        if not audio or audio.suffix.lower() not in hymn.AUDIO:
            abort(400, "Choose the recording again.")
        if data["video"] and (not video or video.suffix.lower() not in hymn.VIDEO):
            abort(400, "Choose the video clip again.")
        hymn.probe_duration(audio)
        if video:
            hymn.probe_duration(video, "v:0")
        folder = hymn.create(audio, video, *(data[key] for key in KEPT))
        write(folder, edit(read(folder), {}, data["words"]))  # instead of the template's example verses
        for upload in filter(None, (audio, video)):
            shutil.rmtree(upload.parent)
    return {"name": folder.name}


@app.get("/api/hymns/<name>")
def open_hymn(name):
    folder = find(name)
    text = read(folder)
    head, tail = split(text)
    audio, clip = hymn.media(folder)
    return {
        "header": dict(hymn.HEADER.findall(head)),
        "words": tail.strip("\n"),
        "version": version(text),
        "saved": (folder / "slides.txt").stat().st_mtime,
        "duration": hymn.probe_duration(audio),
        "clip": clip and clip.name,
        "built": built(folder),
        "files": [str(p) for p in hymn.videos(folder)],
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
    # At 16× zoom a 2000 px timeline needs up to 32000 peaks. Short clips need fewer.
    count = min(32_000, max(2_000, len(sound) * 200 // sync.RATE))
    loudest = np.maximum.reduceat(sound, np.linspace(0, len(sound), count, endpoint=False, dtype=int))
    return {"peaks": (loudest / (loudest.max() or 1)).round(3).tolist()}


@app.post("/api/hymns/<name>/open")
def show_folder(name):
    subprocess.Popen(["xdg-open", find(name)])
    return {}


@app.post("/api/words")
def paste():
    return {"words": words.body(request.json["text"])}


def unsaved(data):
    """(folder or None, meta, slides, refrains, theme) of a hymn with the request's edits, which aren't saved."""
    folder = find(data["name"]) if data["name"] else None
    text = edit(read(folder) if folder else "", data["header"], data["words"])
    meta, slides, refrains = hymn.parse_text(text, folder or hymn.HYMNS)
    return folder, meta, slides, refrains, load_theme(meta.get("theme") or DEFAULT)


@app.post("/api/youtube")
def youtube():
    _, meta, slides, _, theme = unsaved(request.json)
    title, _, description = hymn.youtube_text(meta, [text for _, text in slides if text], theme).partition("\n\n")
    return {"title": title, "description": description.strip()}


@app.post("/api/preview")
def preview():
    data = request.json
    folder, meta, slides, refrains, theme = unsaved(data)
    index = data["slide"]
    if type(index) is not int or not 0 <= index <= len(slides):
        abort(400, "That slide no longer exists.")
    tags = labels(slides, refrains)
    slides = [(i * SPAN, text) for i, (_, text) in enumerate(slides, 1)]
    end, at = (len(slides) + 1) * SPAN, index * SPAN + 1  # 1 s in: faded in, and on a long verse's first page
    response.content_type = "image/png"
    if clip := folder and hymn.media(folder)[1]:
        shape = data["shape"]
        if shape not in hymn.CROP_KEYS:
            abort(400, "Choose landscape or portrait for the preview.")
        return still(meta, slides, tags, clip, theme, end, at, shape)
    page = next(p for p in hymn.slideshow_pages(slides, tags, end, theme) if p.start <= at < p.end)
    if page.verse or page.refrain:
        image = hymn.verse_slide(page, theme)
    else:
        image = hymn.intro_slide(meta, theme, hymn.intro_photo(folder, theme))
    image.save(png := io.BytesIO(), "PNG")
    return png.getvalue()


def still(meta, slides, tags, clip, theme, end, at, shape):
    """The video's frame at time at, over the picture from the middle of the clip."""
    options = hymn.video_options(meta, theme)
    look = {"blur": options["blur"], "dim": options["dim"], "crop": options["crop"][shape], "orientation": shape}
    offset = hymn.probe_duration(clip, "v:0") / 2 - at
    fonts = theme.folder / "fonts"
    with tempfile.TemporaryDirectory() as scratch:
        ass, out = Path(scratch, "lyrics.ass"), Path(scratch, "still.png")
        write_ass(ass, meta, slides, end, output_size(shape), theme, options["style"], tags)
        try:
            command = build_command(clip, None, ass, out, offset, 0, end, start=at, fonts=fonts, **look)
        except ValueError as e:
            sys.exit(f"slides.txt: '{hymn.CROP_KEYS[shape]}': {e}")
        subprocess.run(command, check=True, stderr=subprocess.DEVNULL)
        return out.read_bytes()


class Build:
    """hymn.py building a folder, in its own process group: ffmpeg must end with it."""

    def __init__(self, folder):
        self.name, self.video, self.time, self.error = folder.name, 0, 0.0, None
        self.process = subprocess.Popen(
            # -u: so that an exit message is the last line; -P: nothing is imported from the current folder
            [sys.executable, "-P", "-u", "-m", "hymnboard", folder],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            start_new_session=True,
        )
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self):
        """Follow the output: "Rendering ..." before each video of a clip, ffmpeg's "time=0:01:02.5", the last line."""
        line = ""
        for line in filter(str.strip, self.process.stdout):
            if line.startswith("Rendering "):
                self.video, self.time = self.video + 1, 0.0
            elif found := re.search(r"time=(\d+:\d+:[\d.]+)", line):
                self.time = hymn.seconds(found[1])
        if self.process.wait():
            self.error = line.strip()

    def running(self):
        return self.reader.is_alive()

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
        if build and build.running():
            abort(400, f"'{build.name}' is still being built")
        saved = save(folder)
        build = Build(folder)
    return saved


@app.get("/api/build")
def build_status():
    last = build
    if not last:
        return {}
    return {"name": last.name, "running": last.running(), "video": last.video, "time": last.time, "error": last.error}


@app.delete("/api/build")
def stop_build():
    global build
    with LOCK:
        if build:
            build.stop()
        build = None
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
    return make_server("127.0.0.1", port, app, Server, Quiet)


def main():
    url = f"http://127.0.0.1:{PORT}/"
    try:
        server = serve(PORT)
    except OSError:
        print(f"Already running at {url} (if that is another program: change PORT in hymnboard/web.py)")
        webbrowser.open(url)
        return
    hymn.require_ffmpeg(filters=("xfade", "tpad", "ass", "gblur"), encoders=("libx264",))
    for left_over in hymn.HYMNS.glob(f"{UPLOAD}*"):
        shutil.rmtree(left_over)
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: sys.exit())
    print(f"{url} (Ctrl+C to stop)")
    threading.Thread(target=webbrowser.open, args=[url], daemon=True).start()
    try:
        server.serve_forever()
    finally:
        stop_build()
