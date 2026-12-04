import {
    accept, action, api, area, badge, choice, clock, columns, details, element, field,
    grid, idPath, input, intValue, muted, notice, panel, query, required, row, span,
    stack, table, title,
} from "./ui.js";

function rangeFields(context) {
    const duration = context.recording.duration_ms;
    const first = input("0", {type: "number", min: 0, max: duration - 1});
    const last = input(String(duration), {type: "number", min: 1, max: duration});
    return {
        first, last,
        fields: [field("Start (ms)", first), field("End (ms)", last)],
        read() {
            const start = intValue(first, "Start"), end = intValue(last, "End");
            if (start < 0 || end > duration || start >= end) throw new Error("Choose a range inside the hearing.");
            return {start_ms: start, end_ms: end};
        },
    };
}

export async function auditView(root, context) {
    const review = await api("/review");
    const scope = choice([["all", "All"], ["pending", "Pending"], ["accepted", "Accepted"],
        ["rejected", "Rejected"], ["historical", "Historical"], ["disputed", "Disputed"]], "all");
    const channel = choice([["", "All channels"], ...context.recording.channels], "");
    const speaker = choice([["", "All speakers"], ...Object.entries(review.speakers)], "");
    const term = input("", {type: "search"});
    const range = rangeFields(context);
    const results = stack();
    const breakDown = panel(element("h2", {}, "Evidence trail"), muted("Choose a result to show its observation and history."));
    let page = 1;
    let version = 0;

    async function search() {
        const serial = ++version;
        const options = {...range.read(), q: term.value, channel: channel.value,
            speaker: speaker.value, state: scope.value, page, size: 20};
        const found = await api(query("/tools/search", options));
        if (serial !== version) return;
        const count = Math.max(1, Math.ceil(found.total / found.page_size));
        const select = item => accept(async () => {
            const result = await api(idPath("/tools/trail", item.id));
            showTrail(breakDown, result, context);
        });
        const headings = ["Revision", "Stage", "Time", "Speaker", "Excerpt", "Evidence"];
        const data = found.revisions.map(item => [item.id, badge(item.stage), span(item), item.speaker_label,
            element("p", {class: "quote"}, item.text), action("Show trail", select(item))]);
        results.replaceChildren(muted(`${found.total} results for the selected interval`), table(headings, data),
            row(action("Previous page", accept(async () => {
                page -= 1;
                await search();
            }), {disabled: page <= 1}), `Page ${page} of ${count}`,
                action("Next page", accept(async () => {
                    page += 1;
                    await search();
                }), {disabled: page >= count})));
    }
    const submit = accept(async () => {
        page = 1;
        await search();
    });
    term.addEventListener("keydown", event => {
        if (event.key === "Enter") find.click();
    });
    const find = action("Search evidence", submit, {class: "primary"});
    title(root, "Evidence search", panel(
        grid(field("Transcript, editor, or reason", term, true), field("Speaker", speaker),
            field("Channel", channel), field("State", scope), ...range.fields),
        row(find)), columns(panel(element("h2", {}, "Results"), results), breakDown, true));
    await search();
}

function showTrail(root, source, context) {
    const record = source.observation;
    const history = source.history.map(item => element("article", {class: "card stack"},
        row(element("strong", {}, item.id), badge(item.active ? item.status : "Historical"),
            item.id === source.selected ? muted("Selected") : undefined),
        element("p", {class: "quote"}, item.text),
        details([["Speaker", item.speaker], ["Audio", span(item)], ["Parent", item.parent_id || "Original"],
            ["Editor", item.actor || "Recognition"], ["Reason", item.reason || "—"],
            ["Successors", item.successors.join(", ") || "—"], ["Quotes", item.quote_ids.join(", ") || "—"],
            ["Objections", item.objections.map(obj => `${obj.id} (${obj.status})`).join(", ") || "—"]]),
        row(action("Listen", () => context.play(item)),
            ...item.citations.map(place => element("a", {href: idPath("/editions", place.edition), class: "inline-link"},
                `${place.title} · ${place.section}`)))));
    root.replaceChildren(element("h2", {}, "Evidence trail"), stack(
        row(element("strong", {}, record.id), badge("Recognition")),
        element("p", {class: "quote"}, record.text),
        details([["Source", record.recognizer], ["Confidence", record.confidence], ["Audio", span(record)],
            ["Flags", record.flags.join(", ") || "None"]]),
        action("Listen to original", () => context.play(record))), ...history);
}

export async function coverageView(root, context) {
    const range = rangeFields(context);
    const report = stack();
    function spanList(channel, description, intervals) {
        if (!intervals.length) return muted("No intervals in this view.");
        return table(["From", "Through", "Length (ms)", "Listen"], intervals.map(([start, end]) =>
            [clock(start), clock(end), end - start, action("Play", () =>
                context.play({start_ms: start, end_ms: end, channel}, `${description} · ${channel}`))]));
    }

    function forChannel(data) {
        const categories = [
            ["observed", "Recognition present"], ["pending", "Pending edit"],
            ["accepted", "Accepted and clear"], ["disputed", "Disputed revision"],
        ];
        return panel(element("h2", {}, data.channel),
            table(["Stage", "Intervals counted", "Covered audio (ms)"],
                categories.map(([key, label]) => [label, data[key].items, data[key].covered_ms])),
            ...categories.map(([key, label]) => element("details", {class: "card"},
                element("summary", {}, `${label} · ${data[key].spans.length} ranges`),
                spanList(data.channel, label, data[key].spans))),
            element("details", {class: "card"}, element("summary", {},
                `No recognition observation · ${data.observation_gaps.length} ranges`),
                spanList(data.channel, "No observation", data.observation_gaps)));
    }

    async function render() {
        const data = await api(query("/tools/coverage", range.read()));
        const channels = element("div", {class: "columns"}, data.channels.map(forChannel));
        report.replaceChildren(muted(`${clock(data.start_ms)} through ${clock(data.end_ms)}`), channels,
            panel(element("h2", {}, "Accepted attributed time"),
                table(["Speaker", "Duration of accepted lines (ms)"],
                    data.credited_time.map(item => [item.name, item.ms]))));
    }
    title(root, "Coverage", panel(grid(...range.fields), action("Update coverage", accept(render))), report);
    await render();
}

export async function notebookView(root, context) {
    let {entries, kinds} = await api("/tools/notebook");
    const list = stack();
    const detail = panel();
    const search = input("", {type: "search"});
    const category = choice([["", "All categories"], ...kinds], "");
    const channel = choice([["", "All channels"], ...context.recording.channels], "");
    let revision = 0;

    async function reload() {
        const request = ++revision;
        const result = await api(query("/tools/notebook",
            {q: search.value, kind: category.value, channel: channel.value}));
        if (request === revision) {
            entries = result.entries;
            render();
        }
    }

    function render() {
        if (!entries.length) {
            list.replaceChildren(muted("No listening notes match."));
            return;
        }
        list.replaceChildren(...entries.map(item => element("article", {class: "card stack"},
            row(badge(item.kind), element("strong", {}, item.title)),
            muted(`${span(item)} · ${item.actor}`), element("p", {class: "quote"}, item.note),
            row(action("Listen", () => context.play(item)), action("Edit note", () => edit(item))))));
    }

    function edit(entry) {
        const when = rangeFields(context);
        const name = input(entry?.title || "", {maxlength: 120});
        const text = area(entry?.note || "", {maxlength: 1200, rows: 5});
        const kind = choice(kinds, entry?.kind || kinds[0]);
        const track = choice(context.recording.channels, entry?.channel || context.recording.channels[0]);
        if (entry) {
            when.first.value = entry.start_ms;
            when.last.value = entry.end_ms;
        }

        const save = async () => {
            const body = {...when.read(), title: required(name, "note title"), note: required(text, "note text"),
                actor: context.getActor(), channel: track.value, kind: kind.value};
            const target = entry ? idPath("/tools/notebook", entry.id) : "/tools/notebook";
            const recorded = await api(target, entry ? {...body, action: "edit", generation: entry.generation} : body);
            await reload();
            edit(recorded);
            notice(`Listening note ${recorded.id} saved.`);
        };
        const buttons = row(action(entry ? "Apply note" : "Save note", accept(save), {class: "primary"}),
            action("Listen to range", accept(() => context.play({...when.read(), channel: track.value}))));
        if (entry) {
            buttons.append(action("Remove note", accept(async () => {
                if (!window.confirm(`Remove listening note “${entry.title}”?`)) return;
                await api(idPath("/tools/notebook", entry.id), {action: "remove", generation: entry.generation});
                await reload();
                edit(null);
                notice("Listening note removed.");
            }), {class: "remove"}));
        }
        detail.replaceChildren(element("h2", {}, entry ? "Edit listening note" : "New listening note"),
            field("Title", name), grid(field("Category", kind), field("Channel", track), ...when.fields),
            field("Notes", text), buttons);
        if (entry) detail.append(muted(`Saved ${entry.updated} by ${entry.actor}`));
    }

    const filters = grid(field("Search notes", search, true), field("Category", category), field("Channel", channel));
    title(root, "Listening notebook", columns(panel(element("h2", {}, "Listening notes"), filters,
        row(action("Find notes", accept(reload)), action("New note", () => edit(null))), list), detail));
    edit(null);
    render();
}

export async function activityView(root, context) {
    const range = rangeFields(context);
    const channel = choice([["", "All channels"], ...context.recording.channels], "");
    const output = stack();
    const filters = panel(grid(...range.fields, field("Channel", channel)),
        action("Update activity report", accept(build)));
    let request = 0;

    async function build() {
        const chosen = ++request;
        const view = await api(query("/tools/activity", {...range.read(), channel: channel.value}));
        if (chosen !== request) return;
        const headings = [
            "Editor", "Split decisions", "Accepted revisions",
            "Still active", "Rejected revisions", "Objections dismissed", "Objections upheld",
        ];
        const rows = view.editors.map(editor => [
            editor.name, editor.splits, editor.accepted_revisions,
            editor.active_accepted, editor.rejected_revisions, editor.objections_dismiss, editor.objections_uphold,
        ]);
        const records = rows.length
            ? table(headings, rows) : muted("No editorial actions intersect this range.");
        output.replaceChildren(muted(`${clock(view.start_ms)} through ${clock(view.end_ms)}`), records);
    }

    title(root, "Editorial activity", filters,
        panel(element("h2", {}, "Review decisions by editor"), output));
    await build();
}
