import {action, api, element, notice, title} from "./ui.js";
import {listenView, player} from "./listen.js";
import {reviewView, objectionsView} from "./editor.js";
import {batchesView} from "./batches.js";
import {editionsView} from "./publish.js";
import {activityView, auditView, coverageView, notebookView} from "./reports.js";
import {planningView} from "./planning.js";
import {queueView} from "./queue.js";
import {glossaryView} from "./terms.js";
import {playlistView} from "./playlist.js";
import {worksheetView} from "./worksheet.js";

const pages = new Map([
    ["review", ["Review", reviewView]],
    ["diffs", ["Batch diffs", batchesView]],
    ["listen", ["Listen", listenView]],
    ["planning", ["Session plan", planningView]],
    ["queue", ["Queue", queueView]],
    ["glossary", ["Glossary", glossaryView]],
    ["notebook", ["Notebook", notebookView]],
    ["playlists", ["Playlists", playlistView]],
    ["objections", ["Objections", objectionsView]],
    ["editions", ["Editions", editionsView]],
    ["trail", ["Evidence search", auditView]],
    ["coverage", ["Coverage", coverageView]],
    ["worksheet", ["Worksheet", worksheetView]],
    ["activity", ["Activity", activityView]],
]);

const root = document.getElementById("page");
const nav = document.getElementById("views");
const actor = document.getElementById("editor-name");
let selection = 0;
let recording;

try {
    actor.value = sessionStorage.getItem("editor-name") || "";
    actor.addEventListener("change", () => sessionStorage.setItem("editor-name", actor.value.trim()));
} catch {
    // Private browser modes can disable local session storage.
}

function show(label, name) {
    return action(label, () => {
        if (window.location.hash === `#${name}`) render();
        else window.location.hash = name;
    }, {"aria-current": name === currentName() ? "page" : undefined});
}

function currentName() {
    const name = window.location.hash.slice(1);
    return pages.has(name) ? name : "review";
}

const audio = player(document.getElementById("player"));

async function render() {
    const name = currentName();
    const version = ++selection;
    const [label, view] = pages.get(name);
    nav.replaceChildren(...Array.from(pages, ([key, [heading]]) => show(heading, key)));
    notice("");
    title(root, label, element("p", {class: "muted"}, "Loading…"));
    try {
        if (!recording) recording = await api("/recording");
        const stage = element("div", {class: "stack"});
        await view(stage, {
            recording,
            play: audio.open,
            pause: audio.pause,
            getActor() {
                const value = actor.value.trim();
                if (!value) {
                    actor.focus();
                    throw new Error("Enter your editor name at the top of the workbench.");
                }
                return value;
            },
            refresh() {
                if (selection === version) return render();
            },
        });
        if (selection === version) root.replaceChildren(...stage.childNodes);
    } catch (error) {
        if (selection === version) {
            title(root, label, action("Reload", render));
            notice(error.message, true);
        }
    }
}

window.addEventListener("hashchange", render);
render();
