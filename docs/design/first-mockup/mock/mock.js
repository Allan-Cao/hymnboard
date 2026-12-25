"use strict";
// Mock-only: the hymns, one entry per state, and functions that return the page's markup.
// Each function below `Page` corresponds to one Mithril component.

const ANGELS = `[0:14]
Angels we have heard on high,
Sweetly singing o'er the plains,
And the mountains in reply echoing their joyous strains.

[0:29] refrain
Gloria, in excelsis Deo!
Gloria, in excelsis Deo!

[0:54]
Shepherds, why this jubilee?
Why your joyous strains prolong?
What the glad, some tidings be which inspire your heav'nly song?

[1:09] refrain
Gloria, in excelsis Deo!
Gloria, in excelsis Deo!

[1:35]
Come to Bethlehem and see him whose birth the angels sing;
Come, adore on bended knee,
Christ the Lord, the new-born King.

[1:51] refrain
Gloria, in excelsis Deo!
Gloria, in excelsis Deo!

[2:16]
See him in a manger laid,
Jesus, Lord of heav'n and earth!
Mary, Joseph, lend your aid,
Sing with us our Saviour's birth.

[2:33] refrain
Gloria, in excelsis Deo!
Gloria, in excelsis Deo!`;
const body = (text) => text.slice(text.indexOf("\n\n") + 2).trim();
const untimed = (text) => text.replace(/\[[\d:.]+\]/g, "[?]");
const angels = { title: "Angels We Have Heard on High", subtitle: "GLORIA", theme: "hymnal", audio: "angels", words: ANGELS,
  slide: (n) => `angels-${Math.ceil(n / 2)}.png` };
const hark = { title: "Hark! The Herald Angels Sing", subtitle: "Charles Wesley / Felix Mendelssohn", theme: "hymnal",
  audio: "hark", words: body(TEXTS.hark), clip: true, verse: 3, slide: (n, shape) => `hark-${shape}.jpg` };
const allein = { title: "Allein Gott in der Höh sei Ehr", subtitle: "Gustav Merkel (1827-1885)", theme: "night",
  audio: "allein", words: "", slide: () => "allein-0.png" };
const nowell = { title: "The First Nowell", subtitle: "English traditional carol", theme: "frost", audio: "hark",
  words: body(TEXTS.nowell), slide: (n) => `nowell-${Math.min(6, Math.max(4, Math.ceil(n / 2)))}.png` };
const folder = "/home/allan/Desktop/organ-recordings/hymns/";

const STATES = {
  list: ["No hymn open", {}],
  new: ["New hymn", { creating: true, words: "", title: "", subtitle: "" }],
  "new-filled": ["New hymn, filled in", { ...hark, creating: true, clip: false, words: untimed(hark.words), verse: 0,
    slide: () => "new-0.png", files: ["harktheheraldCCA.wav", "harktheheraldCCA.mp4"] }],
  pasted: ["Words just pasted", { ...angels, words: untimed(ANGELS), at: 0, verse: 1 }],
  tapping: ["Tapping, partway through", { ...angels, words: ANGELS.replace(/(\[0:29\][^]*)/, untimed).replace("[?]", "[0:29]"),
    at: 51.4, verse: 2, playing: true }],
  timed: ["Everything timed", { ...angels, at: 0, verse: 3 }],
  clip: ["With a phone clip", { ...hark, at: 70, view: "video" }],
  portrait: ["With a phone clip, portrait", { ...hark, at: 70, view: "video", shape: "portrait" }],
  piece: ["Organ piece, no words", { ...allein, at: 0 }],
  close: ["Six verses with refrains", { ...nowell, at: 0, verse: 9 }],
  building: ["Building", { ...hark, at: 72, building: "Building landscape, 1 of 2" }],
  built: ["Built", { ...angels, verse: 0, at: 0, built: true, view: "youtube" }],
  "built-piece": ["Built, no words", { ...allein, at: 0, built: true, view: "youtube" }],
  error: ["Error: times", { ...angels, words: ANGELS.replace("0:54", "0:24"), verse: 3, wrong: 3, at: 0,
    error: `Timings in '${folder}Angels We Have Heard on High/slides.txt' must increase and fit in the audio (182s): [14.0, 29.0, 24.0, 69.0, 95.0, 111.0, 136.0, 153.0]` }],
  "error-sync": ["Error: sync", { ...hark, at: 0, view: "video", wrongField: "offset",
    error: `Auto-sync failed (confidence 0.11, needs 0.25). Are the video and 'harktheheraldCCA.wav' the same performance? If so, find the time in the video at which the recording starts (e.g. a clap) and add it to the header of '${folder}Hark! The Herald Angels Sing/slides.txt' as 'offset: <seconds>'.` }],
  changed: ["Changed on disk", { ...angels, at: 0, verse: 3, changed: true }],
};
const LOOKS = { system: "System", schola: "Schola", cabin: "Cabin" };

const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/"/g, "&quot;");
const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const seconds = (t) => t.split(":").reduce((sum, x) => sum * 60 + +x, 0);

// [{ time (null for [?]), refrain, label, text, block }] from the words
function parse(words) {
  let verse = 0;
  return words.split(/^(?=\[)/m).filter(Boolean).map((block) => {
    const [, time, refrain, text] = block.match(/^\[(.+?)\] ?(refrain)?[^\n]*\n?([^]*)/) || [, "?", "", block];
    return { time: /^[\d:.]+$/.test(time) ? seconds(time) : null, refrain: !!refrain, block, text: text.trim(),
      label: refrain ? "refrain" : `verse ${++verse}`, number: verse };
  });
}

function Page(s) {
  if (state === "list") return Header(s) + Hymns();
  const verses = parse(s.words);
  return Header(s) + Views(s, verses) + Fields(s) + `<div class="side">${Message(s)}${({ youtube: YouTube, video: Video }[s.view] || Words)(s, verses)}</div>` + Slide(s) + Recording(s, verses);
}

function Header(s) {
  const here = (is) => (is ? ' aria-current="page"' : "");
  return `<header>
    <button class="text"${here(state === "list")}>Hymns</button>
    ${state === "list" ? '<button class="main">New hymn</button>' : `<button class="text"${here(s.creating)}>New hymn</button>`}
    ${state === "list" || s.creating ? "" : `<p>${s.changed ? "Not saved" : "Saved"}</p>`}
  </header>`;
}

function Message(s) {
  if (s.error) return `<p class="message error" role="alert">${esc(s.error)}</p>`;
  return !s.changed ? "" : `<div class="message" role="alert"><p class="error">slides.txt was changed outside this page.</p>
    <button>Load that version</button><button>Keep this one</button></div>`;
}

function Views(s, verses) {
  const missing = verses.filter((v) => v.time === null).length;
  const status = !verses.length ? (s.creating ? "" : "Title slide only") : !missing ? "All timed" : missing === verses.length ? "No times yet"
    : `${missing} of ${verses.length} need times`;
  const tab = (id, name) => `<button role="tab" data-view="${id}" aria-selected="${(s.view || "words") === id}">${name}</button>`;
  return `<div class="choice views" role="tablist">${tab("words", "Words")}${s.creating ? "" : tab("youtube", "YouTube")}${s.clip ? tab("video", "Video") : ""}
    <p>${status}</p></div>`;
}

function Fields(s) {
  return `<form class="fields">
    <label class="title">Title<input value="${esc(s.title)}"></label>
    <label class="subtitle">Subtitle<input value="${esc(s.subtitle)}"></label>
    <label>Theme<select>${[...(s.theme ? [] : ["Choose"]), "hymnal", "night", "frost"]
      .map((t) => `<option${t === s.theme ? " selected" : ""}>${t}</option>`).join("")}</select></label>
  </form>`;
}

function Words(s, verses) {
  const copy = verses.map((v, i) => {
    const text = esc(v.block).replace(/^\[.*/, (m) => `<b${s.wrong === i + 1 ? ' class="wrong"' : ""}>${m}</b>`);
    return s.verse === i + 1 ? `<mark>${text.trimEnd()}\n</mark>${"\n".repeat(Math.max(0, text.length - text.trimEnd().length - 1))}` : text;
  }).join("");
  return `<div class="words"><div aria-hidden="true">${copy}</div><textarea aria-label="Words" spellcheck="false"
    placeholder="Paste the words here, or leave this empty for a title slide only.">${esc(s.words)}</textarea></div>`;
}

function Slide(s) {
  const shape = s.shape || "landscape";
  return `<div class="slide">${s.slide ? `<img src="img/${s.slide(s.verse || 0, shape)}" alt="The slide for this verse">` : ""}</div>`;
}

function Video(s) {
  const shape = s.shape || "landscape";
  const option = (id, name) => `<button type="button" data-shape="${id}" aria-pressed="${shape === id}">${name}</button>`;
  return `<form class="video">
    <fieldset><legend>Preview</legend><div>${option("landscape", "Landscape")}${option("portrait", "Portrait")}</div></fieldset>
    <label>Blur<input placeholder="14 (theme)"></label>
    <label>Darken, 0 to 1<input placeholder="0.2 (theme)"></label>
    <label>Lyrics<select><option>Band (theme)</option><option>Band</option><option>Shadow</option></select></label>
    <label>Crop, x,y,w,h<input placeholder="Whole picture"></label>
    <label${s.wrongField ? ' class="error"' : ""}>Sync offset, seconds<input placeholder="Automatic"></label>
  </form>`;
}

function YouTube(s, verses) {
  const title = verses.length ? `${s.title} - Organ Accompaniment / Hymn / Lyrics` : `${s.title} - ${s.subtitle.replace(/\s*\(.*/, "")}`;
  const text = verses.length ? ["Organ Hymns for Congregational Singing\n" + s.subtitle, ...verses.map((v) => v.text)].join("\n\n")
    : `${s.title}\n${s.subtitle}`;
  return `<div class="youtube"><h2>Title <button class="text" aria-label="Copy title">Copy</button></h2><p>${esc(title)}</p>
    <h2>Description <button class="text" aria-label="Copy description">Copy</button></h2><p>${esc(text)}</p></div>`;
}

function Wave(s, verses) {
  const { peaks, duration } = PEAKS[s.audio];
  const path = (sign) => peaks.map((p, i) => `${sign > 0 ? i : peaks.length - 1 - i} ${50 - sign * (sign > 0 ? p : peaks[peaks.length - 1 - i]) / 2}`).join("L");
  const shape = `<path d="M${path(1)}L${path(-1)}Z"/>`;
  const svg = (cls, style) => `<svg class="${cls}" viewBox="0 0 ${peaks.length} 100" preserveAspectRatio="none" aria-hidden="true" style="${style}">${shape}</svg>`;
  const at = (t) => `${(t / duration * 100).toFixed(3)}%`;
  const timed = verses.map((v, i) => ({ ...v, i: i + 1 })).filter((v) => v.time !== null);
  const spans = timed.map((v, k) => {
    const end = timed[k + 1]?.time ?? (timed.length === verses.length ? duration : s.at);
    return `<button class="verse" data-verse="${v.i}" aria-pressed="${s.verse === v.i}" style="left:${at(v.time)};width:${at(Math.max(0, end - v.time))}">
      <span>${v.refrain ? 'R<span class="long">efrain</span>' : v.number}<time>${clock(v.time)}</time></span></button>`;
  }).join("");
  const first = timed[0]?.time ?? (verses.length ? s.at : duration);
  const title = s.creating || !first ? "" : `<button class="verse" data-verse="0" aria-pressed="${!s.verse}" style="left:0;width:${at(first)}"><span>Title</span></button>`;
  const handles = timed.map((v) => `<button class="handle${s.wrong === v.i ? " wrong" : ""}" role="slider" aria-label="Start of ${v.label}"
    aria-valuemin="0" aria-valuemax="${duration}" aria-valuenow="${v.time}" aria-valuetext="${clock(v.time)}" style="left:${at(v.time)}"></button>`).join("");
  return `<div class="wave">${title}${spans}${svg("", "")}${s.at ? svg("played", `clip-path:inset(0 ${100 - s.at / duration * 100}% 0 0)`) : ""}
    ${handles}${s.creating || s.building ? "" : `<div class="playhead" style="left:${at(s.at)}"></div>`}</div>`;
}

function Recording(s, verses) {
  if (s.creating) return Files(s);
  const { duration } = PEAKS[s.audio], next = verses.find((v) => v.time === null), off = s.building ? " disabled" : "";
  const key = (k) => (s.playing ? `<kbd>${k}</kbd>` : "");
  const start = next && !s.playing;
  const middle = s.building ? `<p role="status">${s.building}: ${clock(s.at)} of ${clock(duration)}</p><button>Stop</button>`
    : s.built ? `<p>hymns/${s.title}/${s.title}.mkv</p><button>Build again</button><button class="main">Open folder</button>`
    : next && s.playing ? `<button class="main">Mark ${next.label}<kbd>Space</kbd></button><button>Undo mark${key("Z")}</button>
      <p class="now">${esc(next.text.split("\n")[0])}</p><button disabled>Build video</button>`
    : next ? `<p>Press Space as each verse starts.</p><button disabled>Build video</button>`
    : `<p class="error">${s.error ? "Not built" : ""}</p><button class="main"${s.changed ? " disabled" : ""}>Build video</button>`;
  return `<div class="recording">${Wave(s, verses)}
    <div class="controls"><button${start ? ' class="main"' : ""}${off}>${s.playing ? "Pause" : "Play"}${key("P")}</button>
      <button${off}>Back 5 s${key("←")}</button><time>${clock(s.building ? 0 : s.at)} / ${clock(duration)}</time></div>
    <div class="controls">${middle}</div></div>`;
}

function Files(s) {
  const [audio, clip] = s.files || [];
  return `<div class="recording">${audio ? Wave(s, []) : '<div class="wave"></div>'}
    <div class="controls">${audio ? `<p>${audio}</p><button>Change recording</button>` : '<button class="main">Choose recording</button>'}</div>
    <div class="controls">${clip ? `<p>${clip}</p><button>Remove clip</button>` : "<button>Add phone clip</button><p></p>"}
      <button${audio ? ' class="main"' : " disabled"}>Create hymn</button></div></div>`;
}

function Hymns() {
  const rows = [
    ["Fullness of Grace", "Keith Getty, Kristyn Getty and Stuart Townend", "hymnal", "2:35", "4 verses need times"],
    ["Allein Gott in der Höh Sei Eir", "F. W. Zachau (1663-1712)", "frost", "1:12", "Built 4 December"],
    ["Allein Gott in der Höh sei Ehr", "Gustav Merkel (1827-1885)", "night", "1:01", "Built 10 December"],
    ["Angels We Have Heard on High", "GLORIA", "hymnal", "3:02", "Built 4 December"],
    ["Pastorale", "For Christmas - James Woodman", "frost", "2:39", "Built 4 December"],
    ["Wachet auf, ruft uns die Stimme", "J. G. Walther (1684-1748)", "night", "2:15", "Built 4 December"],
  ];
  return `<div class="hymns"><table><thead><tr><th>Hymn<th>Subtitle<th>Theme<th>Length<th>Video</tr></thead><tbody>
    ${rows.map(([title, ...rest]) => `<tr${/^Built/.test(rest[3]) ? ' class="done"' : ""}><td><button class="text">${title}</button>${rest.map((c) => `<td>${c}`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

// Switcher: #state/look, #state/look/bare hides the bar
let state, look, bare, current;
const page = document.getElementById("page");
function draw() {
  page.innerHTML = Page(current);
  page.querySelector(".words mark")?.scrollIntoView({ block: "nearest" });
}
function route() {
  [state = "list", look = "system", bare] = location.hash.slice(1).split("/");
  if (!STATES[state]) state = "list";
  current = { ...STATES[state][1] };
  document.documentElement.dataset.look = look;
  document.getElementById("mock")?.remove();
  if (!bare) {
    const pick = (name, all, now) => `<label>${name} <select name="${name}">${Object.entries(all)
      .map(([k, v]) => `<option value="${k}"${k === now ? " selected" : ""}>${Array.isArray(v) ? v[0] : v}</option>`).join("")}</select></label>`;
    document.body.insertAdjacentHTML("afterbegin", `<div id="mock">Mockup, not part of the design. ${pick("State", STATES, state)} ${pick("Look", LOOKS, look)}
      <span>Works: caret in the words, verses on the waveform, Words/YouTube, Landscape/Portrait.</span></div>`);
    document.getElementById("mock").onchange = () => {
      const [a, b] = document.querySelectorAll("#mock select");
      location.hash = `${a.value}/${b.value}`;
    };
  }
  draw();
}
page.addEventListener("click", (e) => {
  const d = e.target.closest("button")?.dataset || {};
  if (d.verse !== undefined) current.verse = +d.verse;
  else if (d.view) current.view = d.view;
  else if (d.shape) current.shape = d.shape;
  else return;
  draw();
});
page.addEventListener("selectionchange", caret, true);
page.addEventListener("keyup", caret);
page.addEventListener("mouseup", caret);
function caret(e) {
  if (e.target.tagName !== "TEXTAREA" || current.creating) return;
  const box = e.target, at = box.selectionStart, top = box.parentNode.scrollTop;
  const verse = (box.value.slice(0, at).match(/^\[/gm) || []).length + (box.value[at] === "[" && /(^|\n)$/.test(box.value.slice(0, at)) ? 1 : 0);
  if (!verse || (verse === current.verse && box.value === current.words)) return;
  Object.assign(current, { verse, words: box.value });
  draw();
  const again = page.querySelector("textarea");
  again.focus({ preventScroll: true });
  again.setSelectionRange(at, at);
  again.parentNode.scrollTop = top;
}
page.addEventListener("submit", (e) => e.preventDefault());
addEventListener("hashchange", route);
route();
