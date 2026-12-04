import {
    accept, action, api, area, badge, choice, columns, details, element,
    field, grid, idPath, input, muted, notice, panel, query, required, row,
    span, stack, table, title,
} from "./ui.js";

export async function queueView(root, context) {
    let queue = await api("/tools/assignments");
    const found = stack();
    const stats = stack();
    const edit = panel();
    const filter = choice([["", "All stages"], ...queue.stages], "");
    const editor = input("", {type: "search", placeholder: "Assigned editor"});
    const holder = panel(element("h2", {}, "Work queue"),
        grid(field("Stage", filter), field("Filter by editor", editor)),
        row(action("Filter work", accept(reload)), action("New task", () => show(null), {class: "primary"})), found);
    function show(task) {
        edit.replaceChildren(...taskForm(task, queue, context, async saved => {
            await reload();
            show(saved);
        }).filter(Boolean));
    }
    let current = 0;
    async function reload() {
        const token = ++current;
        const options = {stage: filter.value, editor: editor.value};
        const response = await api(query("/tools/assignments", options));
        if (token === current) {
            queue = response;
            render();
        }
    }
    function render() {
        stats.replaceChildren(table(["Editor", "Open or in progress"], Object.entries(queue.workload)));
        found.replaceChildren(...queue.assignments.map(task => element("article", {class: "card stack"},
            row(element("strong", {}, task.kind), badge(task.stage),
                task.overdue ? badge("Overdue") : null,
                task.current_revision ? null : badge("Revision superseded")),
            details([["Editor", task.editor], ["Due", task.due || "Unscheduled"],
                ["Revision", task.revision_id], ["Audio", span(task.audio)]]),
            element("p", {}, task.details),
            row(action("Edit task", () => show(task)), action("Listen to assigned revision", () => context.play(task.audio))))));
        if (!queue.assignments.length) found.replaceChildren(muted("No matching assignments."));
    }
    filter.addEventListener("change", accept(reload));
    title(root, "Editorial queue", columns(holder, edit, true),
        panel(element("h2", {}, "Open work by editor"), stats));
    render();
    show(null);
}

function taskForm(task, queue, context, onSave) {
    const options = queue.eligible.map(item => [item.id, `${item.id} · ${item.speaker} · ${item.text.slice(0, 55)}`]);
    if (task && !options.some(item => item[0] === task.revision_id)) {
        options.unshift([task.revision_id, `${task.revision_id} · superseded`]);
    }
    const selected = choice([["", "Select a revision"], ...options], task?.revision_id || "");
    const editor = input(task?.editor || "", {maxlength: 100});
    const kind = choice(queue.kinds, task?.kind || queue.kinds[0]);
    const stage = choice(queue.stages, task?.stage || queue.stages[0]);
    const due = input(task?.due || "", {type: "date"});
    const notes = area(task?.details || "", {maxlength: 600});
    const endpoint = task ? idPath("/tools/assignments", task.id) : "/tools/assignments";
    const submit = action(task ? "Update assignment" : "Assign task", accept(async () => {
        if (!selected.value) throw new Error("Choose a transcript revision for this task.");
        const record = await api(endpoint, {revision_id: selected.value, editor: required(editor, "assigned editor"),
            kind: kind.value, stage: stage.value, due: due.value, details: required(notes, "task details"),
            actor: context.getActor(), generation: task?.generation});
        await onSave(record);
        notice(`Assignment ${record.id} saved.`);
    }), {class: "primary"});
    return [
        element("h2", {}, task ? "Edit assignment" : "New assignment"),
        task ? muted(`Saved by ${task.assigned_by} at ${task.updated}`) : null,
        field("Transcript revision", selected), grid(field("Editor", editor), field("Task", kind),
            field("Stage", stage), field("Due date", due)),
        field("What needs checking", notes), row(submit),
    ];
}
