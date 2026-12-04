export function element(tag, attributes = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attributes)) {
        if (value == null || value === false) continue;
        if (key === "class") node.className = value;
        else if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2), value);
        else if (value === true) node.setAttribute(key, "");
        else node.setAttribute(key, String(value));
    }
    node.append(...children.flat().filter(value => value != null).map(value =>
        value instanceof Node ? value : document.createTextNode(String(value))));
    return node;
}

export const stack = (...children) => element("div", {class: "stack"}, ...children);
export const panel = (...children) => element("section", {class: "panel stack"}, ...children);
export const card = (...children) => element("article", {class: "card stack"}, ...children);
export const row = (...children) => element("div", {class: "row"}, ...children);
export const muted = value => element("p", {class: "muted"}, value);
export const badge = value => element("span", {class: "badge"}, value);

export function columns(left, right, wide = false) {
    return element("div", {class: wide ? "columns wide" : "columns"}, left, right);
}

export function grid(...labels) {
    return element("div", {class: "form-grid"}, ...labels);
}

export function field(label, node, full = false) {
    return element("label", {class: full ? "field full" : "field"}, element("span", {}, label), node);
}

export function input(value = "", attributes = {}) {
    return element("input", {value, ...attributes});
}

export function area(value = "", attributes = {}) {
    return element("textarea", {rows: 3, ...attributes}, value);
}

export function choice(choices, value = "", attributes = {}) {
    const select = element("select", attributes,
        choices.map(item => {
            const [id, label] = Array.isArray(item) ? item : [item, item];
            return element("option", {value: id}, label);
        }));
    select.value = value;
    return select;
}

export function action(title, handler, attributes = {}) {
    return element("button", {type: "button", onclick: handler, ...attributes}, title);
}

export function notice(text, isError = false) {
    const node = document.getElementById("notice");
    node.classList.toggle("error", isError);
    node.textContent = text || "";
}

export function accept(handler) {
    return async event => {
        event.preventDefault();
        const button = event.currentTarget;
        button.disabled = true;
        notice("");
        try {
            await handler();
        } catch (error) {
            notice(error.message, true);
        } finally {
            button.disabled = false;
        }
    };
}

export async function api(endpoint, body) {
    const options = {cache: "no-store", headers: {Accept: "application/json"}};
    if (body !== undefined) {
        options.method = "POST";
        options.headers["Content-Type"] = "application/json";
        options.body = JSON.stringify(body);
    }
    const response = await fetch(endpoint, options);
    const type = response.headers.get("Content-Type") ?? "";
    if (!type.startsWith("application/json")) {
        const message = response.ok ? "The hearing service returned an unexpected document."
            : `The hearing service returned HTTP ${response.status}.`;
        throw new Error(message);
    }
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `Request failed (${response.status}).`);
    return data;
}

export function query(path, fields) {
    const values = new URLSearchParams();
    for (const [key, value] of Object.entries(fields)) {
        if (value !== "" && value !== undefined && value !== null) values.set(key, String(value));
    }
    const rendered = values.toString();
    return rendered ? `${path}?${rendered}` : path;
}

export function idPath(prefix, identifier) {
    return `${prefix}/${encodeURIComponent(identifier)}`;
}

export function intValue(node, label) {
    const value = Number(node.value);
    if (!node.value.trim() || !Number.isSafeInteger(value)) throw new Error(`${label} must be a whole number.`);
    return value;
}

export function required(node, label) {
    const value = node.value.trim();
    if (!value) throw new Error(`Enter ${label}.`);
    return value;
}

export function clock(ms) {
    const hours = Math.floor(ms / 3600000);
    const minutes = Math.floor(ms / 60000) % 60;
    const seconds = Math.floor(ms / 1000) % 60;
    const whole = [hours, minutes, seconds].map(value => String(value).padStart(2, "0")).join(":");
    return `${whole}.${String(ms % 1000).padStart(3, "0")}`;
}

export function span(record) {
    return `${clock(record.start_ms)} – ${clock(record.end_ms)} · ${record.channel}`;
}

export function details(records) {
    return element("dl", {}, records.flatMap(([label, value]) =>
        [element("dt", {}, label), element("dd", {}, value ?? "")]));
}

export function table(headings, entries) {
    return element("div", {class: "table-wrap"}, element("table", {},
        element("thead", {}, element("tr", {}, headings.map(value => element("th", {scope: "col"}, value)))),
        element("tbody", {}, entries.map(entry => element("tr", {}, entry.map(value => element("td", {}, value)))))
    ));
}

export function title(root, label, ...children) {
    root.replaceChildren(element("h1", {id: "heading"}, label), ...children);
}
