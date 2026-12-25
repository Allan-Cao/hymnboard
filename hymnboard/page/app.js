"use strict";

const api = "/api";
const themeFields = ["title", "subtitle", "theme"];
const audioExtensions = ".wav,.flac,.aiff,.aif,.mp3,.m4a,.ogg,.opus";
const clipExtensions = ".mp4,.mov,.m4v";
const marker = /^\[(.+?)\]([^\n]*)$/gm;
let nextEditorId = 0;

async function request(path, options) {
  const response = await fetch(api + path, options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw Object.assign(new Error(body.error || "The local server could not complete the request."), {
      status: response.status,
    });
  }
  return response.headers.get("Content-Type")?.startsWith("image/") ? response.blob() : response.json();
}

function json(path, method, body, signal) {
  return request(path, {
    method, signal, body: JSON.stringify(body), headers: {"Content-Type": "application/json"},
  });
}

const hymnPath = name => "/hymns/" + encodeURIComponent(name);
const titleCase = value => value[0].toUpperCase() + value.slice(1);
const durationText = seconds => timeText(Math.floor(seconds));

function timeText(seconds) {
  const tenths = Math.round(seconds * 10);
  const minutes = Math.floor(tenths / 600);
  const whole = Math.floor(tenths / 10) % 60;
  return minutes + ":" + String(whole).padStart(2, "0") + (tenths % 10 ? "." + tenths % 10 : "");
}

function dateText(seconds) {
  const date = new Date(seconds * 1000);
  const year = date.getFullYear() === new Date().getFullYear() ? {} : {year: "numeric"};
  return date.toLocaleDateString("en-GB", {day: "numeric", month: "long", ...year});
}

function verseMarks(words) {
  const matches = Array.from(words.matchAll(marker));
  const explicitRefrain = matches.some(match => match[2].trim().toLowerCase() === "refrain");
  const verses = matches.map((match, index) => {
    const text = words.slice(match.index + match[0].length, matches[index + 1]?.index).trim();
    const stamp = match[1];
    const time = stamp.trim() === "?" ? null : stamp.split(":").reduce(
      (seconds, part) => seconds * 60 + (part.trim() ? Number(part) : NaN), 0);
    return {stamp, time, text, start: match.index + 1, suffix: match[2]};
  });
  const counts = new Map();
  for (const {text} of verses) counts.set(text, (counts.get(text) || 0) + 1);
  let number = 0;
  for (const verse of verses) {
    const refrain = explicitRefrain ? verse.suffix.trim().toLowerCase() === "refrain" : counts.get(verse.text) > 1;
    verse.label = refrain ? "Refrain" : "Verse " + ++number;
  }
  return verses;
}

function timingsError(marks, duration) {
  let previous;
  for (const mark of marks) {
    if (mark.time === null) continue;
    if (!Number.isFinite(mark.time) || mark.time <= 0 || mark.time >= duration) {
      return [mark.label + " needs a time within the recording.", "Drag its mark, or type its time in the words."];
    }
    if (previous && mark.time <= previous.time) {
      return [
        mark.label + " must start after " + (previous.label === "Refrain" ? "the refrain above it." : previous.label.toLowerCase() + "."),
        "The times are " + timeText(previous.time) + " and " + timeText(mark.time)
          + ". Drag the mark, or type its time in the words.",
      ];
    }
    previous = mark;
  }
  return null;
}

function wordsWithMark(words, mark, stamp) {
  return words.slice(0, mark.start) + stamp + words.slice(mark.start + mark.stamp.length);
}

function describeError(error, lead, editor) {
  const message = error.message || String(error);
  if (message.includes("already exists")) {
    return [
      "The hymn was not created.",
      "There is already a folder named " + editor.header.title.trim() + ". Change the title, or rename that folder first.",
    ];
  }
  if (message.startsWith("Auto-sync failed")) {
    return [
      "The clip could not be matched to the recording.",
      "Are they the same performance? If so, type the second in the clip at which the recording starts as the clip offset.",
    ];
  }
  const unreadable = /^(?:ffmpeg|ffprobe) could not process ['"]([^'"]+)['"]/.exec(message);
  if (unreadable) {
    return [lead, unreadable[1].split("/").pop() + " could not be read. Check that it plays, isn't damaged and has finished copying."];
  }
  return [lead, message];
}

function button(label, onclick, {primary = false, disabled = false, ...attrs} = {}) {
  return m("button.button", {type: "button", class: primary ? "primary" : "", onclick, disabled, ...attrs}, label);
}

function notice(lines, buttons) {
  return lines && m(".notice", {role: "alert"}, [
    m("strong", lines[0]), lines[1] && m("p", lines[1]), buttons && m(".notice-actions", buttons),
  ]);
}

function editorFor(name, data = {}) {
  const header = {title: "", subtitle: "", theme: "", ...data.header};
  if (name && !header.theme) header.theme = "hymnal";
  return {
    name, ...data, header, id: ++nextEditorId,
    words: data.words || "", shape: "landscape", tab: "words", time: 0, undo: [], controller: {},
    preview: null, previewKey: "", version: data.version, revision: 0, savedRevision: 0,
    uploads: new Map(), generation: 0, focusTitle: !name,
  };
}

let editor = null;
let hymns = null;
let themes = [];
let build = {};
let listError = null;
let pollError = false;
let routeGeneration = 0;

function clearPreview(item) {
  if (!item) return;
  item.previewTask?.abort();
  clearTimeout(item.previewTimer);
  if (item.preview) URL.revokeObjectURL(item.preview);
}

async function updateList() {
  const result = await request("/hymns");
  hymns = result.hymns;
  themes = result.themes;
}

async function go(name) {
  const generation = ++routeGeneration;
  const old = editor;
  if (old?.upload || old?.creating || old?.starting || old?.resolving) {
    return;
  }
  if (old && !await finishWords(old)) return;
  if (generation !== routeGeneration) return;
  if (old?.name && old.revision !== old.savedRevision) {
    await save(old);
    if (old.conflict || old.revision !== old.savedRevision || generation !== routeGeneration) return;
  }
  clearPreview(old);
  editor = null;
  listError = null;
  try {
    await updateList();
    if (generation !== routeGeneration) return;
    if (name === "") editor = editorFor(null);
    if (name) {
      const data = await request(hymnPath(name));
      if (generation !== routeGeneration) return;
      editor = editorFor(name, data);
      if (editor.built) editor.tab = "youtube";
    }
    if (generation !== routeGeneration) return;
    if (name === undefined) history.replaceState(null, "", "/");
    else history.replaceState(null, "", name ? "#hymn=" + encodeURIComponent(name) : "#new");
    if (editor) refreshPreview(editor);
  } catch (error) {
    if (generation === routeGeneration) {
      if (error.status === 404) {
        history.replaceState(null, "", "/");
        listError = [error.message + ". Its folder may have been renamed or moved."];
      } else {
        listError = ["The hymns could not be opened.", error.message];
      }
    }
  }
  m.redraw();
}

function payload(item) {
  return {version: item.version, name: item.name, header: {...item.header}, words: item.words};
}

function edited(item, {keepUndo = false} = {}) {
  item.revision++;
  item.error = null;
  if (!keepUndo) item.undo = [];
  if (item.name && !item.conflict) {
    clearTimeout(item.saveTimer);
    item.saveTimer = setTimeout(() => save(item), 300);
  }
  refreshPreview(item);
}

function save(item) {
  clearTimeout(item.saveTimer);
  if (item.saving) return item.saving;
  if (!item.name || item.conflict || item.starting || item.resolving || item.revision === item.savedRevision) return;
  item.saveError = null;
  item.saving = (async () => {
    while (item.savedRevision !== item.revision) {
      const revision = item.revision;
      try {
        const result = await json(hymnPath(item.name), "PUT", payload(item));
        item.version = result.version;
        item.savedRevision = revision;
      } catch (error) {
        if (error.status === 409) item.conflict = true;
        else item.saveError = ["Changes could not be saved.", error.message];
        break;
      }
    }
  })().finally(() => {
    item.saving = null;
    m.redraw();
  });
  m.redraw();
  return item.saving;
}

async function resolveConflict(item, keepMine) {
  item.resolving = true;
  try {
    const data = await request(hymnPath(item.name));
    if (keepMine) {
      item.version = data.version;
    } else {
      clearPreview(item);
      editor = editorFor(item.name, data);
      refreshPreview(editor);
    }
    item.conflict = false;
  } catch (error) {
    item.saveError = ["The changed file could not be opened.", error.message];
  } finally {
    item.resolving = false;
    if (keepMine && !item.conflict) await save(item);
    m.redraw();
  }
}

function activeSlide(item, marks) {
  let active = 0;
  for (const [index, mark] of marks.entries()) {
    if (mark.time !== null && mark.time <= item.time) active = index + 1;
  }
  return active;
}

function refreshPreview(item) {
  const marks = verseMarks(item.words);
  const slide = activeSlide(item, marks);
  const data = {...payload(item), slide, shape: item.shape};
  const key = JSON.stringify([data.name, data.header, data.words, data.slide, data.shape, item.tab]);
  if (item.previewKey === key) return;
  item.previewKey = key;
  clearTimeout(item.previewTimer);
  item.previewTask?.abort();
  if (!item.header.title.trim() || !item.header.theme) {
    if (item.preview) URL.revokeObjectURL(item.preview);
    item.preview = null;
    return;
  }
  item.previewTimer = setTimeout(async () => {
    const task = new AbortController();
    item.previewTask = task;
    const image = json("/preview", "POST", data, task.signal).then(blob => {
      if (item !== editor || task.signal.aborted) return;
      if (item.preview) URL.revokeObjectURL(item.preview);
      item.preview = URL.createObjectURL(blob);
      item.previewAlt = slide ? "Slide for " + marks[slide - 1].label.toLowerCase() : "Title slide";
      item.previewShape = item.shape;
      item.previewError = null;
    }, error => {
      if (item === editor && !task.signal.aborted) item.previewError = describeError(error, "The preview could not be drawn.", item);
    });
    const youtube = item.tab === "youtube"
      ? json("/youtube", "POST", data, task.signal).then(result => {
        if (item === editor && !task.signal.aborted) item.youtube = result;
      }, error => {
        if (item === editor && !task.signal.aborted) item.youtube = {error: error.message};
      })
      : Promise.resolve();
    await Promise.all([image, youtube]);
    m.redraw();
  }, 160);
}

function pasteWords(item, raw) {
  const revision = ++item.generation;
  item.pasteText = raw;
  const pending = (async () => {
    try {
      const result = await json("/words", "POST", {text: raw});
      if (editor !== item || item.generation !== revision) return true;
      item.words = result.words;
      item.pasteText = undefined;
      edited(item);
      return true;
    } catch (error) {
      if (editor === item && item.generation === revision) {
        item.error = ["The words could not be pasted.", error.message];
        item.typing = true;
        return false;
      }
      return true;
    }
  })().finally(() => {
    if (item.pasting === pending) item.pasting = null;
    m.redraw();
  });
  item.pasting = pending;
  item.pasteGeneration = revision;
  return pending;
}

function hasMarks(value) {
  return /^\[.+?\]/m.test(value);
}

function editWords(item, value) {
  ++item.generation;
  item.typing = true;
  item.pasteText = value;
  if (!value.trim() || hasMarks(value)) {
    item.words = value;
    edited(item);
  }
}

async function finishWords(item) {
  if (item.typing) {
    item.typing = false;
    const value = item.pasteText;
    if (value?.trim() && !hasMarks(value) && (!item.pasting || item.generation !== item.pasteGeneration)) {
      return pasteWords(item, value);
    }
  }
  return (await item.pasting) ?? true;
}

function setMark(item, index, time) {
  const marks = verseMarks(item.words);
  if (!marks[index] || !Number.isFinite(time)) return;
  const last = Math.floor(item.duration * 10 - 0.001) / 10;
  if (last < 0.1) return;
  const stamp = timeText(Math.max(0.1, Math.min(time, last)));
  const next = wordsWithMark(item.words, marks[index], stamp);
  if (item.words === next) return;
  item.undo.push(item.words);
  item.words = next;
  edited(item, {keepUndo: true});
}

function undoMark(item) {
  if (item.undo.length) {
    item.words = item.undo.pop();
    edited(item, {keepUndo: true});
  }
}

function selectFile(item, key, file) {
  if (!file) return;
  item[key] = file;
  item.error = null;
  if (key === "audio") {
    item.audioRevision = (item.audioRevision || 0) + 1;
    item.audioError = null;
  }
}

function upload(item, file) {
  if (!file) return Promise.resolve(null);
  if (item.uploads.has(file)) return Promise.resolve(item.uploads.get(file));
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", api + "/uploads/" + encodeURIComponent(file.name));
    xhr.responseType = "json";
    xhr.upload.addEventListener("progress", event => {
      if (!event.lengthComputable) return;
      item.upload.progress = Math.floor(event.loaded / event.total * 100);
      m.redraw();
    });
    xhr.addEventListener("load", () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        item.uploads.set(file, xhr.response.id);
        resolve(xhr.response.id);
      } else {
        reject(new Error(xhr.response?.error || "The file could not be copied."));
      }
    });
    xhr.addEventListener("error", () => reject(new Error("The file could not be copied.")));
    xhr.addEventListener("abort", () => reject(new DOMException("Copy stopped", "AbortError")));
    item.upload = {xhr, file, progress: 0};
    xhr.send(file);
    m.redraw();
  });
}

async function create(item) {
  if (item.creating) return;
  item.creating = true;
  item.error = null;
  try {
    if (!await finishWords(item)) return;
    const audio = await upload(item, item.audio);
    const video = await upload(item, item.video);
    item.upload = null;
    const {name} = await json("/hymns", "POST", {
      ...Object.fromEntries(themeFields.map(key => [key, item.header[key]])), words: item.words, audio, video,
    });
    item.creating = false;
    await go(name);
  } catch (error) {
    if (error.name !== "AbortError") {
      item.error = describeError(error, "The hymn was not created.", item);
      if (error.message.includes("already exists")) requestAnimationFrame(() => document.getElementById("hymn-title")?.focus());
    }
  } finally {
    item.creating = false;
    item.upload = null;
    m.redraw();
  }
}

async function beginBuild(item) {
  if (!await finishWords(item)) return;
  await save(item);
  if (item.conflict || item.saveError || item.starting || build.running) return;
  if (verseMarks(item.words).some(mark => mark.time === null) || timingsError(verseMarks(item.words), item.duration)) return;
  item.starting = true;
  item.error = null;
  item.controller.pause?.();
  try {
    const revision = item.revision;
    const result = await json(hymnPath(item.name) + "/build", "POST", payload(item));
    item.version = result.version;
    item.savedRevision = revision;
    ++buildGeneration;
    item.buildError = null;
    build = {name: item.name, running: true, time: 0, video: 0};
    await poll();
  } catch (error) {
    if (error.status === 409) item.conflict = true;
    else item.error = describeError(error, "The video was not built.", item);
  } finally {
    item.starting = false;
    await save(item);
    m.redraw();
  }
}

async function stop(item) {
  try {
    await request("/build", {method: "DELETE"});
    ++buildGeneration;
    build = {};
  } catch (error) {
    item.error = ["The build could not be stopped.", error.message];
  }
  m.redraw();
}

let polling = null;
let buildGeneration = 0;
function poll() {
  if (polling) return polling;
  polling = (async () => {
    try {
      const previous = build;
      const generation = buildGeneration;
      const latest = await request("/build");
      if (generation !== buildGeneration) return;
      build = latest;
      pollError = false;
      const item = editor;
      if (item?.name && build.name === item.name && !build.running && build.error) {
        if (item.buildError !== build.error) {
          item.buildError = build.error;
          item.error = describeError(build.error, "The video was not built.", item);
          if (build.error.startsWith("Auto-sync failed") && item.clip) {
            item.tab = "video";
            requestAnimationFrame(() => document.getElementById("offset")?.focus());
          }
        }
      } else if (previous.running && !build.running && build.name) {
        if (item?.name === build.name) {
          const data = await request(hymnPath(item.name));
          item.built = data.built;
          item.files = data.files;
          item.tab = "youtube";
          refreshPreview(item);
        } else if (!item) {
          await updateList();
        }
      }
    } catch {
      pollError = true;
    }
  })().finally(() => {
    polling = null;
    m.redraw();
  });
  return polling;
}

async function openFolder(name) {
  try {
    await request(hymnPath(name) + "/open", {method: "POST"});
  } catch (error) {
    if (editor) editor.error = ["The folder could not be opened.", error.message];
    else listError = ["The folder could not be opened.", error.message];
    m.redraw();
  }
}

function listView() {
  const rows = hymns && hymns.toSorted((a, b) => Number(!!a.built) - Number(!!b.built));
  return m("main.library", [
    m("header", [
      m("h1", "Hymns"),
      button("New hymn", () => go(""), {primary: true}),
    ]),
    notice(listError),
    !hymns && !listError ? m("p", "Loading hymns…") : null,
    rows?.length === 0 ? m("p", "No hymns yet.") : null,
    m("ol.hymns", rows?.map(item => m("li", {key: item.name}, item.error ? [
      m(".hymn-row.problem", [
        m("span.hymn-name", item.name),
        m("span.problem-text", item.error),
        button("Open folder", () => openFolder(item.name)),
      ]),
    ] : [
      m("button.hymn-row", {type: "button", onclick: () => go(item.name)}, [
        m("span.hymn-name", item.title || item.name),
        m("span.subtitle", item.subtitle),
        m("span.length", durationText(item.duration)),
        m("span.row-status", build.running && build.name === item.name ? "Building"
          : item.untimed ? missingText(item.untimed)
          : item.built ? "Built " + dateText(item.built) : "Ready to build"),
      ]),
    ]))),
  ]);
}

const missingText = count => count + (count === 1 ? " mark missing" : " marks missing");

function fitTitle({dom}) {
  // A single-line input does not reliably draw an ellipsis when focused.
  const font = getComputedStyle(dom);
  const canvas = document.createElement("canvas").getContext("2d");
  const width = dom.clientWidth;
  let size = 28;
  for (; size > 22; size--) {
    canvas.font = size + "px " + font.fontFamily;
    if (canvas.measureText(dom.value).width <= width) break;
  }
  dom.style.fontSize = size + "px";
}

const FittedTitle = {
  oncreate(vnode) {
    vnode.state.resize = new ResizeObserver(() => fitTitle(vnode));
    vnode.state.resize.observe(vnode.dom);
    document.fonts.ready.then(() => fitTitle(vnode));
    fitTitle(vnode);
    if (vnode.attrs.focusTitle) vnode.dom.focus();
  },
  onupdate: fitTitle,
  onremove(vnode) { vnode.state.resize.disconnect(); },
  view({attrs}) {
    const {focusTitle, ...input} = attrs;
    return m("input#hymn-title.hymn-title", {...input, type: "text"});
  },
};

function headerFields(item) {
  function bind(key) {
    return {
      value: item.header[key], disabled: item.creating || item.resolving,
      oninput: event => {
        item.header[key] = event.target.value;
        edited(item, {keepUndo: true});
      },
    };
  }
  const selected = item.header.theme;
  return m(".header-fields", [
    m("label", ["Title", m(FittedTitle, {...bind("title"), title: item.header.title, focusTitle: item.focusTitle})]),
    m("label", ["Subtitle", m("input[type=text]", {...bind("subtitle"), title: item.header.subtitle})]),
    m("label", ["Theme", m("select", {...bind("theme"), "aria-label": "Theme"}, [
      !selected && m("option[value='']", {disabled: true}, "Choose"),
      selected && !themes.some(theme => theme.name === selected) && m("option", {value: selected}, selected),
      ...themes.map(theme => m("option", {value: theme.name, disabled: !!theme.error}, theme.name)),
    ])]),
  ]);
}

function tabBar(item, missing) {
  const tabs = ["words", ...(item.name ? ["youtube"] : []), ...(item.clip ? ["video"] : [])];
  return m(".tabs", [
    ...tabs.map(tab => m("button", {
      type: "button", "aria-pressed": String(item.tab === tab),
      onclick: async () => {
        if (!await finishWords(item)) return;
        item.tab = tab;
        refreshPreview(item);
        m.redraw();
      },
    }, tab === "youtube" ? "YouTube" : titleCase(tab))),
    item.name && missing > 0 && m("small", missingText(missing)),
  ]);
}

function showWords(item, marks, active, next) {
  if (item.typing || !item.words.trim()) {
    return m("textarea.words-input", {
      "aria-label": "Words", spellcheck: false,
      placeholder: "Paste the words here. Leave this empty for a title slide only.",
      disabled: item.creating || item.resolving,
      value: item.pasteText ?? item.words,
      oncreate: ({dom}) => {
        if (item.focusWords) {
          dom.focus();
          dom.setSelectionRange(item.caret, item.caret);
          dom.scrollTop = item.wordsScroll || 0;
          item.focusWords = false;
        }
      },
      onfocus: () => { item.typing = true; },
      oninput: event => editWords(item, event.target.value),
      onpaste: event => {
        if (event.target.value && event.target.selectionEnd - event.target.selectionStart !== event.target.value.length) return;
        const raw = event.clipboardData.getData("text/plain");
        if (!raw.trim() || hasMarks(raw)) return;
        event.preventDefault();
        item.typing = false;
        pasteWords(item, raw);
      },
      onblur: () => finishWords(item),
      onkeydown: event => {
        if (event.key !== "Escape") return;
        event.preventDefault();
        finishWords(item);
        requestAnimationFrame(() => {
          item.controller.focusMark?.();
          if (document.activeElement === event.target) focusMark();
        });
      },
    });
  }
  const editAt = (event, index) => {
    if (item.creating || item.resolving) return;
    item.pasteText = item.words;
    item.typing = true;
    item.focusWords = true;
    item.caret = index < 0 ? item.words.length : marks[index].start;
    item.wordsScroll = event.currentTarget.closest(".panel-scroll").scrollTop;
  };
  return m(".panel-scroll.words-list", {
    onclick: event => {
      if (event.target === event.currentTarget) editAt(event, -1);
    },
    onupdate: ({dom}) => {
      if (item.playing && dom.dataset.active !== String(active)) {
        const line = dom.querySelector(".current");
        if (line) {
          if (line.offsetTop < dom.scrollTop) dom.scrollTop = line.offsetTop;
          if (line.offsetTop + line.offsetHeight > dom.scrollTop + dom.clientHeight) {
            dom.scrollTop = Math.min(line.offsetTop, line.offsetTop + line.offsetHeight - dom.clientHeight);
          }
        }
      }
      dom.dataset.active = active;
    },
  }, marks.length ? marks.map((mark, index) => m(".verse", {
    class: [active === index + 1 && "current", index === next && "next"].filter(Boolean).join(" "),
  }, [
    m("button.stamp", {
      type: "button",
      disabled: !item.name || (mark.time === null && index !== next) || item.starting || (build.running && build.name === item.name),
      title: mark.time === null ? "Mark at the playhead" : "Seek to " + mark.label.toLowerCase(),
      onclick: () => mark.time === null
        ? item.controller.mark?.()
        : item.controller.seek?.(mark.time),
    }, mark.time === null ? (index === next ? "Next · " + mark.label : mark.label + " · Not marked") : mark.label + " · " + timeText(mark.time)),
    m("button.lines", {type: "button", title: "Edit " + mark.label.toLowerCase(), onclick: event => editAt(event, index)}, mark.text),
  ])) : button("Edit words", event => editAt(event, -1)));
}

function youtubePanel(item) {
  const meta = item.youtube;
  if (!meta) return m(".panel-scroll", m("p", "Preparing YouTube details…"));
  if (meta.error) return m(".panel-scroll", notice(["YouTube details could not be prepared.", meta.error]));
  return m(".panel-scroll.youtube", ["title", "description"].map(key => m("section", [
    m("header", [
      m("small", titleCase(key)),
      m("button.text-button", {
        type: "button", "aria-label": "Copy " + key, onclick: async () => {
          try {
            await navigator.clipboard.writeText(meta[key]);
            item.copied = key;
          } catch (error) {
            item.error = ["The text could not be copied.", error.message];
          }
          m.redraw();
        },
      }, item.copied === key ? "Copied" : "Copy"),
    ]),
    m("p", meta[key]),
  ])));
}

function videoPanel(item) {
  const theme = themes.find(row => row.name === item.header.theme) || {};
  function field(label, key, placeholder, hint, options) {
    const attrs = {
      id: key, placeholder, value: item.header[key] || "",
      oninput: event => {
        item.header[key] = event.target.value;
        edited(item, {keepUndo: true});
      },
    };
    return m(".setting", [
      m("label", {for: key}, label),
      options ? m("select", attrs, options.map(([value, caption]) => m("option", {value}, caption)))
        : m("input[type=text]", attrs),
      hint && m("small", hint),
    ]);
  }
  return m(".panel-scroll.settings", [
    m(".setting", [
      m("span", "Preview"),
      m(".shapes", ["landscape", "portrait"].map(shape => m("button", {
        type: "button", "aria-pressed": String(item.shape === shape),
        onclick: () => {
          item.shape = shape;
          refreshPreview(item);
        },
      }, titleCase(shape)))),
    ]),
    field("Blur", "blur", (theme.blur ?? 14) + " (theme)", "0 for none"),
    field("Darken", "dim", (theme.dim ?? 0.2) + " (theme)", "0 to 1"),
    field("Lyrics", "style", "", "", [
      ["", titleCase(theme.style || "band") + " (theme)"], ["band", "Band"], ["shadow", "Shadow"],
    ]),
    field("Crop " + item.shape, item.shape === "portrait" ? "crop_portrait" : "crop", "Whole picture", "x, y, width, height"),
    field("Clip offset", "offset", "Automatic", "seconds"),
    item.header.offset && field("Clip drift", "drift", "0", "parts per million"),
  ]);
}

function recordingControls(item) {
  return m(".file-control", [
    m("label.button.file-button", {
      class: !item.audio ? "primary" : "", "aria-disabled": String(item.creating),
    }, [
      item.audio ? "Change recording" : "Choose recording",
      m("input[type=file]", {
        accept: audioExtensions, disabled: item.creating,
        "aria-label": item.audio ? "Change recording" : "Choose recording",
        onchange: event => {
          selectFile(item, "audio", event.target.files[0]);
          event.target.value = "";
        },
      }),
    ]),
    item.audio && m("span.file-name", {title: item.audio.name}, item.audio.name),
  ]);
}

function createControls(item, ready) {
  if (item.upload) return m(".action-row", [
    button("Stop", () => item.upload.xhr.abort()),
    m("span.action-text", {role: "status"}, "Copying " + item.upload.file.name + ", " + item.upload.progress + "%"),
    button("Create hymn", null, {disabled: true}),
  ]);
  return m(".action-row", [
    item.video ? button("Remove phone clip", () => { item.video = null; }, {disabled: item.creating}) :
      m("label.button.file-button", {"aria-disabled": String(item.creating)}, [
        "Add phone clip",
        m("input[type=file]", {
          accept: clipExtensions, disabled: item.creating, "aria-label": "Add phone clip",
          onchange: event => selectFile(item, "video", event.target.files[0]),
        }),
      ]),
    m("span.action-text", item.creating ? "Creating hymn…" : item.video?.name || (ready ? "" : "Needs a title, a theme and a recording.")),
    button("Create hymn", () => create(item), {disabled: !ready || item.creating, primary: ready}),
  ]);
}

function buildControls(item, missing, invalid) {
  if (build.running && build.name === item.name) {
    const progress = item.clip ? build.video === 0 ? "Step 1 of 3, matching the clip to the recording"
      : "Step " + (build.video + 1) + " of 3, the " + (build.video === 1 ? "landscape" : "portrait") + " video"
      : "Building video";
    return m(".action-row", [
      m("span.action-text", {role: "status"}, progress + (build.video || !item.clip
        ? ": " + durationText(build.time) + " of " + durationText(item.duration) : "")),
      button("Stop", () => stop(item)),
    ]);
  }
  const disabled = !!(missing || invalid || build.running || item.conflict || item.starting || !item.header.title.trim());
  if (item.built) {
    return m(".action-row", [
      m("span.action-text", "Built " + dateText(item.built) + "."),
      button("Build again", () => beginBuild(item), {disabled}),
      button("Open folder", () => openFolder(item.name), {primary: true}),
    ]);
  }
  return m(".action-row.button-only", [
    build.running && m("span.action-text", {role: "status"}, build.name + " is still being built."),
    button("Build video", () => beginBuild(item), {primary: !disabled, disabled}),
  ]);
}

function editorView(item) {
  const marks = verseMarks(item.words);
  const missing = marks.filter(mark => mark.time === null).length;
  const next = marks.findIndex(mark => mark.time === null);
  const active = activeSlide(item, marks);
  const invalid = item.name && timingsError(marks, item.duration);
  const making = !item.name;
  const ready = !!(item.header.title.trim() && item.header.theme && item.audio);
  const backDisabled = !!(item.creating || item.resolving || item.starting);
  const status = item.name && (item.conflict || item.saveError ? "Not saved"
    : item.saving || item.revision !== item.savedRevision ? "Saving…" : "Saved");
  const controls = making ? recordingControls(item) : undefined;
  const action = making ? createControls(item, ready) : buildControls(item, missing, invalid);
  const audio = item.name ? api + hymnPath(item.name) + "/audio" : item.audio;
  const conflict = item.conflict && notice([
    "slides.txt was changed outside this page.", "Which version should be kept?",
  ], [
    button("Use the changed file", () => resolveConflict(item, false), {disabled: item.resolving}),
    button("Keep this version", () => resolveConflict(item, true), {disabled: item.resolving}),
  ]);
  const expanded = item.metadataOpen ?? making;
  return m("main.editor", [
    m(".top-bar", [
      m("button.text-button", {type: "button", onclick: () => go(), disabled: backDisabled}, "All hymns"),
      m("small", {role: "status"}, status),
    ]),
    m(".metadata", [
      m("button.text-button", {
        type: "button", "aria-expanded": String(expanded),
        onclick: () => { item.metadataOpen = !expanded; },
      }, "Title and theme"),
      headerFields(item),
    ]),
    m("section.side-panel", {"aria-label": "Hymn details"}, [
      tabBar(item, missing),
      conflict,
      notice(item.saveError, item.conflict ? null : button("Retry saving", () => save(item))),
      notice(item.error || invalid || item.audioError || item.previewError ||
        (pollError && build.running ? ["The build status could not be read."] : null)),
      item.tab === "words" ? showWords(item, marks, active, next)
        : item.tab === "youtube" ? youtubePanel(item) : videoPanel(item),
    ]),
    m(".preview", [
      item.preview && m("img", {src: item.preview, alt: item.previewAlt, class: item.previewShape}),
    ]),
    audio ? m(Transport, {
      key: "audio-" + item.id + "-" + (item.audioRevision || 0),
      audio, peaksUrl: item.name ? api + hymnPath(item.name) + "/peaks" : undefined,
      duration: item.duration, marks, next, nextLine: marks[next]?.text.split("\n")[0],
      canUndo: item.undo.length > 0, controller: item.controller, compact: making,
      editable: !making && !item.starting && !(build.running && build.name === item.name), controls, action,
      onmark: time => setMark(item, next, time),
      onmove: (index, time) => setMark(item, index, time),
      onundo: () => undoMark(item),
      onplaying: playing => {
        item.playing = playing;
        m.redraw();
      },
      onseek: time => { item.time = time; refreshPreview(item); m.redraw(); },
      onerror: error => { item.audioError = ["The recording could not be played.", error.message || error]; m.redraw(); },
    }) : m(".empty-transport", {key: "empty"}, [m(".empty-wave"), controls, action]),
    m("footer.shortcuts", {"aria-label": "Keyboard shortcuts"}, making ? [] : [
      m("span", [m("kbd", "Space"), " Play / pause"]),
      m("span", [m("kbd", "M"), " Mark"]),
      m("span", [m("kbd", "←"), " ", m("kbd", "→"), " Step 0.1s"]),
      m("span", [m("kbd", "+"), " ", m("kbd", "−"), " Zoom"]),
      m("span", [m("kbd", "Ctrl/⌘ Z"), " Undo"]),
      m("span", [m("kbd", "Shift Z"), " Fit"]),
      m("span", [m("kbd", "Shift ←/→"), " Seek 5s"]),
      m("span", [m("kbd", "Home/End"), " Start / end"]),
    ]),
  ].map((child, index) => {
    // Mithril requires siblings to either all be keyed or all be unkeyed.
    if (child.key == null) child.key = index;
    return child;
  }));
}

window.addEventListener("beforeunload", event => {
  if (editor?.creating || editor?.pasting || (editor?.name && editor.revision !== editor.savedRevision)) {
    event.preventDefault();
    event.returnValue = "";
  }
});

m.mount(document.body, {view: () => editor ? editorView(editor) : listView()});
const route = location.hash === "#new" ? "" : new URLSearchParams(location.hash.slice(1)).get("hymn") || undefined;
go(route);
poll();
setInterval(poll, 1000);
