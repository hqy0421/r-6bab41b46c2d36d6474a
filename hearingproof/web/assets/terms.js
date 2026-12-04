import {
    accept, action, api, area, badge, choice, columns, details, element,
    field, grid, idPath, input, muted, notice, panel, required, row, span,
    stack, table, title,
} from "./ui.js";

export async function glossaryView(root, context) {
    let book = await api("/tools/glossary");
    const show = stack();
    const edit = panel();
    const results = stack();
    const matchFilter = choice([["", "All entries"]], "");
    const text = input("", {type: "search", placeholder: "Search preferred term"});
    const report = choice([["", "All revisions"], ["accepted", "Accepted"], ["pending", "Pending"]], "");
    async function reload() {
        book = await api("/tools/glossary");
        render();
    }
    function drawList() {
        const phrase = text.value.toLowerCase().trim();
        const items = book.terms.filter(item => `${item.preferred} ${item.variants.join(" ")}`.toLowerCase().includes(phrase));
        show.replaceChildren(...items.map(item => element("article", {class: "card stack"},
            element("strong", {}, item.preferred),
            details([["Variants", item.variants.join(", ")], ["Evidence", item.basis], ["Recorded by", item.actor]]),
            action("Edit term", () => chooseTerm(item)))));
        if (!items.length) show.replaceChildren(muted("No glossary terms match."));
    }
    function drawMatches() {
        const rows = book.matches.filter(item => (!matchFilter.value || item.term === matchFilter.value)
            && (!report.value || item.state === report.value));
        const entries = rows.map(item => [
            item.revision_id, badge(item.state), item.speaker, item.found, item.preferred,
            `${item.text_start} to ${item.text_end}`, item.basis,
            action("Listen", () => context.play(item)),
        ]);
        results.replaceChildren(muted(`${rows.length} flagged spellings in active revisions`),
            table(["Revision", "Status", "Speaker", "Heard form", "Preferred", "Text position", "Evidence", "Audio"], entries));
    }
    function render() {
        const prior = matchFilter.value;
        matchFilter.replaceChildren(element("option", {value: ""}, "All entries"),
            ...book.terms.map(item => element("option", {value: item.id}, item.preferred)));
        matchFilter.value = book.terms.some(item => item.id === prior) ? prior : "";
        drawList();
        drawMatches();
    }
    function chooseTerm(item) {
        edit.replaceChildren(...editor(item, context, async () => {
            await reload();
            chooseTerm(null);
        }));
    }
    text.addEventListener("input", drawList);
    report.addEventListener("change", drawMatches);
    matchFilter.addEventListener("change", drawMatches);
    title(root, "Hearing glossary",
        columns(panel(element("h2", {}, "Preferred spellings"), field("Find term", text),
            row(action("New entry", () => chooseTerm(null)), action("Refresh report", accept(reload))), show), edit),
        panel(element("h2", {}, "Possible variants to review"),
            grid(field("Term", matchFilter), field("Revision state", report)), results));
    render();
    chooseTerm(null);
}

function editor(item, context, reload) {
    const preferred = input(item?.preferred || "", {maxlength: 150});
    const variants = area(item?.variants.join("\n") || "", {rows: 5});
    const basis = area(item?.basis || "", {maxlength: 600});
    const endpoint = item ? idPath("/tools/glossary", item.id) : "/tools/glossary";
    const tools = row(action(item ? "Update term" : "Save term", accept(async () => {
        const value = variants.value.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
        if (!value.length) throw new Error("Enter at least one variant spelling.");
        await api(endpoint, {preferred: required(preferred, "preferred spelling"), variants: value,
            basis: required(basis, "spelling evidence"), actor: context.getActor(), generation: item?.generation});
        await reload();
        notice("Terminology saved.");
    }), {class: "primary"}));
    if (item) {
        tools.append(action("Remove term", accept(async () => {
            if (!window.confirm(`Remove “${item.preferred}” from the glossary?`)) return;
            await api(endpoint, {action: "remove", generation: item.generation});
            await reload();
            notice("Terminology entry removed.");
        }), {class: "remove"}));
    }
    return [element("h2", {}, item ? "Edit glossary entry" : "New glossary entry"),
            field("Preferred spelling", preferred), field("Variants, one per line", variants),
            field("Evidence for preferred form", basis), tools];
}
