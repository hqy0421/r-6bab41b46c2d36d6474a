"""Store a finite listening queue that refers only to validated source audio."""

from datetime import datetime, timezone

from ..storage.ledger import RuleError, allocate, require, text_field


def validate_items(recording, items):
    if not isinstance(items, list) or not 1 <= len(items) <= 80:
        raise RuleError("Choose between one and eighty audio ranges")
    usable = []
    for item in items:
        if not isinstance(item, dict):
            raise RuleError("Each playlist item needs an interval and title")
        span = recording.span(item.get("start_ms"), item.get("end_ms"), item.get("channel"))
        title = text_field(item.get("title"), "clip title", 140)
        usable.append({**span, "title": title})
    return usable


def list_playlists(state):
    return sorted(state.get("playlists", {}).values(), key=lambda row: (row["title"].casefold(), row["id"]))


def store(state, recording, body, ident=None):
    paths = state.setdefault("playlists", {})
    current = require(paths, ident, "playlist") if ident else None
    if current:
        version = body.get("generation")
        if type(version) is not int or version != current["generation"]:
            raise RuleError("The playlist changed. Load it again before saving.", 409)
        if body.get("action") == "remove":
            del paths[ident]
            return {"id": ident, "removed": True}
    body_title = text_field(body.get("title"), "playlist title", 140)
    owner = text_field(body.get("actor"), "actor", 100)
    items = validate_items(recording, body.get("clips"))
    ident = current["id"] if current else allocate(state, "audio-list")
    row = {
        "id": ident, "title": body_title, "actor": owner, "clips": items,
        "duration_ms": sum(item["end_ms"] - item["start_ms"] for item in items),
        "generation": current["generation"] + 1 if current else 1,
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    paths[ident] = row
    return row
