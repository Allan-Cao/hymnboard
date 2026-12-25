import http.client
import io
import json
import re
import shutil
import subprocess
import threading
import time
from urllib.parse import quote

import numpy as np
import pytest
from PIL import Image

from hymnboard import hymn, web

NAME = "Höh's: sei [Ehr]?"
HEADER = "title: Höh\nsubtitle: S\ntheme: night\n# a comment\nblur: 20\n\n"
WORDS = "[0:01]\nOne\n\n[0:02] refrain\nGloria"
BUILDS = pytest.mark.ffmpeg(filters=("xfade", "tpad"), encoders=("libx264",))


@pytest.fixture
def port(tmp_path, monkeypatch):
    monkeypatch.setattr(hymn, "HYMNS", tmp_path / "hymns")
    monkeypatch.setattr(web, "build", None)
    server = web.serve(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_port
    web.stop_build()
    server.shutdown()
    server.server_close()


@pytest.fixture
def call(port):
    def call(method, path, data=None, headers=(), raw=None):
        """(status, JSON or bytes) of a request; data is sent as JSON, raw as it is."""
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        headers = dict(headers)
        if data is not None:
            raw, headers["Content-Type"] = json.dumps(data), "application/json"
        connection.request(method, quote(path), raw, headers)
        answer = connection.getresponse()
        content = answer.read()
        connection.close()
        return answer.status, json.loads(content) if answer.getheader("Content-Type") == "application/json" else content

    return call


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


def sound(path, length=4):
    ffmpeg("-f", "lavfi", "-i", f"sine=d={length}", "-c:a", "pcm_s16le", path)
    return path


def clip(path):
    ffmpeg("-f", "lavfi", "-i", "color=red:s=320x180:d=4", "-pix_fmt", "yuv420p", path)
    return path


@pytest.fixture
def folder(port):
    """A hymn whose recording isn't one: enough for everything that only reads and writes slides.txt."""
    folder = hymn.HYMNS / NAME
    folder.mkdir(parents=True)
    (folder / "slides.txt").write_text(HEADER + WORDS + "\n", encoding="utf-8")
    (folder / "rec.wav").write_bytes(bytes(range(256)))
    return folder


def text_of(folder):
    return (folder / "slides.txt").read_text(encoding="utf-8")


def state(call, folder, **changes):
    """The body of a save: the file's version, no changes to the header, the words as they are."""
    return {"version": web.version(web.read(folder)), "header": {}, "words": WORDS} | changes


def test_browser_assets_are_served_locally(call):
    status, page = call("GET", "/")
    assert status == 200
    assets = re.findall(r'(?:src|href)="([^"]+)"', page.decode())
    assert any(path.endswith(".js") for path in assets)
    for path in assets:
        assert path.startswith("/") and not path.startswith("//")
        assert call("GET", path)[0] == 200


# --- who may ask -------------------------------------------------------------------------------------------------


def test_only_the_page_itself(call, port, folder):
    for host in ["evil.example", f"evil.example:{port}", "127.0.0.1", f"127.0.0.1:{port + 1}"]:
        assert call("GET", "/api/build", headers={"Host": host}) == (403, {"error": "Unknown host"})
    data = {"text": "One"}
    for origin in ["http://evil.example", "null", f"https://127.0.0.1:{port}", f"http://localhost:{port}"]:
        assert call("POST", "/api/words", data, {"Origin": origin}) == (403, {"error": "Unknown origin"})
    assert call("POST", "/api/words", data, {"Origin": f"http://127.0.0.1:{port}"})[0] == 200
    assert call("GET", "/api/build", headers={"Host": f"localhost:{port}"}) == (200, {})


def test_names_are_never_paths(call, port, folder):
    outside = hymn.HYMNS.parent / "outside"
    shutil.copytree(folder, outside)
    connection = http.client.HTTPConnection("127.0.0.1", port)
    for name in ["..%2Foutside", "%2e%2e/outside", "..", ".", quote(str(outside), safe=""), "nothing", "*"]:
        for path in [f"/api/hymns/{name}/audio", f"/api/hymns/{name}"]:
            connection.request("GET", path)
            answer = connection.getresponse()
            assert (answer.status, "error" in json.loads(answer.read())) == (404, True), path
    assert call("POST", "/api/preview", {"name": "../outside", "header": {}, "words": "", "slide": 0})[0] == 404
    assert call("GET", "/../web.py")[0] in (403, 404)


# --- slides.txt --------------------------------------------------------------------------------------------------


def test_edit_changes_only_what_changed():
    text = HEADER + WORDS + "\n"
    assert web.edit(text, {"title": "Höh", "blur": "20", "dim": ""}, WORDS) == text
    changed = web.edit(text, {"title": r"A \1", "blur": "", "crop": "0,0,640,360", "nonsense": "x"}, WORDS)
    head = "title: A \\1\nsubtitle: S\ntheme: night\ncrop: 0,0,640,360\n# a comment\n\n"
    assert changed == head + WORDS + "\n"
    assert web.edit(text, {}, "[?]\nNew\n\n\n") == HEADER + "[?]\nNew\n"
    assert web.edit(text, {"subtitle": "", "title": ""}, "") == "title: \nsubtitle: \n" + HEADER.split("\n", 2)[2][:-1]
    assert web.edit("title: T", {"dim": "0.5"}, "[?]\nA") == "title: T\ndim: 0.5\n\n[?]\nA\n"


@pytest.mark.parametrize("newline", ["\n", "\r", "\r\n", "\u2028", "\x85", "\x0b"])
def test_edit_cannot_add_lines(newline):
    text = web.edit(HEADER, {"title": f"T{newline}crop: 1,1,99,99", "dim": f"0.5{newline}[0:01]"}, "")
    meta, slides, _ = hymn.parse_text(text, "")
    assert meta["title"] == "T crop: 1,1,99,99" and meta["dim"] == "0.5 [0:01]"
    assert "crop" not in meta and not slides
    meta, slides, _ = hymn.parse_text(web.edit(HEADER, {}, f"title: X{newline}blur: 1"), "")
    line_break = "\n" if newline in ("\r", "\r\n") else newline
    assert (meta["title"], meta["blur"]) == ("Höh", "20") and slides == [(None, f"title: X{line_break}blur: 1")]


def test_save(call, folder):
    path, data = f"/api/hymns/{NAME}", state(call, folder, header={"title": "New", "blur": ""})
    status, answer = call("PUT", path, data)
    assert status == 200 and answer["version"] != data["version"]
    saved = "title: New\nsubtitle: S\ntheme: night\n# a comment\n\n" + WORDS + "\n"
    assert text_of(folder) == saved
    assert sorted(p.name for p in folder.iterdir()) == ["rec.wav", "slides.txt"]
    status, answer = call("PUT", path, data)  # the version from before the save
    assert status == 409 and "changed outside" in answer["error"]
    assert call("POST", path + "/build", data)[0] == 409
    assert text_of(folder) == saved and web.build is None


def test_save_version_survives_windows_line_endings(call, folder):
    path, data = f"/api/hymns/{NAME}", state(call, folder, words="[?]\r\nOne")
    status, answer = call("PUT", path, data)
    assert status == 200
    assert call("PUT", path, data | answer) == (200, answer)


def test_paste(call):
    assert call("POST", "/api/words", {"text": "1. One\n\nChorus\nGloria"})[1] == {
        "words": "[?]\nOne\n\n[?] refrain\nGloria\n"
    }


# --- hymns and their files ---------------------------------------------------------------------------------------


@pytest.mark.ffmpeg
def test_list_and_open(call, folder):
    sound(folder / "rec.wav")
    broken = hymn.HYMNS / "Broken"
    broken.mkdir()
    (broken / "slides.txt").write_text("subtitle: S\n")
    (folder / "slides.txt").write_text(HEADER + "[0:01]\nOne\n\n[?]\nTwo\n", encoding="utf-8")
    (folder / "preview.mkv").touch()
    first, second = call("GET", "/api/hymns")[1]["hymns"]
    assert first["name"] == "Broken" and "needs a 'title:' line" in first["error"]
    assert second == {"name": NAME, "title": "Höh", "subtitle": "S", "theme": "night"} | {
        **{"duration": pytest.approx(4), "untimed": 1, "built": None}
    }
    themes = {t["name"]: t for t in call("GET", "/api/hymns")[1]["themes"]}
    assert themes["hymnal"]["style"] == "band" and themes["hymnal"]["blur"] == 14

    video = folder / f"{NAME}.mkv"
    video.touch()
    status, answer = call("GET", f"/api/hymns/{NAME}")
    assert status == 200 and answer["version"] == web.version(web.read(folder))
    assert answer["header"] == {"title": "Höh", "subtitle": "S", "theme": "night", "blur": "20"}
    assert answer["words"] == "[0:01]\nOne\n\n[?]\nTwo"
    assert (answer["duration"], answer["clip"], answer["files"]) == (pytest.approx(4), None, [str(video)])
    assert answer["built"] == video.stat().st_mtime >= answer["saved"]


def test_audio_ranges(call, folder):
    path = f"/api/hymns/{NAME}/audio"
    assert call("GET", path) == (200, bytes(range(256)))
    assert call("GET", path, headers={"Range": "bytes=10-19"}) == (206, bytes(range(10, 20)))
    assert call("GET", path, headers={"Range": "bytes=250-"}) == (206, bytes(range(250, 256)))


def test_zoomed_peaks_distinguish_nearby_attacks(call, folder, monkeypatch):
    samples = np.zeros(180 * web.sync.RATE)
    samples[web.sync.RATE] = 1
    samples[web.sync.RATE + web.sync.RATE // 50] = 0.5
    monkeypatch.setattr(web.sync, "load_mono", lambda path: samples)
    peaks = call("GET", f"/api/hymns/{NAME}/peaks")[1]["peaks"]
    assert len(peaks) == 32_000
    assert [peak for peak in peaks if peak] == [1, 0.5]


@pytest.mark.ffmpeg
def test_peaks(call, folder):
    ffmpeg("-f", "lavfi", "-i", "sine=d=4,volume='if(lt(t,2),0,0.5)':eval=frame", folder / "rec.wav")
    peaks = call("GET", f"/api/hymns/{NAME}/peaks")[1]["peaks"]
    assert len(peaks) == 2000 and max(peaks) == 1 and max(peaks[:950]) < 0.05 and min(peaks[1050:1950]) > 0.5
    (folder / "rec.wav").write_bytes(b"not sound")
    status, answer = call("GET", f"/api/hymns/{NAME}/peaks")
    assert status == 400 and "ffmpeg could not process" in answer["error"] and "rec.wav" in answer["error"]


@pytest.mark.ffmpeg
def test_new_hymn(call, tmp_path):
    audio = sound(tmp_path / "audio.wav", length=24).read_bytes()  # more than two upload chunks
    video = clip(tmp_path / "clip.mp4").read_bytes()

    def send(name, content=audio):
        return call("POST", f"/api/uploads/{name}", raw=content)[1]["id"]

    data = {"title": "A/B", "subtitle": "", "theme": "frost", "words": "[?]\nOne"}
    status, answer = call("POST", "/api/hymns", data | {"audio": send("réc.wav"), "video": send("clip.MP4", video)})
    assert (status, answer) == (200, {"name": "A-B"})
    folder = hymn.HYMNS / "A-B"
    assert (folder / "réc.wav").read_bytes() == audio and (folder / "clip.MP4").read_bytes() == video
    meta, slides, _ = hymn.parse(folder)
    assert meta == {"title": "A/B", "subtitle": "", "theme": "frost"} and slides == [(None, "One")]
    data |= {"audio": send("rec.wav"), "video": None}
    status, answer = call("POST", "/api/hymns", data)
    assert status == 400 and "already exists" in answer["error"]
    assert call("POST", "/api/hymns", data | {"title": "C", "words": ""})[0] == 200  # the upload is still there
    assert hymn.parse(hymn.HYMNS / "C")[1] == []  # the template's example verses are gone
    assert call("POST", "/api/hymns", data | {"title": "D", "audio": "../../x"})[0] == 400
    assert sorted(p.name for p in hymn.HYMNS.iterdir()) == ["A-B", "C"]


@pytest.mark.ffmpeg
def test_create_with_unreadable_clip_can_be_retried(call, tmp_path):
    audio = sound(tmp_path / "audio.wav").read_bytes()
    recording = call("POST", "/api/uploads/audio.wav", raw=audio)[1]["id"]
    # An audio-only file named as a clip still has a duration, but has no video stream.
    bad_clip = call("POST", "/api/uploads/clip.mp4", raw=audio)[1]["id"]
    data = {"title": "New", "subtitle": "", "theme": "hymnal", "words": "", "audio": recording, "video": bad_clip}
    status, answer = call("POST", "/api/hymns", data)
    assert status == 400 and "clip.mp4" in answer["error"]
    assert not (hymn.HYMNS / "New").exists()
    assert call("POST", "/api/hymns", data | {"video": None}) == (200, {"name": "New"})


def test_upload_rejected(call):
    status, answer = call("POST", "/api/uploads/slides.txt", raw=b"x")
    assert status == 400 and "not a recording or a video" in answer["error"]
    assert not hymn.HYMNS.exists()


# --- YouTube text ------------------------------------------------------------------------------------------------


def test_youtube_text_is_worked_out_live(call, folder):
    (folder / "youtube.txt").write_text("Edited by hand")
    edits = {"header": {"title": "New"}, "words": "[?]\nOne\n\n[?]\n\n[?] refrain\nGloria"}
    for name, subtitle in [(NAME, "S"), (None, "")]:
        status, answer = call("POST", "/api/youtube", {"name": name} | edits)
        assert (status, answer["title"]) == (200, "New - Organ Accompaniment / Hymn / Lyrics")
        assert answer["description"] == f"Organ Hymns for Congregational Singing\n{subtitle}\n\nOne\n\nGloria"
    piece = {"name": NAME, "header": {"subtitle": "J. S. Bach (1685-1750)"}, "words": ""}
    assert call("POST", "/api/youtube", piece)[1]["title"] == "Höh - J. S. Bach"
    assert (
        "needs a 'title:' line" in call("POST", "/api/youtube", {"name": None, "header": {}, "words": ""})[1]["error"]
    )
    assert text_of(folder) == HEADER + WORDS + "\n" and (folder / "youtube.txt").read_text() == "Edited by hand"


# --- previews ----------------------------------------------------------------------------------------------------


def picture(answer):
    status, data = answer
    assert status == 200, data
    return Image.open(io.BytesIO(data)).convert("RGB")


def test_preview_slides(call, folder):
    def preview(slide, words="[?]\nOne\n\n[?] refrain\nGloria\n\n[0:01]\nTwo", name=NAME, **header):
        data = {"name": name, "header": header, "words": words, "slide": slide, "shape": "landscape"}
        return call("POST", "/api/preview", data)

    title, one, refrain, two = (picture(preview(n)) for n in range(4))
    assert title.size == (1920, 1080)
    assert one == refrain and len({im.tobytes() for im in (title, one, two)}) == 3  # the refrain joins its verse
    assert picture(preview(0, words="")) == title != picture(preview(0, title="Other"))
    assert picture(preview(0, name=None, title="Höh", subtitle="S", theme="night")) == title
    assert "No theme 'x'" in preview(0, theme="x")[1]["error"]
    assert "should be a time" in preview(0, words="[Bridge]\nOne")[1]["error"]
    assert preview(9) == (400, {"error": "That slide no longer exists."})
    assert text_of(folder) == HEADER + WORDS + "\n"  # nothing is saved


@pytest.mark.ffmpeg(filters=("ass", "gblur"), encoders=("libx264",))
def test_preview_with_a_clip(call, folder):
    clip(folder / "clip.mp4")

    def preview(slide, shape="landscape", words="[?]\nOne", **header):
        data = {"name": NAME, "header": header, "words": words, "slide": slide, "shape": shape}
        return call("POST", "/api/preview", data)

    title, one = picture(preview(0)), picture(preview(1))
    assert title.size == (1920, 1080) and title != one
    assert picture(preview(1, "portrait")).size == (1080, 1920)
    bright, dark = (np.asarray(picture(preview(1, dim=dim)))[10, 10] for dim in ("0", "0.5"))
    assert bright[0] > 230 and abs(bright[0] / 2 - dark[0]) < 15 and max(bright[1:]) < 40
    assert "'dim: 2' should be a number" in preview(1, dim="2")[1]["error"]
    assert "'crop': crop (0, 0, 640, 360) is outside" in preview(1, crop="0,0,640,360")[1]["error"]


# --- building ----------------------------------------------------------------------------------------------------


def wait(call):
    seen = []
    for _ in range(600):
        seen.append(call("GET", "/api/build")[1])
        if not seen[-1]["running"]:
            break
        time.sleep(0.05)
    progress = [(s["video"], s["time"]) for s in seen]
    assert progress == sorted(progress)
    return seen[-1]


@BUILDS
def test_build(call, folder):
    sound(folder / "rec.wav")
    status, answer = call("POST", f"/api/hymns/{NAME}/build", state(call, folder, header={"title": "New"}))
    assert (status, answer) == (200, {"version": web.version(web.read(folder))})
    status, answer = call("POST", f"/api/hymns/{NAME}/build", state(call, folder))
    assert status == 400 and "still being built" in answer["error"]
    done = wait(call)
    assert done == {"name": NAME, "running": False, "video": 0, "time": pytest.approx(4, abs=0.4), "error": None}
    answer = call("GET", f"/api/hymns/{NAME}")[1]
    assert answer["files"] == [str(folder / f"{NAME}.mkv")]
    assert (folder / "youtube.txt").read_text().startswith("New - Organ")


@pytest.mark.ffmpeg(filters=("xfade", "tpad", "ass", "gblur"), encoders=("libx264",))
def test_build_with_a_clip(call, folder):
    sound(folder / "rec.wav")
    clip(folder / "clip.mp4")
    call("POST", f"/api/hymns/{NAME}/build", state(call, folder, header={"offset": "0"}))
    done = wait(call)
    assert (done["error"], done["video"], done["time"]) == (None, 2, pytest.approx(4, abs=0.4))
    assert len(call("GET", f"/api/hymns/{NAME}")[1]["files"]) == 2


@BUILDS
def test_build_fails(call, folder):
    sound(folder / "rec.wav")
    words = "[0:03]\nOne\n\n[0:02]\nTwo"
    assert call("POST", f"/api/hymns/{NAME}/build", state(call, folder, words=words))[0] == 200
    failed = wait(call)
    assert re.fullmatch(r"Timings in '.*' must increase and fit in the audio \(4s\): \[3.0, 2.0\]", failed["error"])


@BUILDS
def test_build_stopped(call, folder):
    """Stopping ends ffmpeg too, and leaves the last video alone."""
    sound(folder / "rec.wav", 1200)
    call("POST", f"/api/hymns/{NAME}/build", state(call, folder))
    video = folder / f"{NAME}.mkv"
    video.write_text("the last one")
    while not (folder / hymn.UNFINISHED).exists():
        assert call("GET", "/api/build")[1]["running"]
        time.sleep(0.02)
    group = web.build.process.pid
    assert call("DELETE", "/api/build") == call("GET", "/api/build") == (200, {})
    assert video.read_text() == "the last one" and hymn.videos(folder) == [video]
    assert subprocess.run(["pgrep", "-g", str(group)], capture_output=True).stdout == b""
