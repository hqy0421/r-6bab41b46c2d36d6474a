"""Search historical editorial records and trace each revision to its evidence."""

from collections import Counter

from ..storage.ledger import RuleError, require
from .coverage import boundaries
from .editorial import is_active, open_disputes


def search(state, recording, query):
    start, end = boundaries(query, recording.duration)
    channel = query.get("channel", "")
    if channel and channel not in recording.channels:
        raise RuleError("Unknown channel", 404)
    speaker = query.get("speaker", "")
    if speaker:
        require(state["speakers"], speaker, "speaker")
    scope = query.get("state", "all")
    if scope not in ("all", "pending", "accepted", "rejected", "historical", "disputed"):
        raise RuleError("Unknown revision state")
    terms = query.get("q", "").casefold().split()
    try:
        page = int(query.get("page", "1"))
        size = int(query.get("size", "50"))
    except ValueError as error:
        raise RuleError("Page number and size must be integers") from error
    if not 1 <= page <= 100_000 or not 1 <= size <= 200:
        raise RuleError("Use a positive page number and a page size from 1 to 200")

    rows = []
    for row in state["revisions"].values():
        if row["start_ms"] >= end or row["end_ms"] <= start:
            continue
        if channel and row["channel"] != channel or speaker and row["speaker"] != speaker:
            continue
        flag = "historical" if not is_active(state, row) else (
            "disputed" if open_disputes(state, row["id"]) else row["status"]
        )
        if scope != "all" and scope != flag:
            continue
        text = " ".join((row["id"], row["text"], row["channel"], state["speakers"][row["speaker"]],
                         row["actor"] or "", row["reason"] or "")).casefold()
        if all(term in text for term in terms):
            rows.append({**row, "stage": flag, "speaker_label": state["speakers"][row["speaker"]]})
    rows.sort(key=lambda row: (row["start_ms"], row["channel"], row["id"]))
    offset = (page - 1) * size
    return {"page": page, "page_size": size, "total": len(rows), "states": dict(Counter(row["stage"] for row in rows)),
            "revisions": rows[offset:offset + size]}


def audit_trail(state, ident):
    row = require(state["revisions"], ident, "revision")
    observation = require(state["observations"], row["source_id"], "observation")
    related = [item for item in state["revisions"].values() if item["source_id"] == observation["id"]]
    objections = {key: [] for key in (item["id"] for item in related)}
    for item in state["disputes"].values():
        if item["revision_id"] in objections:
            objections[item["revision_id"]].append(item)
    selections = {key: [] for key in objections}
    for entry in state["quotes"].values():
        key = entry["revision_id"]
        if key in selections:
            selections[key].append(entry["id"])
    citations = {key: [] for key in objections}
    for edition in state["editions"].values():
        for entry in edition["sections"]:
            for item in entry["citations"]:
                key = item["revision_id"]
                if key in citations:
                    citations[key].append({
                        "edition": edition["id"], "title": edition["title"],
                        "section": entry["title"], "quote": item["quote_id"],
                    })
    return {
        "selected": ident, "observation": observation,
        "history": [{
            **item, "active": is_active(state, item),
            "successors": state["successors"].get(item["id"], []),
            "objections": objections[item["id"]], "quote_ids": selections[item["id"]],
            "citations": citations[item["id"]],
        } for item in related],
    }
