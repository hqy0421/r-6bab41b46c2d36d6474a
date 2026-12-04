from copy import deepcopy

from ..review import editorial
from ..storage.ledger import RuleError, allocate, require, text_field
from ..audio.recording import timecode


def selectable(state, revision_id):
    row = editorial.active_revision(state, revision_id, ("accepted",))
    if editorial.open_disputes(state, row["id"]):
        raise RuleError("Open objection blocks this revision from publication", 409)
    return row


def quote(state, body):
    row = selectable(state, body.get("revision_id"))
    start = body.get("start", 0)
    end = body.get("end", len(row["text"]))
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(row["text"]):
        raise RuleError("Quote needs a non-empty character range in the accepted text")
    excerpt = row["text"][start:end]
    if not excerpt.strip():
        raise RuleError("Quote excerpt cannot be blank")
    entry = {"id": allocate(state, "quote"), "revision_id": row["id"], "start": start,
             "end": end, "excerpt": excerpt, **editorial.responsibility(body)}
    state["quotes"][entry["id"]] = entry
    # Freeze the evidence chain exactly as it stood when the excerpt was
    # selected after listening.  Later recognition batches never rewrite the
    # historical observation or revision this quote points at.
    entry["evidence"] = quote_evidence(state, entry["id"])
    return entry


def quote_evidence(state, quote_id):
    quote_row = require(state["quotes"], quote_id, "quote")
    row = selectable(state, quote_row["revision_id"])
    source = state["observations"][row["source_id"]]
    decisions = [{"objection_id": item["id"], "action": item["decision"]["action"],
                  "actor": item["decision"]["actor"], "reason": item["decision"]["reason"]}
                 for item in state["disputes"].values() if item["decision"] and
                 (item["revision_id"] == row["id"] or item["decision"]["replacement_id"] == row["id"])]
    return {
        "quote_id": quote_id, "revision_id": row["id"], "text": quote_row["excerpt"],
        "text_span": [quote_row["start"], quote_row["end"]],
        "speaker": {"id": row["speaker"], "label": state["speakers"][row["speaker"]]},
        "anchor": {"recording_sha256": source["recording_sha256"], "channel": row["channel"],
                   "start_ms": row["start_ms"], "end_ms": row["end_ms"],
                   "from": timecode(row["start_ms"]), "to": timecode(row["end_ms"])},
        "basis": {"observation_id": source["id"], "recognizer": source["recognizer"],
                  "observation_batch_id": source.get("batch_id"),
                  "revision_batch_id": row.get("batch_id", source.get("batch_id")),
                  "editor": row["actor"], "editor_reason": row["reason"],
                  "selector": quote_row["actor"], "selection_reason": quote_row["reason"],
                  "decisions": decisions},
    }


def preview(state, body):
    sections = body.get("sections")
    if not isinstance(sections, list) or not 1 <= len(sections) <= 30:
        raise RuleError("Choose between one and thirty publication sections")
    seen = set()
    entries = []
    for section in sections:
        if not isinstance(section, dict):
            raise RuleError("Supply a title and citation list for each section")
        title = text_field(section.get("title"), "section title", 200)
        ids = section.get("quote_ids")
        if not isinstance(ids, list) or not 1 <= len(ids) <= 100:
            raise RuleError("Choose between one and one hundred citations for each section")
        citations = []
        for ident in ids:
            item = quote_evidence(state, ident)
            if ident in seen:
                raise RuleError("A citation can be placed only once in an edition")
            seen.add(ident)
            citations.append(item)
        entries.append({"title": title, "citations": citations})
    return {"title": text_field(body.get("title"), "edition title", 200), "sections": entries}


def publish(state, revision, body):
    if "expected_revision" in body and (type(body["expected_revision"]) is not int
                                        or body["expected_revision"] != revision):
        raise RuleError("Hearing changed after preview; create a new preview", 409)
    result = preview(state, body)
    edition = {"id": allocate(state, "edition"), "hearing_id": state["hearing_id"],
               "source_revision": revision, **result, **editorial.responsibility(body)}
    state["editions"][edition["id"]] = deepcopy(edition)
    return edition


def edition_text(edition):
    lines = [edition["title"]]
    for section in edition["sections"]:
        lines.extend(("", section["title"]))
        for item in section["citations"]:
            anchor = item["anchor"]
            speaker = item["speaker"]["label"]
            lines.append(f"{speaker} [{anchor['from']}–{anchor['to']}, {anchor['channel']}]: {item['text']}")
    return "\n".join(lines) + "\n"
