import {
    accept, action, api, badge, choice, details, element, field, grid, input,
    muted, notice, panel, query, required, row, span, stack, title,
} from "./ui.js";

const KIND_LABELS = {
    speaker: "Speaker changed",
    segmentation: "Segmentation changed",
    channel: "Channel changed",
    text: "Wording differs",
};

function kindBadge(kind) {
    return element("span", {class: `badge kind kind-${kind}`}, KIND_LABELS[kind] || kind);
}

export function focusRevision(revisionId) {
    try {
        sessionStorage.setItem("hp:focus-revision", revisionId);
    } catch {
        // Private browser modes can disable session storage.
    }
    window.location.hash = "review";
}

function sideCard(heading, side, context, tone) {
    const play = action("Listen to this side", () =>
        context.play(side, `${heading} · ${side.speaker_label} · ${span(side)}`));
    const review = action("Open in Review", () => focusRevision(side.revision_id));
    const stateBadges = [
        badge(side.status || "observation"),
        side.active === false ? badge("superseded") : null,
    ];
    return element("div", {class: `diff-side ${tone}`},
        row(element("strong", {}, heading), ...stateBadges),
        row(element("strong", {class: "diff-speaker"}, side.speaker_label), muted(span(side))),
        element("p", {class: "quote"}, side.text || ""),
        details([
            ["Revision", side.revision_id],
            ["Source observation", side.source_observation_id || "—"],
            ["Batch", side.batch_id || "—"],
            ["Reviewed by", side.actor || "Recognition"],
            ["Review note", side.reason || "—"],
        ]),
        row(play, review),
    );
}

function diffCard(item, context, onReviewed) {
    const card = element("article", {class: "card stack diff-card", "data-diff-id": item.id});
    card.append(row(
        badge(item.status === "open" ? "Pending check" : "Reviewed"),
        element("strong", {}, item.id),
        ...item.kinds.map(kindBadge),
        muted(`${item.batch_id} · ${item.overlap_ms} ms of overlapping audio`),
    ));
    card.append(element("div", {class: "diff-compare"},
        sideCard("Old verified line", item.baseline, context, "diff-old"),
        element("div", {class: "diff-vs", "aria-hidden": "true"}, "vs"),
        sideCard("New candidate", item.candidate, context, "diff-new"),
    ));
    if (item.resolution) {
        const resolution = item.resolution;
        card.append(element("div", {class: "diff-decision"},
            row(badge(resolution.action === "keep_baseline" ? "Kept old line" : "Took new candidate"),
                muted(`${resolution.actor} — ${resolution.reason}`))));
        return card;
    }
    const reason = input("", {maxlength: 400, placeholder: "What did you hear? Record the basis for this comparison."});
    const resolve = (actionName, label, primary) => action(label, accept(async () => {
        await api(`/review/diffs/${encodeURIComponent(item.id)}/resolve`, {
            action: actionName, actor: context.getActor(), reason: required(reason, "Listening note"),
        });
        notice(`${item.id} recorded as reviewed.`);
        onReviewed();
    }), {class: primary ? "primary" : ""});
    card.append(stack(
        field("Listening note and decision", reason, true),
        row(resolve("keep_baseline", "Keep old verified line"),
            resolve("take_new", "Take new candidate to Review", true)),
        muted("The decision records the comparison. Accept, correct or reject the candidate itself on the Review page; the old line and its evidence are never rewritten."),
    ));
    return card;
}

function batchDetail(detail, speakers, context) {
    const batch = detail.batch;
    const observations = new Map(detail.observations.map(item => [item.id, item]));
    const nodes = [
        row(element("h3", {}, `Batch ${batch.id} candidates`), badge(batch.status)),
        muted(`${batch.recognizer} · ${detail.observations.length} observations · ${detail.revisions.length} reviewable drafts`),
    ];
    for (const revision of detail.revisions) {
        const source = observations.get(revision.source_id);
        nodes.push(element("article", {class: "card stack batch-candidate"},
            row(badge(revision.active ? revision.status : "historical"),
                element("strong", {}, speakers[revision.speaker] || revision.speaker),
                muted(span(revision))),
            element("p", {class: "quote"}, revision.text),
            row(
                action("Listen", () => context.play(revision, `${batch.id} · ${revision.text}`)),
                action("Listen to source observation", () => source && context.play(source)),
                action("Open in Review", () => focusRevision(revision.id)),
            ),
        ));
    }
    const withheld = batch.withheld.map(id => observations.get(id)).filter(Boolean);
    if (withheld.length) {
        nodes.push(element("h4", {}, "Withheld raw evidence"));
        for (const observation of withheld) {
            nodes.push(element("article", {class: "card stack batch-candidate withheld"},
                row(badge("withheld"), element("strong", {}, speakers[observation.speaker] || observation.speaker),
                    muted(span(observation))),
                element("p", {class: "quote"}, observation.text),
                details([["Observation", observation.id], ["Confidence", String(observation.confidence)],
                    ["Flags", observation.flags.join(", ")]]),
                action("Listen", () => context.play(observation)),
            ));
        }
    }
    return stack(...nodes);
}

export async function batchesView(root, context) {
    const [overview, sourcesResponse, review] = await Promise.all([
        api("/recognize/batches"), api("/recognize/sources"), api("/review"),
    ]);
    const speakers = review.speakers;
    let diffStatus = "open";
    let diffBatch = "";
    let selectedBatch = overview.current_batch || (overview.batches.at(-1)?.id ?? null);

    const diffList = stack();
    const diffCounts = muted("");
    const batchList = stack();
    const browser = panel(muted("Select “Browse candidates” on a batch to inspect its candidates and listening evidence."));

    const statusSelect = choice([["open", "Open differences"], ["resolved", "Reviewed"], ["all", "All differences"]], "open");
    const batchSelect = choice([["", "Every batch"], ...overview.batches.map(batch => [batch.id, batch.id])], "");

    async function loadDiffs() {
        const data = await api(query("/review/diffs", {status: diffStatus, batch: diffBatch}));
        diffCounts.textContent = `${data.counts.open} open · ${data.counts.resolved} reviewed · ${data.counts.total} total`;
        diffList.replaceChildren(...data.diffs.map(item => diffCard(item, context, loadDiffs)));
        if (!data.diffs.length) {
            diffList.replaceChildren(muted(diffStatus === "open"
                ? "No open differences. New collisions from a finished batch will appear here."
                : "No differences match this filter."));
        }
    }

    async function showBatch(batchId) {
        selectedBatch = batchId;
        const detail = await api(`/recognize/batches/${encodeURIComponent(batchId)}`);
        browser.replaceChildren(batchDetail(detail, speakers, context));
    }

    async function runBatch(batchId) {
        try {
            const result = await api(`/recognize/batches/${encodeURIComponent(batchId)}/run`, {});
            notice(`Batch ${result.batch.id} is ready: ${result.diffs.length} differences to check, ` +
                `${result.uncovered_drafts.length} uncovered candidates ready for new review.`);
            context.refresh();
        } catch (error) {
            notice(error.message, true);
        }
    }

    function renderBatches() {
        batchList.replaceChildren(...overview.batches.slice().reverse().map(batch => {
            const browse = action("Browse candidates", accept(() => showBatch(batch.id)));
            const differences = action("Show differences", accept(async () => {
                diffBatch = batch.id;
                batchSelect.value = batch.id;
                diffStatus = "all";
                statusSelect.value = "all";
                await loadDiffs();
                document.getElementById("diff-queue")?.scrollIntoView({behavior: "smooth", block: "start"});
            }));
            const run = batch.status === "pending"
                ? action("Run recognition now", accept(() => runBatch(batch.id)), {class: "primary"})
                : null;
            return element("article", {class: "card stack batch-card", "data-batch-id": batch.id},
                row(element("strong", {}, batch.id), badge(batch.status), muted(batch.recognizer)),
                muted(`${batch.observations.length} observations · ${batch.drafts.length} candidates · ` +
                    `${batch.withheld.length} withheld · ${batch.diff_ids.length} differences`),
                batch.actor ? muted(`Started by ${batch.actor}${batch.reason ? ` — ${batch.reason}` : ""}`) : null,
                row(browse, run, differences),
            );
        }));
    }

    const sourceSelect = choice(
        sourcesResponse.sources.map(source => [source.key, `${source.key} · ${source.recognizer}`]),
        sourcesResponse.sources.some(source => source.key === "v2") ? "v2" : "default");
    const changeNote = input("", {maxlength: 400, placeholder: "e.g. Adjusted speaker model and re-segmented the overlap."});

    const startPending = action("Start new batch (pending)", accept(async () => {
        const created = await api("/recognize/batches", {
            source: sourceSelect.value, actor: context.getActor(), reason: required(changeNote, "change note"),
        });
        notice(`Batch ${created.id} is pending with no results yet. The previous batch remains available.`);
        context.refresh();
    }), {class: "primary"});
    const startAndRun = action("Start and run now", accept(async () => {
        const result = await api("/recognize/batches", {
            source: sourceSelect.value, actor: context.getActor(),
            reason: required(changeNote, "change note"), run: true,
        });
        notice(`Batch ${result.batch.id} loaded: ${result.diffs.length} differences to check.`);
        context.refresh();
    }));

    const startPanel = panel(
        element("h2", {}, "Replace local recognition"),
        muted("Start a new recognition batch for the same checked-in recording. A pending batch changes nothing in Review: every earlier candidate and its listening evidence stay queryable. Run the batch when its results are ready to compare speakers and segmentation against the already-verified old draft."),
        grid(field("Recognition source", sourceSelect), field("Change note", changeNote, true)),
        row(startPending, startAndRun),
    );

    statusSelect.addEventListener("change", () => { diffStatus = statusSelect.value; loadDiffs(); });
    batchSelect.addEventListener("change", () => { diffBatch = batchSelect.value; loadDiffs(); });

    const diffPanel = panel(
        element("h2", {id: "diff-queue-heading"}, "Differences to check"),
        muted("Each card compares a new candidate with the current old line on the same recording and overlapping audio. Speaker or segmentation clashes are queued here; regions no old line covers stay as ordinary pending candidates in Review."),
        grid(field("Queue filter", statusSelect), field("Batch filter", batchSelect)),
        diffCounts,
        element("div", {id: "diff-queue"}, diffList),
    );
    const batchPanel = panel(
        element("h2", {}, "Recognition batches"),
        batchList,
        element("h3", {}, "Batch evidence browser"),
        browser,
    );

    title(root, "Recognition batches", startPanel,
        element("div", {class: "columns wide"}, diffPanel, batchPanel));

    renderBatches();
    await loadDiffs();
    if (selectedBatch) await showBatch(selectedBatch);
}
