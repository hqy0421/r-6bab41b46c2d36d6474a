import {
    accept, action, api, area, badge, choice, clock, columns, details, element,
    field, grid, idPath, input, intValue, muted, notice, panel, required, row,
    span, stack, table, title,
} from "./ui.js";

export async function planningView(root, context) {
    let state = await api("/tools/agenda");
    const tabs = row();
    const page = stack();
    let active = "Agenda";
    async function refresh() {
        state = await api("/tools/agenda");
        render();
    }
    function render() {
        page.replaceChildren(active === "Agenda" ? makeAgenda(state, context, refresh) : makeDirectory(state, context, refresh));
        for (const button of tabs.children) {
            button.classList.toggle("primary", button.textContent === active);
            button.setAttribute("aria-pressed", String(button.textContent === active));
        }
    }
    for (const label of ["Agenda", "Speaker directory"]) {
        tabs.append(action(label, () => {
            active = label;
            render();
        }));
    }
    title(root, "Session plan", tabs, page);
    render();
}

function makeAgenda(state, context, refresh) {
    const editPane = panel();
    const listing = stack();
    const channel = choice([["", "All channels"], ...context.recording.channels], "");
    const text = input("", {type: "search", placeholder: "Find a topic"});
    function edit(topic) {
        editPane.replaceChildren(...topicForm(topic, state, context, refresh));
    }
    function filter() {
        const phrase = text.value.trim().toLowerCase();
        const visible = state.topics.filter(topic => (!channel.value || topic.channel === channel.value) &&
            `${topic.title} ${topic.description} ${topic.lead_name}`.toLowerCase().includes(phrase));
        if (!visible.length) {
            listing.replaceChildren(muted("No agenda entries match."));
            return;
        }
        listing.replaceChildren(...visible.map(topic => element("article", {class: "card stack"},
            row(element("strong", {}, topic.title), badge(topic.channel)),
            muted(`${clock(topic.start_ms)} – ${clock(topic.end_ms)}`),
            element("p", {class: "quote"}, topic.description),
            details([["Lead speaker", topic.lead_name || "Unassigned"],
                ["Related revisions", topic.related_revisions.join(", ") || "None"]]),
            topic.overlaps.length > 0 ? muted(`Overlaps on this channel: ${topic.overlaps.join(", ")}`) : null,
            row(action("Listen", () => context.play(topic)), action("Edit topic", () => edit(topic))))));
    }
    text.addEventListener("input", filter);
    channel.addEventListener("change", filter);
    filter();
    edit(null);
    return columns(panel(element("h2", {}, "Running order"),
        grid(field("Search topics", text), field("Channel", channel)),
        action("New topic", () => edit(null), {class: "primary"}), listing), editPane, true);
}

function topicForm(topic, state, context, refresh) {
    const max = state.duration_ms;
    const name = input(topic?.title || "", {maxlength: 150});
    const description = area(topic?.description || "", {maxlength: 800});
    const first = input(String(topic?.start_ms ?? 0), {type: "number", min: 0, max: max - 1});
    const last = input(String(topic?.end_ms ?? max), {type: "number", min: 1, max});
    const channel = choice(context.recording.channels, topic?.channel || context.recording.channels[0]);
    const speakers = choice([["", "Unassigned"], ...state.speakers.map(person => [person.id, person.name])],
        topic?.lead || "");
    const endpoint = topic ? idPath("/tools/agenda", topic.id) : "/tools/agenda";
    function interval() {
        const start = intValue(first, "Start"), end = intValue(last, "End");
        if (start < 0 || start >= end || end > max) throw new Error("Choose an agenda interval inside the recording.");
        return {start_ms: start, end_ms: end, channel: channel.value};
    }
    const actions = row(action(topic ? "Apply topic" : "Add topic", accept(async () => {
        await api(endpoint, {...interval(), actor: context.getActor(), title: required(name, "topic title"),
            description: required(description, "topic description"), lead: speakers.value, generation: topic?.generation});
        await refresh();
        notice("Agenda topic saved.");
    }), {class: "primary"}), action("Listen to interval", accept(() => context.play(interval()))));
    if (topic) {
        actions.append(action("Remove topic", accept(async () => {
            if (!window.confirm(`Remove “${topic.title}” from the agenda?`)) return;
            await api(endpoint, {action: "remove", generation: topic.generation});
            await refresh();
            notice("Agenda topic removed.");
        }), {class: "remove"}));
    }
    return [
        element("h2", {}, topic ? "Edit agenda topic" : "New agenda topic"),
        field("Title", name), field("Description", description),
        grid(field("Start (ms)", first), field("End (ms)", last), field("Channel", channel),
            field("Lead speaker", speakers)),
        actions,
    ];
}

function makeDirectory(state, context, refresh) {
    const inspect = panel();
    function editor(person) {
        const id = input(person?.id || "", {maxlength: 48, readonly: !!person});
        const name = input(person?.name || "", {maxlength: 150});
        const role = input(person?.role || "", {maxlength: 150});
        const save = action(person ? "Update speaker" : "Add speaker", accept(async () => {
            await api("/tools/speakers", {id: required(id, "speaker ID"), name: required(name, "speaker name"),
                role: required(role, "hearing role"), generation: person?.generation || 0, actor: context.getActor()});
            await refresh();
            notice("Speaker recorded.");
        }), {class: "primary"});
        inspect.replaceChildren(element("h2", {}, person ? "Edit speaker" : "New speaker"),
            field("Unique speaker ID", id), field("Display name", name), field("Hearing role", role), save);
    }
    editor(null);
    const grid = table(["ID", "Display name", "Role", "Edited by", "Action"], state.speakers.map(person =>
        [person.id, person.name, person.role || "—", person.actor || "—", action("Edit", () => editor(person))]));
    return columns(panel(element("h2", {}, "Speaker directory"), grid,
        row(action("Add a speaker", () => editor(null)))), inspect, true);
}
