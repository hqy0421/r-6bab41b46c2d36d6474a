"""Aggregate authorship of review actions without counting a split as multiple decisions."""

from collections import Counter, defaultdict

from ..storage.ledger import RuleError
from .coverage import boundaries


def activity(state, recording, query):
    start, end = boundaries(query, recording.duration)
    channel = query.get("channel")
    if channel and channel not in recording.channels:
        raise RuleError("Unknown working channel")
    counts = defaultdict(Counter)
    split_operations = set()
    active = set(state["successors"])
    for row in state["revisions"].values():
        editor = row["actor"]
        if not editor or row["start_ms"] >= end or row["end_ms"] <= start:
            continue
        if channel and row["channel"] != channel:
            continue
        current = counts[editor]
        final = row["status"]
        if final == "pending" and row["parent_id"]:
            group = (editor, row["parent_id"])
            if group not in split_operations:
                current["splits"] += 1
                split_operations.add(group)
        elif final == "accepted":
            current["accepted_revisions"] += 1
            if row["id"] not in active:
                current["active_accepted"] += 1
        elif final == "rejected":
            current["rejected_revisions"] += 1
    for objection in state["disputes"].values():
        if not objection["decision"]:
            continue
        target = state["revisions"][objection["revision_id"]]
        overlaps = target["start_ms"] < end and target["end_ms"] > start
        if overlaps and (not channel or target["channel"] == channel):
            action = objection["decision"]["action"]
            counts[objection["decision"]["actor"]][f"objections_{action}"] += 1
    keys = ("splits", "accepted_revisions", "active_accepted", "rejected_revisions",
            "objections_dismiss", "objections_uphold")
    return {"start_ms": start, "end_ms": end,
            "editors": [{"name": editor, **{key: stats[key] for key in keys}}
                        for editor, stats in sorted(counts.items(), key=lambda item: item[0].casefold())]}
