import {
    accept, action, api, area, badge, choice, clock, columns, details, element,
    field, grid, idPath, input, intValue, muted, notice, panel, required,
    row, span, stack, title,
} from "./ui.js";

function editorFields(record, review, context) {
    const start = input(String(record.start_ms), {type: "number", min: 0});
    const end = input(String(record.end_ms), {type: "number", min: 1});
    const channel = choice(context.recording.channels, record.channel);
    const speaker = choice(Object.entries(review.speakers), record.speaker);
    const text = area(record.text, {maxlength: 3000, rows: 4});
    const fields = grid(field("Start (ms)", start), field("End (ms)", end),
        field("Channel", channel), field("Speaker", speaker), field("Text", text, true));
    return {
        fields, text,
        read() {
            return {start_ms: intValue(start, "Start"), end_ms: intValue(end, "End"),
                channel: channel.value, speaker: speaker.value, text: required(text, "transcript text")};
        },
        play() {
            context.play({start_ms: intValue(start, "Start"), end_ms: intValue(end, "End"), channel: channel.value});
        },
    };
}

export async function reviewView(root, context) {
    const review = await api("/review");
    const objections = await api("/objections");
    const blocked = new Set(objections.objections.filter(item => item.status === "open").map(item => item.revision_id));
    const sources = new Map(review.observations.map(item => [item.id, item]));
    const view = stack();
    const inspect = panel(element("h2", {}, "Revision"), muted("Select a transcript line."));
    const filter = choice([["all", "All active"], ["pending", "Pending"], ["accepted", "Accepted"],
        ["rejected", "Rejected"], ["history", "Editorial history"], ["withheld", "Withheld observations"]], "all");
    const batchFilter = choice([["", "All batches"], ...(review.batches || []).map(batch => [batch.id,
        `${batch.id} · ${batch.status}`])], "");
    const text = input("", {type: "search", placeholder: "Search text or speaker"});
    const channel = choice([["", "Either channel"], ...context.recording.channels], "");
    const filters = grid(field("Review stage", filter), field("Recognition batch", batchFilter),
        field("Channel", channel), field("Find", text, true));
    const rebuild = () => {
        const words = text.value.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
        const rows = filter.value === "withheld"
            ? review.observations.filter(record => review.run?.withheld?.includes(record.id))
            : review.revisions.filter(record => filter.value === "history" ? !record.active :
                record.active && (filter.value === "all" || record.status === filter.value));
        const found = rows.filter(item => {
            if (batchFilter.value && item.batch_id !== batchFilter.value) return false;
            if (channel.value && channel.value !== item.channel) return false;
            const haystack = `${item.text} ${item.speaker} ${review.speakers[item.speaker] ?? ""}`.toLocaleLowerCase();
            return words.every(word => haystack.includes(word));
        });
        found.sort((left, right) => left.start_ms - right.start_ms || left.id.localeCompare(right.id));
        view.replaceChildren(muted(`${found.length} rows · editorial revision ${review.revision}`),
            ...found.map(item => cardFor(item, review, blocked, sources, inspect, context)));
    };
    filter.addEventListener("change", rebuild);
    batchFilter.addEventListener("change", rebuild);
    channel.addEventListener("change", rebuild);
    text.addEventListener("input", rebuild);
    rebuild();
    const focusId = (() => {
        try { return sessionStorage.getItem("hp:focus-revision"); } catch { return null; }
    })();
    if (focusId) {
        try { sessionStorage.removeItem("hp:focus-revision"); } catch { /* private mode */ }
        const target = view.querySelector(`[data-revision-id="${CSS.escape(focusId)}"]`);
        target?.querySelector("button")?.click();
    }
    const recognize = action(review.run ? "Replay recognition receipt" : "Load recognition suggestions", accept(async () => {
        await api("/recognize", {});
        await context.refresh();
        notice("Recognition suggestions loaded.");
    }), {class: "primary"});
    const diffsLink = action(`Batch differences${review.open_diffs ? ` (${review.open_diffs} open)` : ""}`,
        () => { window.location.hash = "diffs"; }, review.open_diffs ? {class: "primary"} : {});
    title(root, "Transcript review", row(recognize, diffsLink),
        columns(panel(element("h2", {}, "Transcript and observations"), filters, view), inspect, true));
}

function cardFor(item, review, blocked, sources, inspect, context) {
    const status = item.id.startsWith("obs-") ? "Withheld" :
        !item.active ? "Historical" : blocked.has(item.id) ? "Disputed" : item.status;
    const activate = () => {
        inspect.replaceChildren(...(item.id.startsWith("obs-")
            ? observationPanel(item, context)
            : revisionPanel(item, review, blocked.has(item.id), sources.get(item.source_id), context)));
    };
    return element("article", {class: "card stack", "data-revision-id": item.id},
        row(badge(status), element("strong", {}, review.speakers[item.speaker] || item.speaker), muted(span(item))),
        element("p", {class: "quote"}, item.text),
        row(action("Review", activate), action("Listen", () => context.play(item, item.id))));
}

function observationPanel(observation, context) {
    return [
        element("h2", {}, "Recognition observation"),
        element("p", {class: "quote"}, observation.text),
        details([["Observation", observation.id], ["Recognizer", observation.recognizer],
            ["Speaker suggestion", observation.speaker], ["Audio", span(observation)],
            ["Confidence", observation.confidence], ["Review flags", observation.flags.join(", ")]]),
        action("Listen to observation", () => context.play(observation)),
    ];
}

function revisionPanel(revision, review, blocked, source, context) {
    const content = [
        row(element("h2", {}, revision.id), badge(blocked ? "Disputed" : revision.status)),
        details([["Original observation", revision.source_id], ["Parent revision", revision.parent_id || "None"],
            ["Recognition batch", revision.batch_id || "batch-1"],
            ["Author", revision.actor || "Recognition"], ["Notes", revision.reason || ""], ["Audio", span(revision)]]),
        row(action("Listen to revision", () => context.play(revision)), action("Listen to source", () => context.play(source))),
    ];
    if (!revision.active || blocked || revision.status === "rejected") {
        content.push(element("p", {class: "quote"}, revision.text));
        return content;
    }
    const edit = editorFields(revision, review, context);
    const reason = area("", {maxlength: 400, placeholder: "What supports the editorial change?"});
    const endpoint = idPath("/review", revision.id);
    const call = async (operation, extra = {}) => {
        await api(endpoint, {action: operation, actor: context.getActor(), reason: required(reason, "editorial reason"), ...extra});
        await context.refresh();
        notice("Editorial decision saved.");
    };
    const split = stack();
    const merged = source.overlap && revision.status === "pending" && revision.parent_id === null;
    content.push(edit.fields, field("Reason", reason), row(
        action("Listen to edited range", accept(edit.play)),
        action("Accept text", accept(() => call("accept", edit.read())), {class: "primary", disabled: merged}),
        action("Reject draft", accept(() => call("reject")), {disabled: revision.status !== "pending"}),
        action("Split into parts", () => split.replaceChildren(splitForm(revision, review, context, call))),
    ));
    if (merged) content.push(muted("The recognizer marked overlapping speakers. Split or reject this draft."));
    content.push(split);
    if (revision.status === "accepted") {
        content.push(quoteForm(revision, context), objectionForm(revision, context));
    }
    return content;
}

function splitForm(revision, review, context, submit) {
    const layout = stack();
    const midpoint = revision.start_ms + Math.floor((revision.end_ms - revision.start_ms) / 2);
    const boxes = [
        editorFields({...revision, end_ms: Math.max(revision.start_ms + 1, midpoint)}, review, context),
        editorFields({...revision, start_ms: midpoint}, review, context),
    ];
    function rebuild() {
        layout.replaceChildren(...boxes.map((entry, index) => element("div", {class: "card stack"},
            row(element("h3", {}, `Part ${index + 1}`),
                action("Listen", accept(entry.play)),
                action("Remove part", () => {
                    boxes.splice(index, 1);
                    rebuild();
                }, {disabled: boxes.length <= 2})),
            entry.fields)));
    }
    rebuild();
    return stack(element("h3", {}, "Split draft"), layout, row(
        action("Add part", () => {
            if (boxes.length < 30) boxes.push(editorFields(revision, review, context));
            rebuild();
        }),
        action("Save split parts", accept(() => submit("split", {parts: boxes.map(entry => entry.read())})),
            {class: "primary"}),
    ));
}

function quoteForm(revision, context) {
    const text = area(revision.text, {readonly: true, rows: 3, "aria-label": "Select text to quote"});
    const reason = input("", {maxlength: 400});
    const excerpt = muted("Select a passage, or leave unselected to quote the full revision.");
    function unicodeOffsets() {
        const length = Array.from(text.value).length;
        if (text.selectionEnd <= text.selectionStart) return {start: 0, end: length};
        return {start: Array.from(text.value.slice(0, text.selectionStart)).length,
            end: Array.from(text.value.slice(0, text.selectionEnd)).length};
    }
    text.addEventListener("select", () => {
        const {start, end} = unicodeOffsets();
        excerpt.textContent = Array.from(text.value).slice(start, end).join("");
    });
    return stack(element("h3", {}, "Select an excerpt"), text, excerpt, field("Selection reason", reason),
        action("Add quote to edition sources", accept(async () => {
            const saved = await api("/quotes", {revision_id: revision.id, ...unicodeOffsets(),
                actor: context.getActor(), reason: required(reason, "selection reason")});
            reason.value = "";
            notice(`Quote ${saved.id} is available in Editions.`);
        })));
}

function objectionForm(revision, context) {
    const claim = area("", {maxlength: 1200});
    const reason = input("", {maxlength: 400});
    return element("details", {class: "card"},
        element("summary", {}, "Raise an objection"),
        stack(field("Claim", claim), field("Reason", reason),
            action("Record objection", accept(async () => {
                const result = await api("/objections", {revision_id: revision.id, actor: context.getActor(),
                    claim: required(claim, "objection claim"), reason: required(reason, "reason")});
                await context.refresh();
                notice(`Objection ${result.id} is open.`);
            }))));
}

export async function objectionsView(root, context) {
    const [{objections}, review] = await Promise.all([api("/objections"), api("/review")]);
    const records = new Map(review.revisions.map(item => [item.id, item]));
    const openOnly = element("input", {type: "checkbox", checked: true});
    const list = stack();
    const detail = panel(element("h2", {}, "Objection"), muted("Select an objection."));
    function filter() {
        const visible = openOnly.checked ? objections.filter(item => item.status === "open") : objections;
        list.replaceChildren(...visible.map(item => element("article", {class: "card stack"},
            row(badge(item.status), element("strong", {}, item.id), muted(`Revision ${item.revision_id}`)),
            element("p", {class: "quote"}, item.claim),
            action("Open objection", () => fillObjection(detail, item, records.get(item.revision_id), review, context)))));
        if (!visible.length) list.replaceChildren(muted("No objections in this view."));
    }
    openOnly.addEventListener("change", filter);
    filter();
    title(root, "Objections", columns(panel(element("h2", {}, "Cases"),
        element("label", {class: "row"}, openOnly, "Open objections only"), list), detail, true));
}

function fillObjection(root, item, revision, review, context) {
    root.replaceChildren(row(element("h2", {}, item.id), badge(item.status)),
        element("p", {class: "quote"}, item.claim),
        details([["Filed by", item.actor], ["Reason", item.reason], ["Audio", span(revision)]]),
        action("Listen to contested revision", () => context.play(revision)));
    if (item.decision) {
        root.append(details([["Decision", item.decision.action], ["Resolved by", item.decision.actor],
            ["Rationale", item.decision.reason], ["Replacement", item.decision.replacement_id ?? "None"]]));
        return;
    }
    const reason = area("", {maxlength: 400});
    const edits = editorFields(revision, review, context);
    const save = (decision, correction) => accept(async () => {
        const response = await api(`${idPath("/objections", item.id)}/resolve`, {
            action: decision, reason: required(reason, "decision reason"), actor: context.getActor(),
            correction: correction?.(),
        });
        await context.refresh();
        notice(`${response.id} resolved.`);
    });
    root.append(field("Decision reason", reason),
        row(action("Dismiss objection", save("dismiss"))),
        element("details", {class: "card"}, element("summary", {}, "Uphold with correction"),
            stack(edits.fields, action("Apply correction and resolve", save("uphold", edits.read), {class: "primary"}))));
}
