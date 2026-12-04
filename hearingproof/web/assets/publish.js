import {
    accept, action, api, badge, choice, columns, details, element, field, idPath, input,
    muted, notice, panel, query, required, row, span, stack, table, title,
} from "./ui.js";

function anchor(item) {
    return `${item.from} – ${item.to} · ${item.channel}`;
}

function line(item, play) {
    return element("article", {class: "card stack"},
        row(element("strong", {}, item.speaker.label), muted(anchor(item.anchor)),
            action("Listen", () => play(item.anchor, item.quote_id))),
        element("p", {class: "quote"}, item.text),
        element("details", {}, element("summary", {}, "Citation basis"),
            details([["Observation", item.basis.observation_id], ["Recognizer", item.basis.recognizer],
                ["Editor", item.basis.editor], ["Review reason", item.basis.editor_reason],
                ["Selected by", item.basis.selector], ["Selection reason", item.basis.selection_reason],
                ["Decisions", item.basis.decisions.map(decision => `${decision.objection_id} ${decision.action}`).join(", ")]])));
}

function editionBody(edition, context) {
    return stack(element("h2", {}, edition.title),
        ...edition.sections.map(section => stack(element("h3", {}, section.title),
            ...section.citations.map(item => line(item, context.play)))));
}

export async function editionsView(root, context) {
    const [{quotes}, {editions}, {drafts}] = await Promise.all([
        api("/tools/quotes"), api("/tools/editions"), api("/tools/edition-drafts"),
    ]);
    const tabs = row();
    const surface = stack();
    const pages = [
        ["Compose", () => createEdition(quotes, drafts, context)],
        ["Published", () => savedEditions(editions, context)],
        ["Compare", () => compare(editions, context)],
    ];
    function choose(index) {
        surface.replaceChildren(pages[index][1]());
        Array.from(tabs.children).forEach((button, position) => {
            button.setAttribute("aria-pressed", String(index === position));
            button.classList.toggle("primary", index === position);
        });
    }
    tabs.replaceChildren(...pages.map(([label], index) => action(label, () => choose(index))));
    title(root, "Editions", tabs, surface);
    choose(0);
}

function createEdition(quotes, drafts, context) {
    const workspace = stack();
    const name = input("", {maxlength: 200, placeholder: "Edition title"});
    const stored = stack();
    const draftStatus = muted("");
    let loaded;
    let availableDrafts = drafts;
    const reason = input("", {maxlength: 400});
    const plan = [{title: "", ids: []}];
    const find = input("", {type: "search", placeholder: "Find an excerpt or speaker"});
    const quoteByID = new Map(quotes.map(item => [item.id, item]));
    const showUnavailable = element("input", {type: "checkbox"});
    const choices = stack();
    const composition = stack();
    const preview = stack();
    let currentSection = 0;
    let verified;

    function openDraft(item) {
        loaded = item;
        currentSection = 0;
        const sections = item?.sections.map(section => ({title: section.title, ids: [...section.quote_ids]}));
        plan.splice(0, plan.length, ...(sections?.length ? sections : [{title: "", ids: []}]));
        name.value = item?.title ?? "";
        reason.value = "";
        clearPreview();
        renderDrafts();
        renderPlan();
        renderQuotes();
    }

    async function reloadDrafts() {
        const result = await api("/tools/edition-drafts");
        availableDrafts = result.drafts;
        renderDrafts();
    }

    function renderDrafts() {
        const records = availableDrafts.map(item => element("article", {class: "card stack"},
            row(element("strong", {}, item.title), muted(`${item.sections.length} sections · ${item.actor}`)),
            ...item.issues.map(issue => muted(`Section ${issue.section} · ${issue.quote_id} · ${issue.reason}`)),
            action("Load draft", () => openDraft(item))));
        stored.replaceChildren(...(records.length ? records : [muted("No saved edition drafts.")]));
        draftStatus.textContent = loaded ? `Editing saved draft ${loaded.id} · ${loaded.updated}` : "Unsaved draft";
    }

    async function storeDraft(asNew = false) {
        const id = loaded && !asNew ? loaded.id : undefined;
        const body = {
            title: required(name, "draft title"), actor: context.getActor(),
            sections: plan.map(section => ({title: section.title, quote_ids: [...section.ids]})),
            generation: id ? loaded.generation : undefined,
        };
        const result = await api(id ? idPath("/tools/edition-drafts", id) : "/tools/edition-drafts", body);
        loaded = result;
        await reloadDrafts();
        clearPreview();
        notice(`Edition draft ${result.id} saved.`);
    }

    async function deleteDraft() {
        if (!loaded) throw new Error("Open a saved draft to remove.");
        if (!window.confirm(`Remove draft “${loaded.title}”?`)) return;
        await api(idPath("/tools/edition-drafts", loaded.id), {action: "remove", generation: loaded.generation});
        await reloadDrafts();
        openDraft(null);
        notice("Edition draft removed.");
    }

    function clearPreview() {
        verified = undefined;
        preview.replaceChildren(muted("Preview the edition to check citation eligibility before publication."));
        save.disabled = true;
    }

    function selectSection(index) {
        currentSection = index;
        renderPlan();
        renderQuotes();
    }

    function renderQuotes() {
        const terms = find.value.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
        const available = quotes.filter(item => (showUnavailable.checked || item.status === "Available") &&
            terms.every(term => `${item.id} ${item.excerpt} ${item.speaker}`.toLocaleLowerCase().includes(term)));
        if (!available.length) choices.replaceChildren(muted("No matching quotes. Select excerpts from accepted transcript lines."));
        else choices.replaceChildren(...available.map(item => {
            const used = plan.some(section => section.ids.includes(item.id));
            return element("article", {class: "card stack"},
                row(badge(item.status), element("strong", {}, item.speaker), muted(`${item.id} · ${span(item)}`)),
                element("p", {class: "quote"}, item.excerpt),
                row(action("Listen", () => context.play(item)), action(used ? "In edition" : "Add to section", () => {
                    plan[currentSection].ids.push(item.id);
                    clearPreview();
                    renderPlan();
                    renderQuotes();
                }, {disabled: used || item.status !== "Available"})));
        }));
    }

    function reorder(list, index, direction) {
        const next = index + direction;
        if (next < 0 || next >= list.length) return;
        [list[index], list[next]] = [list[next], list[index]];
        if (list === plan && currentSection === index) currentSection = next;
        else if (list === plan && currentSection === next) currentSection = index;
        clearPreview();
        renderPlan();
    }

    function renderPlan() {
        composition.replaceChildren(...plan.map((section, index) => {
            const heading = input(section.title, {maxlength: 200});
            heading.addEventListener("input", () => {
                section.title = heading.value;
                clearPreview();
            });
            const entries = section.ids.map((id, position) => {
                const item = quoteByID.get(id);
                return element("li", {class: "stack"}, muted(item ? `${item.speaker} · ${id}` : `Missing quote ${id}`),
                    element("p", {class: "quote"}, item?.excerpt ?? ""),
                    item?.status !== "Available" ? badge(item?.status || "Missing quote") : null,
                    row(
                        action("Earlier", () => reorder(section.ids, position, -1), {disabled: position === 0}),
                        action("Later", () => reorder(section.ids, position, 1), {disabled: position === section.ids.length - 1}),
                        action("Remove excerpt", () => {
                            section.ids.splice(position, 1);
                            clearPreview();
                            renderPlan();
                            renderQuotes();
                        }, {class: "remove"}),
                    ));
            });
            return element("section", {class: "card stack", "aria-label": `Section ${index + 1}`},
                field(`Section ${index + 1} heading`, heading),
                row(action(currentSection === index ? "Adding here" : "Add excerpts here", () => selectSection(index),
                    {class: currentSection === index ? "primary" : undefined}),
                    action("Earlier section", () => reorder(plan, index, -1), {disabled: index === 0}),
                    action("Later section", () => reorder(plan, index, 1), {disabled: index === plan.length - 1}),
                    action("Remove section", () => {
                        plan.splice(index, 1);
                        if (index < currentSection) currentSection -= 1;
                        currentSection = Math.min(currentSection, plan.length - 1);
                        clearPreview();
                        renderPlan();
                        renderQuotes();
                    }, {disabled: plan.length === 1, class: "remove"})),
                element("ol", {class: "stack"}, entries));
        }));
    }

    function request() {
        return {title: required(name, "edition title"), sections: plan.map((section, index) => {
            if (!section.title.trim()) throw new Error(`Enter a title for section ${index + 1}.`);
            if (!section.ids.length) throw new Error(`Add at least one excerpt to section ${index + 1}.`);
            return {title: section.title.trim(), quote_ids: [...section.ids]};
        })};
    }

    async function check() {
        const body = request();
        const token = JSON.stringify(body);
        const result = await api("/preview", body);
        if (token !== JSON.stringify(request())) throw new Error("Composition changed. Preview the current edition.");
        verified = {token, revision: result.expected_revision};
        preview.replaceChildren(editionBody(result, context));
        save.disabled = false;
        notice("Edition preview is ready.");
    }

    const save = action("Publish edition", accept(async () => {
        const body = request();
        if (!verified || verified.token !== JSON.stringify(body)) throw new Error("Preview this edition before publication.");
        const posted = await api("/editions", {...body, actor: context.getActor(), reason: required(reason, "publication reason"),
            expected_revision: verified.revision});
        workspace.replaceChildren(panel(element("h2", {}, `Published ${posted.id}`),
            row(element("a", {href: idPath("/editions", posted.id)}, "Edition JSON"),
                element("a", {href: idPath("/editions", posted.id + ".txt")}, "Plain text")),
            action("Return to editions", accept(context.refresh)), editionBody(posted, context)));
        notice("Edition saved.");
    }), {class: "primary", disabled: true});
    name.addEventListener("input", clearPreview);
    find.addEventListener("input", renderQuotes);
    showUnavailable.addEventListener("change", renderQuotes);
    renderQuotes();
    renderPlan();
    clearPreview();
    renderDrafts();
    const library = panel(element("h2", {}, "Quote library"), field("Search quotes", find),
        element("label", {class: "row"}, showUnavailable, "Include unavailable quotes"), choices);
    const draft = panel(element("h2", {}, "Compose edition"), draftStatus, field("Edition title", name), composition,
        action("Add section", () => {
            if (plan.length < 30) {
                plan.push({title: "", ids: []});
                clearPreview();
                selectSection(plan.length - 1);
            }
        }),
        row(action("Save draft", accept(() => storeDraft())),
            action("Save a copy", accept(() => storeDraft(true))), action("Remove saved draft", accept(deleteDraft), {class: "remove"})),
        field("Publication reason", reason), row(action("Preview edition", accept(check)), save));
    const draftsArea = panel(element("h2", {}, "Saved drafts"), row(action("New edition", () => openDraft(null))), stored);
    workspace.append(draftsArea, columns(library, draft), panel(element("h2", {}, "Preview"), preview));
    return workspace;
}

function savedEditions(editions, context) {
    const read = panel(element("h2", {}, "Published text"), muted("Choose an edition."));
    const byID = new Map(editions.map(item => [item.id, item]));
    const items = [...byID.values()].reverse();
    const list = panel(element("h2", {}, "Published editions"),
        ...items.map(item => element("article", {class: "card stack"},
            element("strong", {}, item.title),
            muted(`${item.id} · ${item.sections} sections · ${item.quotes} citations · ${item.actor}`),
            action("Read edition", accept(async () => {
                const body = await api(idPath("/editions", item.id));
                read.replaceChildren(row(element("a", {href: idPath("/editions", item.id)}, "Download JSON"),
                    element("a", {href: idPath("/editions", item.id + ".txt")}, "Plain text")), editionBody(body, context));
            })))));
    if (!items.length) list.append(muted("No published editions."));
    return columns(list, read);
}

function compare(editions, context) {
    if (editions.length < 2) return panel(muted("Publish at least two editions to compare their citations."));
    const options = editions.map(item => [item.id, `${item.title} (${item.id})`]);
    const earlier = choice(options, options[options.length - 2][0]);
    const later = choice(options, options[options.length - 1][0]);
    const output = stack();
    function itemLabel(item) {
        return item ? row(muted(`${item.section}.${item.ordinal} · ${item.heading} · ${item.speaker.label}`),
            item.text, action("Listen", () => context.play(item.anchor))) : "—";
    }
    return panel(element("h2", {}, "Compare published versions"),
        row(field("Earlier", earlier), field("Later", later), action("Compare", accept(async () => {
            const result = await api(query("/tools/edition-comparison", {previous: earlier.value, current: later.value}));
            output.replaceChildren(muted(`${result.previous.quotes} earlier citations · ${result.current.quotes} later citations`),
                result.changes.length > 0 ? table(["Quote", "Change", "Earlier", "Later"], result.changes.map(change =>
                    [change.quote_id, change.change, itemLabel(change.before), itemLabel(change.after)])) :
                    muted("The two editions contain the same citations in the same positions."));
        }))), output);
}
