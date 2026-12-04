from ..storage.ledger import RuleError, allocate, require, text_field


def responsibility(body):
    return {"actor": text_field(body.get("actor"), "actor", 100),
            "reason": text_field(body.get("reason"), "reason", 400)}


def is_active(state, revision):
    return revision["id"] not in state["successors"]


def open_disputes(state, revision_id):
    return [row for row in state["disputes"].values()
            if row["revision_id"] == revision_id and row["status"] == "open"]


def read_review(state):
    return {
        "speakers": state["speakers"], "observations": list(state["observations"].values()),
        "revisions": [{**row, "active": is_active(state, row),
                       "successors": state["successors"].get(row["id"], [])}
                      for row in state["revisions"].values()],
        "run": state["run"],
    }


def active_revision(state, revision_id, statuses):
    revision = require(state["revisions"], revision_id, "revision")
    if not is_active(state, revision) or revision["status"] not in statuses:
        raise RuleError("Revision is no longer eligible for this action", 409)
    return revision


def corrected_fields(state, recording, old, body):
    span = recording.span(body.get("start_ms", old["start_ms"]),
                          body.get("end_ms", old["end_ms"]),
                          body.get("channel", old["channel"]))
    source = state["observations"][old["source_id"]]
    if not source["start_ms"] <= span["start_ms"] < span["end_ms"] <= source["end_ms"]:
        raise RuleError("A correction must remain within its source observation")
    speaker = body.get("speaker", old["speaker"])
    require(state["speakers"], speaker, "speaker")
    return {**span, "speaker": speaker,
            "text": text_field(body.get("text", old["text"]), "revision text")}


def successor(state, old, fields, status, author):
    new = {"id": allocate(state, "rev"), **fields, "parent_id": old["id"],
           "source_id": old["source_id"], "batch_id": old.get("batch_id", "batch-1"),
           "status": status, **author}
    state["revisions"][new["id"]] = new
    state["successors"].setdefault(old["id"], []).append(new["id"])
    return new


def edit(state, recording, revision_id, body):
    old = active_revision(state, revision_id, ("pending", "accepted"))
    if open_disputes(state, revision_id):
        raise RuleError("Resolve the open objection before editing this revision", 409)
    author = responsibility(body)
    action = body.get("action")
    if action == "reject":
        if old["status"] != "pending":
            raise RuleError("Only a pending draft can be rejected; file an objection to accepted text", 409)
        fields = {key: old[key] for key in ("start_ms", "end_ms", "channel", "speaker", "text")}
        return [successor(state, old, fields, "rejected", author)]
    if action == "accept":
        source = state["observations"][old["source_id"]]
        if source["overlap"] and old["status"] == "pending" and old["parent_id"] is None:
            raise RuleError("Split the overlapping draft or reject it", 409)
        fields = corrected_fields(state, recording, old, body)
        return [successor(state, old, fields, "accepted", author)]
    if action == "split":
        parts = body.get("parts")
        if not isinstance(parts, list) or not 2 <= len(parts) <= 30:
            raise RuleError("Supply between two and thirty split parts")
        required = {"start_ms", "end_ms", "channel", "speaker", "text"}
        if any(not isinstance(part, dict) or not required <= part.keys() for part in parts):
            raise RuleError("Each split part requires its own interval, channel, speaker and text")
        fields = [corrected_fields(state, recording, old, part) for part in parts]
        ordered = sorted(fields, key=lambda row: (row["channel"], row["start_ms"]))
        for left, right in zip(ordered, ordered[1:]):
            if left["channel"] == right["channel"] and left["end_ms"] > right["start_ms"]:
                raise RuleError("Split parts sharing a channel cannot overlap")
        return [successor(state, old, part, "pending", author) for part in fields]
    raise RuleError("Choose accept, reject, or split")
