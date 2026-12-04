import {
    accept, action, api, badge, clock, columns, element, field, grid, input, intValue,
    muted, notice, panel, query, row, span, stack, table, title,
} from "./ui.js";

function clipLink(clip) {
    if (clip.full) return "/recording.wav";
    const {start_ms, end_ms, channel} = clip;
    return query("/clip", {start_ms, end_ms, channel});
}

export function player(root) {
    const caption = element("strong");
    const player = element("audio", {controls: true, preload: "metadata", "aria-label": "Selected hearing audio"});
    const download = element("a", {download: "hearing-clip.wav"}, "Save WAV");
    let next;
    const close = action("Close player", () => {
        next = undefined;
        player.pause();
        player.removeAttribute("src");
        player.load();
        root.hidden = true;
    });
    root.replaceChildren(element("div", {class: "row spread"}, caption, row(download, close)), player);
    player.addEventListener("ended", () => {
        const callback = next;
        next = undefined;
        callback?.();
    });
    return {
        pause() {
            next = undefined;
            player.pause();
        },
        open(clip, label = "", autoplay = true, onEnded) {
            next = onEnded;
            caption.textContent = label || span(clip);
            const source = clipLink(clip);
            download.href = source;
            player.src = source;
            root.hidden = false;
            if (autoplay) player.play().catch(() => {
                if (player.getAttribute("src") === source) notice("Audio is ready. Press Play in the player.");
            });
        },
    };
}

function draw(canvas, bins, selection) {
    const ratio = window.devicePixelRatio || 1;
    const width = Math.max(canvas.clientWidth, 260);
    const height = 108;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    const pen = canvas.getContext("2d");
    pen.scale(ratio, ratio);
    const baseline = height / 2;
    const step = width / bins.length;
    if (selection) {
        pen.fillStyle = "#d4e9da";
        pen.fillRect(selection[0] * width, 0, (selection[1] - selection[0]) * width, height);
    }
    pen.fillStyle = "#bacac4";
    pen.fillRect(0, baseline, width, 1);
    for (const [index, item] of bins.entries()) {
        const upper = baseline - item.max * (baseline - 5);
        const bottom = baseline - item.min * (baseline - 5);
        pen.fillStyle = item.clipped_frames ? "#9e4037" : "#337466";
        pen.fillRect(index * step, upper, Math.max(1, step - .4), Math.max(1, bottom - upper));
    }
}

function position(event, canvas) {
    const view = canvas.getBoundingClientRect();
    return Math.max(0, Math.min(1, (event.clientX - view.left) / Math.max(1, view.width)));
}

function gain(value) {
    if (!value) return "Silent";
    return `${(20 * Math.log10(value)).toFixed(1)} dBFS`;
}

export async function listenView(root, context) {
    const duration = context.recording.duration_ms;
    const first = input("0", {type: "number", min: 0, max: duration - 1});
    const last = input(String(duration), {type: "number", min: 1, max: duration});
    const selectedStart = input("0", {type: "number", min: 0, max: duration - 1});
    const selectedEnd = input(String(duration), {type: "number", min: 1, max: duration});
    const view = stack();
    const levels = stack();
    const rangeText = muted("");
    const zoom = panel(element("h2", {}, "Waveform window"),
        grid(field("Start (ms)", first), field("End (ms)", last)),
        row(action("Apply window", accept(update)), action("Use listening range", accept(async () => {
            first.value = selectedStart.value;
            last.value = selectedEnd.value;
            await update();
        })), action("Entire recording", accept(async () => {
            first.value = "0";
            last.value = String(duration);
            await update();
        }))));
    const play = panel(element("h2", {}, "Listen to a range"),
        grid(field("Start (ms)", selectedStart), field("End (ms)", selectedEnd)),
        row(context.recording.channels.map(channel => action(`Play ${channel}`, accept(() => playRange(channel)))),
            action("Play stereo recording", () => context.play({full: true}, "Complete recording"))));
    function selection(start, end) {
        selectedStart.value = String(start);
        selectedEnd.value = String(end);
    }
    function playRange(channel) {
        const start = intValue(selectedStart, "Start");
        const end = intValue(selectedEnd, "End");
        if (start < 0 || end > duration || end <= start) throw new Error("Choose a non-empty range within the recording.");
        context.play({start_ms: start, end_ms: end, channel});
    }
    let generation = 0;
    async function update() {
        const revision = ++generation;
        const start = intValue(first, "Start");
        const end = intValue(last, "End");
        const input = {start_ms: start, end_ms: end};
        const [waveform, measurements] = await Promise.all([
            api(query("/listen/waveform", {...input, bins: 700})),
            api(query("/listen/levels", input)),
        ]);
        if (revision !== generation) return;
        rangeText.textContent = `${clock(start)} — ${clock(end)} · ${waveform.sample_rate} samples/s`;
        selection(start, end);
        const plots = Object.entries(waveform.channels).map(([channel, bins]) =>
            channelPlot(channel, bins, start, end, selection, playRange));
        view.replaceChildren(...plots);
        levels.replaceChildren(table(["Channel", "Peak", "RMS", "Clipped samples", "Quiet intervals"],
            measurements.levels.map(item =>
                [item.channel, gain(item.peak), gain(item.rms), item.clipped_frames, `${item.quiet_buckets} / ${item.total_buckets}`])));
    }
    title(root, "Recording", columns(zoom, play),
        panel(element("h2", {}, "Channels"), rangeText, view),
        panel(element("h2", {}, "Signal levels"), levels));
    await update();
}

function channelPlot(channel, bins, start, end, selectRange, playRange) {
    const canvas = element("canvas", {class: "waveform", role: "img", "aria-label": `${channel} waveform`});
    const arrow = muted("Drag to choose the listening range, or enter the start and end above.");
    let origin;
    let selection;
    const repaint = () => draw(canvas, bins, selection);
    const observer = new ResizeObserver(entries => {
        if (entries[0].contentRect.width > 0) repaint();
    });
    observer.observe(canvas);
    canvas.addEventListener("pointerdown", event => {
        origin = position(event, canvas);
        selection = [origin, origin];
        canvas.setPointerCapture(event.pointerId);
        repaint();
    });
    canvas.addEventListener("pointermove", event => {
        if (origin === undefined) return;
        const at = position(event, canvas);
        selection = [Math.min(origin, at), Math.max(origin, at)];
        repaint();
    });
    canvas.addEventListener("pointerup", () => {
        if (origin === undefined) return;
        origin = undefined;
        const first = start + Math.floor(selection[0] * (end - start));
        const last = start + Math.ceil(selection[1] * (end - start));
        if (first < last) selectRange(first, last);
    });
    canvas.addEventListener("pointercancel", () => { origin = undefined; });
    return stack(row(badge(channel), action("Play selection", accept(() => playRange(channel)))), canvas, arrow);
}
