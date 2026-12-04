import {
    accept, action, api, choice, clock, columns, element, field, grid, idPath,
    input, intValue, muted, notice, panel, required, row, span, stack, title,
} from "./ui.js";

export async function playlistView(root, context) {
    let [{playlists}, {entries}] = await Promise.all([api("/tools/playlists"), api("/tools/notebook")]);
    const shell = stack();
    const directory = panel();
    const edit = panel();
    let current;
    let items = [];
    let selected = -1;
    let activePlayback = false;
    const name = input("", {maxlength: 140});
    const rows = stack();
    const range = {
        title: input("", {maxlength: 140}),
        start: input("0", {type: "number", min: 0}),
        end: input(String(context.recording.duration_ms), {type: "number", min: 1}),
        channel: choice(context.recording.channels, context.recording.channels[0]),
    };
    const form = grid(field("Clip title", range.title, true),
        field("Start (ms)", range.start), field("End (ms)", range.end),
        field("Channel", range.channel), field("Copy from notebook", notebookPicker()));
    const playback = row();
    const save = row();
    const message = muted("");

    function notebookPicker() {
        const choices = entries.map(entry => [entry.id, `${entry.title} · ${span(entry)}`]);
        const picker = choice([["", "Choose a note"], ...choices], "");
        picker.addEventListener("change", () => {
            const entry = entries.find(item => item.id === picker.value);
            if (entry) fill(entry);
        });
        return picker;
    }

    function load(record) {
        current = record;
        selected = -1;
        activePlayback = false;
        name.value = record?.title || "";
        items = (record?.clips ?? []).map(item => ({...item}));
        fill(null);
        renderItems();
        renderSave();
    }

    function fill(item) {
        range.title.value = item?.title || "";
        range.start.value = item?.start_ms ?? 0;
        range.end.value = item?.end_ms ?? context.recording.duration_ms;
        range.channel.value = item?.channel || context.recording.channels[0];
    }

    function readRange() {
        const first = intValue(range.start, "Start"), last = intValue(range.end, "End");
        if (first < 0 || first >= last || last > context.recording.duration_ms) {
            throw new Error("The audio range must be inside the recording.");
        }
        return {title: required(range.title, "clip title"), start_ms: first, end_ms: last, channel: range.channel.value};
    }

    function renderDirectory() {
        directory.replaceChildren(element("h2", {}, "Saved playlists"), action("New playlist", () => load(null)),
            playlists.length ? stack(...playlists.map(item =>
                element("article", {class: "card stack"}, element("strong", {}, item.title),
                    muted(`${item.clips.length} clips · ${clock(item.duration_ms)} total · ${item.actor}`),
                    action("Open playlist", () => load(item))))) : muted("No saved playlists."));
    }

    function reorder(index, delta) {
        activePlayback = false;
        const next = index + delta;
        [items[index], items[next]] = [items[next], items[index]];
        if (selected === index) selected = next;
        else if (selected === next) selected = index;
        renderItems();
    }

    function renderItems() {
        rows.replaceChildren(...items.map((item, index) =>
            element("article", {class: "card stack", "data-selected": selected === index || undefined},
                row(element("strong", {}, item.title), muted(span(item))),
                row(action("Select clip", () => select(index)),
                    action("Listen", () => play(index, false)),
                    action("Earlier", () => reorder(index, -1), {disabled: index === 0}),
                    action("Later", () => reorder(index, 1), {disabled: index + 1 === items.length}),
                    action("Remove", () => {
                        items.splice(index, 1);
                        if (selected >= index) selected = -1;
                        activePlayback = false;
                        renderItems();
                    }, {class: "remove"})))));
        playback.replaceChildren(action("Play in order", () => play(0, true), {disabled: !items.length}),
            action("Stop queue", () => { activePlayback = false; context.pause(); }, {disabled: !items.length}));
        message.textContent = `${items.length} clips · ${clock(items.reduce((total, clip) =>
            total + clip.end_ms - clip.start_ms, 0))} total`;
    }

    function select(index) {
        selected = index;
        fill(items[index]);
        renderItems();
    }

    function play(index, continueAfter) {
        if (index >= items.length) {
            activePlayback = false;
            return;
        }
        activePlayback = continueAfter;
        const item = items[index];
        select(index);
        context.play(item, item.title, true, () => {
            if (activePlayback && shell.isConnected) play(index + 1, true);
        });
    }

    async function update() {
        ({playlists} = await api("/tools/playlists"));
        renderDirectory();
    }

    function renderSave() {
        save.replaceChildren(action(current ? "Save playlist" : "Create playlist", accept(async () => {
            const endpoint = current ? idPath("/tools/playlists", current.id) : "/tools/playlists";
            const result = await api(endpoint, {title: required(name, "playlist name"), actor: context.getActor(),
                generation: current?.generation, clips: items});
            await update();
            load(result);
            notice("Playlist saved.");
        }), {class: "primary"}));
        if (current) save.append(action("Delete playlist", accept(async () => {
            if (!window.confirm(`Delete playlist “${current.title}”?`)) return;
            await api(idPath("/tools/playlists", current.id), {action: "remove", generation: current.generation});
            await update();
            load(null);
            notice("Playlist removed.");
        }), {class: "remove"}));
    }

    edit.append(element("h2", {}, "Listening sequence"), field("Playlist name", name),
        message, rows, playback,
        element("section", {class: "card stack"}, element("h3", {}, "Audio range"), form,
            row(action("Add clip", accept(() => {
                if (items.length >= 80) throw new Error("A playlist can contain up to 80 clips.");
                items.push(readRange());
                activePlayback = false;
                select(items.length - 1);
            })), action("Update selected clip", accept(() => {
                if (selected < 0) throw new Error("Select a clip to update.");
                items[selected] = readRange();
                activePlayback = false;
                renderItems();
            })))), save);
    renderDirectory();
    load(null);
    shell.append(columns(directory, edit));
    title(root, "Listening playlists", shell);
}
