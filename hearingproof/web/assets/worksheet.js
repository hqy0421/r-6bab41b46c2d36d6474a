import {
    accept, action, api, badge, choice, clock, details, element, field, grid, input,
    intValue, muted, panel, query, row, stack, table, title,
} from "./ui.js";

const stageLabels = [
    ["all", "All stages"], ["pending", "Pending"], ["accepted", "Accepted"],
    ["rejected", "Rejected"], ["disputed", "Disputed"], ["history", "History"],
];

function worksheetHead(result) {
    return stack(element("h2", {}, "Internal review worksheet"),
        muted(`Ledger revision ${result.revision} · ${clock(result.start_ms)} through ${clock(result.end_ms)}`),
        row(...Object.entries(result.stages).map(([key, count]) => badge(`${key} · ${count}`))));
}

function listen(context, record) {
    context.play({start_ms: record.context_start_ms, end_ms: record.context_end_ms, channel: record.channel},
        `${record.id} · ${record.speaker}`);
}

function detailPane(record, context) {
    const audio = row(action("Listen in the selected range", () => listen(context, record)),
        action("Listen to the full revision", () => context.play(record, record.id)));
    return element("article", {class: "card stack"}, row(element("strong", {}, record.id), badge(record.status)),
        details([["Speaker", record.speaker], ["Original range", `${record.start} through ${record.end}`],
            ["Channel", record.channel], ["Observation", record.observation],
            ["Confidence", record.confidence], ["Reviewer", record.reviewer || "—"],
            ["Reason", record.reason || "—"], ["Open objections", record.objections.join(", ") || "None"]]),
        element("p", {class: "quote"}, record.text), audio);
}

export async function worksheetView(root, context) {
    const review = await api("/review");
    const duration = context.recording.duration_ms;
    const first = input("0", {type: "number", min: 0, max: duration - 1});
    const last = input(String(duration), {type: "number", min: 1, max: duration});
    const channel = choice([["", "All channels"], ...context.recording.channels], "");
    const speaker = choice([["", "All speakers"], ...Object.entries(review.speakers)], "");
    const selected = choice(stageLabels, "all");
    const mode = choice([["table", "Table"], ["detail", "Reading copy"]], "table");
    const report = stack(), body = stack(), commands = row();
    let loaded;
    let version = 0;

    async function generate() {
        const sequence = ++version;
        const options = {start_ms: intValue(first, "Start"), end_ms: intValue(last, "End"),
            channel: channel.value, speaker: speaker.value, stage: selected.value};
        const result = await api(query("/tools/worksheet", options));
        if (version !== sequence) return;
        loaded = result;
        const exportPath = query("/tools/worksheet.csv", {...options, expected_revision: result.revision});
        report.replaceChildren(worksheetHead(result));
        commands.replaceChildren(element("a", {href: exportPath, download: "review-worksheet.csv"}, "Download worksheet CSV"),
            action("Print worksheet", () => window.print()));
        render();
    }

    function render() {
        if (!loaded) return;
        if (!loaded.rows.length) {
            body.replaceChildren(muted("No revisions match these filters."));
            return;
        }
        if (mode.value === "detail") {
            body.replaceChildren(...loaded.rows.map(record => detailPane(record, context)));
            return;
        }
        const headers = ["Revision", "Status", "Range", "Speaker", "Transcript", "Review", "Audio"];
        const values = loaded.rows.map(record => [record.id, badge(record.status), `${record.start} – ${record.end} · ${record.channel}`,
            record.speaker, element("p", {class: "quote"}, record.text),
            details([["Reviewer", record.reviewer || "—"], ["Reason", record.reason || "—"]]),
            action("Listen", () => listen(context, record))]);
        body.replaceChildren(table(headers, values));
    }

    function invalidate() {
        if (loaded) commands.replaceChildren(muted("Generate the worksheet again to export these filters."));
    }

    for (const box of [first, last, channel, speaker, selected]) box.addEventListener("input", invalidate);
    mode.addEventListener("change", render);
    title(root, "Worksheet", element("div", {class: "print-hidden"}, panel(
        grid(field("Start (ms)", first), field("End (ms)", last), field("Channel", channel),
            field("Speaker", speaker), field("Stage", selected), field("View style", mode)),
        row(action("Generate worksheet", accept(generate), {class: "primary"}), commands))),
        panel(report, body));
    await generate();
}
