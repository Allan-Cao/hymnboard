/* global m, WaveSurfer */
"use strict";

const Transport = (() => {
    const ISSUE = "This recording could not be read. Check that it plays, isn't damaged and has finished copying.";
    const AIFF = "This browser can't play AIFF recordings. Choose a WAV or FLAC to listen and mark verses here.";
    const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
    const clock = (seconds) => {
        const whole = Math.floor(seconds || 0);
        return Math.floor(whole / 60) + ":" + String(whole % 60).padStart(2, "0");
    };
    const precise = seconds => {
        const tenths = Math.round(Math.max(0, seconds || 0) * 10);
        return Math.floor(tenths / 600) + ":" + String(Math.floor(tenths / 10) % 60).padStart(2, "0") + "." + tenths % 10;
    };
    const percent = (part, total) => clamp(total ? part / total : 0, 0, 1) * 100 + "%";

    // Take the loudest sample in each column, so the small gaps in the waveform stay visible.
    function drawPeaks(channels, context, stroke) {
        const { width, height } = context.canvas;
        const length = channels[0].length;
        context.beginPath();
        context.moveTo(0, height);
        for (let x = 0; x < width; x++) {
            const first = Math.floor(x * length / width);
            const end = Math.max(first + 1, Math.floor((x + 1) * length / width));
            let peak = 0;
            for (const channel of channels) {
                for (let i = first; i < end; i++) peak = Math.max(peak, Math.abs(channel[i]));
            }
            context.lineTo(x, height - 1 - Math.min(1, peak) * (height - 3));
        }
        context.strokeStyle = stroke;
        context.lineWidth = window.devicePixelRatio || 1;
        context.stroke();
        context.lineTo(width, height);
        context.closePath();
        context.fill();
    }

    function control(label, hotkey, options) {
        return m("button.transport-button", {
            type: "button",
            class: [options.primary && "transport-primary", options.kind].filter(Boolean).join(" "),
            disabled: options.disabled,
            onclick: options.click,
            "aria-keyshortcuts": hotkey || undefined,
            "aria-label": options["aria-label"],
        }, label, hotkey && m("span.transport-key", { "aria-hidden": "true" }, hotkey));
    }

    function focusMark() {
        document.querySelector(".transport-mark:enabled")?.focus({ preventScroll: true });
    }
    window.focusMark = focusMark;

    return function () {
        let attrs, root, wave, track, viewport, controller;
        let zoom = 1;
        let current = 0, lastTick = 0, duration = 0;
        let ready = false, started = false, playing = false, error = "", loading = false;
        let drag = null, hover = null;
        const pending = new AbortController();
        const editing = () => !attrs.compact && attrs.editable !== false && !attrs.controls;
        const nextMark = () => attrs.next >= 0 ? attrs.marks?.[attrs.next] : null;

        function notifyTime(time, immediate = false) {
            current = time;
            const now = performance.now();
            if (!immediate && now - lastTick < 100) return;
            lastTick = now;
            if (playing && !drag && viewport && track && zoom > 1) {
                const x = time / duration * track.clientWidth;
                if (x > viewport.scrollLeft + viewport.clientWidth * 0.9 || x < viewport.scrollLeft)
                    viewport.scrollLeft = Math.max(0, x - viewport.clientWidth * 0.2);
            }
            attrs.onseek?.(time);
            m.redraw();
        }

        function reveal(time) {
            if (!viewport || !track || zoom <= 1) return;
            const x = time / duration * track.clientWidth;
            if (x < viewport.scrollLeft || x > viewport.scrollLeft + viewport.clientWidth)
                viewport.scrollLeft = Math.max(0, x - viewport.clientWidth / 2);
        }

        function seek(time) {
            if (!ready || error) return;
            const value = clamp(time, 0, duration);
            wave.setTime(value);
            reveal(value);
            notifyTime(value, true);
        }

        function fail(message) {
            if (pending.signal.aborted || error) return;
            error = message;
            loading = false;
            attrs.onerror?.(message);
            m.redraw();
        }

        async function mediaError(audio) {
            if (typeof audio === "string") {
                try {
                    const response = await fetch(audio, { method: "HEAD", signal: pending.signal });
                    if (/aiff/i.test(response.headers.get("Content-Type") || "")) {
                        fail(AIFF);
                        return;
                    }
                } catch (err) {
                    if (err.name === "AbortError") return;
                }
            }
            fail(ISSUE);
        }

        function setPlaying(value) {
            playing = value;
            if (value) started = true;
            attrs.onplaying?.(value);
            notifyTime(wave.getCurrentTime(), true);
        }

        function togglePlay() {
            if (!editing() || !ready || error) return;
            if (playing) {
                wave.pause();
            } else {
                wave.play().catch(() => fail(ISSUE));
            }
        }

        function changeZoom(factor) {
            if (!ready || !viewport) return;
            const next = clamp(zoom * factor, 1, 16);
            if (next === zoom) return;
            zoom = next;
            m.redraw.sync();
            viewport.scrollLeft = Math.max(0, current / duration * track.clientWidth - viewport.clientWidth / 2);
        }

        function mark() {
            if (editing() && ready && !error && nextMark()) {
                attrs.onmark?.(wave.getCurrentTime());
                m.redraw();
            }
        }

        function undo() {
            if (!editing() || !attrs.canUndo) return;
            attrs.onundo?.();
            m.redraw();
            if (playing) requestAnimationFrame(focusMark);
        }

        function keydown(event) {
            if (!editing() || !ready || error || event.defaultPrevented || event.isComposing || event.altKey ||
                event.target.closest?.("input, select, textarea, [contenteditable], dialog")) return;
            const key = event.key;
            if (event.ctrlKey || event.metaKey) {
                if (key.toLowerCase() === "z" && !event.shiftKey) {
                    if (!event.repeat) undo();
                    event.preventDefault();
                }
                return;
            }
            if (key === " " || key === "p" || key === "P") {
                if (!event.repeat) togglePlay();
            } else if (key === "ArrowLeft" || key === "ArrowRight") {
                // A focused marker handles its own arrows and stops propagation.
                const step = event.shiftKey ? 5 : 0.1;
                seek(wave.getCurrentTime() + (key === "ArrowLeft" ? -step : step));
            } else if (key === "Home") seek(0);
            else if (key === "End") seek(duration);
            else if (key === "+" || key === "=") changeZoom(2);
            else if (key === "-") changeZoom(0.5);
            else if (key.toLowerCase() === "z" && event.shiftKey) changeZoom(1 / zoom);
            else if (key === "z" || key === "Z") { if (!event.repeat) undo(); }
            else if (key === "m" || key === "M") {
                if (!event.repeat) mark();
            } else return;
            event.preventDefault();
        }

        async function load() {
            const audio = attrs.audio;
            if (!audio) return;
            duration = attrs.duration || 0;
            loading = true;
            const css = getComputedStyle(root);
            wave = WaveSurfer.create({
                container: root.querySelector(".transport-canvases"),
                height: 64,
                waveColor: css.getPropertyValue("--border").trim() || "#d0d6d3",
                progressColor: css.getPropertyValue("--primary").trim() || "#2a4a3a",
                cursorWidth: 0,
                interact: false,
                renderFunction: (channels, context) => drawPeaks(channels, context,
                    css.getPropertyValue("--foreground-muted").trim() || "#536058"),
            });
            wave.on("ready", (seconds) => {
                duration = duration || seconds;
                ready = duration > 0;
                loading = false;
                m.redraw();
            });
            wave.on("play", () => setPlaying(true));
            wave.on("pause", () => setPlaying(false));
            wave.on("finish", () => setPlaying(false));
            wave.on("timeupdate", notifyTime);
            wave.on("error", () => mediaError(audio));
            if (typeof audio !== "string" && /\.aiff?$/i.test(audio.name)) {
                fail(AIFF);
                return;
            }
            try {
                if (typeof audio !== "string") {
                    await wave.loadBlob(audio);
                } else if (attrs.peaksUrl) {
                    const response = await fetch(attrs.peaksUrl, { signal: pending.signal });
                    if (!response.ok) throw new Error("Could not load peaks");
                    const { peaks } = await response.json();
                    if (pending.signal.aborted) return;
                    await wave.load(audio, [peaks], duration);
                } else {
                    await wave.load(audio);
                }
            } catch (err) {
                if (err.name !== "AbortError") mediaError(audio);
            }
        }

        function seekAt(time) {
            if (!editing()) return;
            seek(time);
            if (playing) focusMark();
        }

        function position(event) {
            const bounds = track.getBoundingClientRect();
            return clamp((event.clientX - bounds.left) / bounds.width, 0, 1) * duration;
        }

        function moveKey(event, mark) {
            const step = event.shiftKey ? 1 : 0.1;
            let time;
            switch (event.key) {
                case "ArrowLeft": case "ArrowDown": time = mark.time - step; break;
                case "ArrowRight": case "ArrowUp": time = mark.time + step; break;
                case "Home": time = 0; break;
                case "End": time = duration; break;
                default: return;
            }
            event.stopPropagation();
            event.preventDefault();
            reveal(time);
            attrs.onmove?.(mark.index, clamp(time, 0, duration));
        }

        function handle(mark, before, after) {
            const positionStyle = percent(mark.time, duration);
            const gap = Math.min(before ? mark.time - before.time : Infinity, after ? after.time - mark.time : Infinity);
            const hit = Math.max(9, Math.min(25, gap / duration * (track?.clientWidth || 1000)));
            return m("button.transport-handle", {
                key: mark.index,
                type: "button",
                role: "slider",
                disabled: !editing(),
                "aria-label": "Start of " + mark.label.toLowerCase(),
                "aria-valuemin": 0,
                "aria-valuemax": duration,
                "aria-valuenow": mark.time,
                "aria-valuetext": precise(mark.time),
                title: mark.label + " · " + precise(mark.time) + " · drag to adjust",
                style: { left: positionStyle, width: hit + "px" },
                onkeydown: (event) => moveKey(event, mark),
                onpointerdown: (event) => {
                    if (!editing() || event.button !== 0) return;
                    drag = { index: mark.index, time: mark.time, start: event.clientX, moved: false };
                    event.currentTarget.setPointerCapture(event.pointerId);
                },
                onpointermove: (event) => {
                    if (drag?.index !== mark.index) return;
                    if (Math.abs(drag.start - event.clientX) >= 3) drag.moved = true;
                    if (drag.moved) { drag.time = position(event); m.redraw(); }
                },
                onpointerup: (event) => {
                    if (drag?.index !== mark.index) return;
                    const moved = drag.moved, time = drag.time;
                    drag = null;
                    if (moved) attrs.onmove?.(mark.index, time);
                    else seekAt(time);
                    event.stopPropagation();
                },
                onpointercancel: () => { drag = null; },
                onclick: (event) => event.stopPropagation(),
            }, m("span"), m("i"));
        }

        function segment(mark, end, active) {
            const number = /^verse\s+(\d+)$/i.exec(mark.label)?.[1];
            const refrain = /^refrain$/i.test(mark.label);
            return m("button.transport-segment", {
                key: mark.index,
                type: "button",
                class: active ? "is-active" : "",
                "aria-label": mark.label,
                "aria-current": active ? "true" : undefined,
                disabled: !editing() || !ready || !!error,
                style: { left: percent(mark.time, duration), width: percent(end - mark.time, duration) },
                onclick: (event) => {
                    event.stopPropagation();
                    seekAt(event.clientX ? position(event) : mark.time);
                },
            }, m("span.transport-tag", number || (refrain ? ["R", m("span.transport-refrain-tail", "efrain")] : mark.label),
                mark.index >= 0 && m("time", precise(mark.time))));
        }

        function timeline() {
            const marks = attrs.marks || [];
            const timed = duration ? marks.flatMap((mark, index) => {
                const time = drag?.index === index ? drag.time : mark.time;
                return Number.isFinite(time) && time >= 0 && time <= duration ? [{ ...mark, time, index }] : [];
            }).sort((a, b) => a.time - b.time) : [];
            const first = timed[0]?.time ?? (marks.length ? 0 : duration);
            if (marks.length && first > 0) timed.unshift({ label: "Title", time: 0, index: -1 });
            const active = timed.findLast((mark) => mark.time <= current)?.index;
            const cursor = drag?.time ?? hover;
            return m(".transport-viewport", {
                onscroll: () => { hover = null; },
                oncreate: ({dom}) => { viewport = dom; },
                onwheel: event => {
                    if (zoom > 1 && Math.abs(event.deltaY) > Math.abs(event.deltaX) && !event.ctrlKey) {
                        event.preventDefault();
                        viewport.scrollLeft += event.deltaY;
                    }
                },
            }, m(".transport-wave", {
                style: {width: (zoom * 100) + "%"},
                class: ready && !error && editing() ? "is-seekable" : "",
                oncreate: ({ dom }) => { track = dom; },
                onclick: (event) => seekAt(position(event)),
                onpointermove: event => {
                    if (ready && editing() && event.pointerType === "mouse") hover = position(event);
                },
                onpointerleave: () => { hover = null; },
            },
            m(".transport-segments", timed.map((mark, index) => {
                const end = timed[index + 1]?.time ?? duration;
                return segment(mark, end, active === mark.index);
            })),
            m(".transport-canvases", { "aria-hidden": "true" }),
            m(".transport-handles", timed.filter((mark) => mark.index >= 0).map((mark, index, actual) =>
                handle(mark, actual[index - 1], actual[index + 1]))),
            m(".transport-baseline", { "aria-hidden": "true" }),
            ready && !error && !attrs.compact && m(".transport-playhead", {
                "aria-hidden": "true", style: { left: percent(current, duration) },
            }),
            cursor != null && m(".transport-cursor", {
                "aria-hidden": "true", style: {left: percent(cursor, duration)},
            }, m("span", {class: cursor / duration * track.clientWidth - viewport.scrollLeft > viewport.clientWidth - 80 ? "before" : ""}, precise(cursor))),
            loading && m("span.transport-loading", { role: "status" }, "Reading recording…")));
        }

        return {
            oncreate(vnode) {
                root = vnode.dom;
                controller = attrs.controller;
                if (controller) Object.assign(controller, {
                    seek, mark, focusMark, getTime: () => wave?.getCurrentTime() ?? 0,
                    pause: () => wave?.pause(),
                });
                load();
                window.addEventListener("keydown", keydown);
            },
            onbeforeupdate(vnode, old) {
                if (vnode.attrs.editable === false && old.attrs.editable !== false && playing) wave?.pause();
            },
            onremove() {
                pending.abort();
                window.removeEventListener("keydown", keydown);
                wave?.destroy();
                if (controller?.seek === seek) {
                    for (const key of ["seek", "mark", "focusMark", "getTime", "pause"]) delete controller[key];
                }
            },
            view(vnode) {
                attrs = vnode.attrs;
                const next = nextMark();
                const showMark = !!next;
                const custom = attrs.controls != null || attrs.action != null;
                return m(".transport", timeline(),
                    error && !attrs.onerror && m("p.transport-error", { role: "alert" }, error),
                    (!attrs.compact || custom) && m(".transport-controls",
                        m(".transport-left", attrs.controls ?? [
                            control(playing ? "Pause" : "Play", "Space", {
                                primary: !!next && !started, kind: "transport-play",
                                disabled: !editing() || !ready || !!error, click: togglePlay,
                            }),
                            m(".transport-clock", precise(current), m("span", " / " + clock(duration))),
                            m(".transport-zoom", {"aria-label": "Timeline zoom"}, [
                                control("−", null, {kind: "transport-zoom-out", disabled: !ready || zoom <= 1, click: () => changeZoom(0.5), "aria-label": "Zoom out"}),
                                m("button.transport-fit", {type: "button", onclick: () => changeZoom(1 / zoom), title: "Fit recording (Shift+Z)", "aria-label": "Fit recording"}, zoom + "×"),
                                control("+", null, {kind: "transport-zoom-in", disabled: !ready || zoom >= 16, click: () => changeZoom(2), "aria-label": "Zoom in"}),
                            ]),
                        ]),
                        m(".transport-right",
                            showMark && control("Mark " + next.label.toLowerCase() + " here", "M", {
                                primary: true, kind: "transport-mark", disabled: !editing() || !ready || !!error, click: mark,
                            }),
                            m("p.transport-next-line", showMark ? attrs.nextLine : ""),
                            (showMark || attrs.canUndo) && control("Undo mark", "Z", {
                                kind: "transport-undo", disabled: !editing() || !attrs.canUndo, click: undo,
                            }),
                            attrs.action)));
            },
        };
    };
})();
