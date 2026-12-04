"""Keep labelled listening points for an editor working across sessions."""

from datetime import datetime, timezone

from .ledger import RuleError, allocate, require, text_field


KINDS = ("Listen again", "Check name", "Check time", "Handled")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def notebook(state):
    return state.get("notebook", {})


def list_entries(state, query):
    kind, channel = query.get("kind"), query.get("channel")
    text = query.get("q", "").casefold().split()
    result = []
    for entry in notebook(state).values():
        if kind and entry["kind"] != kind or channel and entry["channel"] != channel:
            continue
        combined = " ".join((entry["title"], entry["note"], entry["actor"], entry["channel"])).casefold()
        if all(word in combined for word in text):
            result.append(entry)
    return sorted(result, key=lambda row: (row["channel"], row["start_ms"], row["id"]))


def entry_fields(recording, body):
    author = text_field(body.get("actor"), "actor", 100)
    name = text_field(body.get("title"), "title", 120)
    note = text_field(body.get("note"), "note", 1200)
    kind = body.get("kind")
    if kind not in KINDS:
        raise RuleError("Choose a listening note category")
    span = recording.span(body.get("start_ms"), body.get("end_ms"), body.get("channel"))
    return {**span, "actor": author, "title": name, "note": note, "kind": kind}


def add_entry(state, recording, body):
    fields = entry_fields(recording, body)
    entries = state.setdefault("notebook", {})
    if len(entries) >= 3000:
        raise RuleError("Remove handled entries before adding another note", 409)
    stamp = now()
    ident = allocate(state, "listen")
    result = {"id": ident, "created": stamp, "updated": stamp, "generation": 1, **fields}
    entries[ident] = result
    return result


def change_entry(state, recording, ident, body):
    row = require(notebook(state), ident, "listening note")
    generation = body.get("generation")
    if type(generation) is not int or generation != row["generation"]:
        raise RuleError("The note changed in another tab. Reload it before applying.", 409)
    action = body.get("action")
    if action == "remove":
        del state["notebook"][ident]
        return {"id": ident, "removed": True}
    if action != "edit":
        raise RuleError("Choose edit or remove")
    fields = entry_fields(recording, body)
    updated = {**row, **fields, "updated": now(), "generation": generation + 1}
    state["notebook"][ident] = updated
    return updated
