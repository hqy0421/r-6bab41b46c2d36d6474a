"""Build printable review sheets from a single read of the editorial ledger."""

from collections import Counter
import csv
from io import StringIO

from ..audio.recording import timecode
from ..storage.ledger import RuleError, require
from .coverage import boundaries
from .editorial import is_active, open_disputes


STAGES = {"all", "pending", "accepted", "rejected", "disputed", "history"}


def worksheet(state, recording, query, revision):
    start, end = boundaries(query, recording.duration)
    scope = query.get("stage", "all")
    channel = query.get("channel")
    speaker = query.get("speaker")
    if scope not in STAGES:
        raise RuleError("Unknown worksheet stage")
    if channel and channel not in recording.channels:
        raise RuleError("Unknown worksheet channel")
    if speaker:
        require(state["speakers"], speaker, "speaker")
    rows = []
    for item in sorted(state["revisions"].values(), key=lambda row: (row["start_ms"], row["channel"], row["id"])):
        if channel and item["channel"] != channel or speaker and item["speaker"] != speaker:
            continue
        if item["start_ms"] >= end or item["end_ms"] <= start:
            continue
        obs = state["observations"][item["source_id"]]
        objections = open_disputes(state, item["id"])
        if not is_active(state, item):
            status = "history"
        elif objections:
            status = "disputed"
        else:
            status = item["status"]
        if scope != "all" and status != scope:
            continue
        rows.append({
            "id": item["id"], "start_ms": item["start_ms"], "end_ms": item["end_ms"], "status": status,
            "start": timecode(item["start_ms"]), "end": timecode(item["end_ms"]),
            "context_start_ms": max(start, item["start_ms"]), "context_end_ms": min(end, item["end_ms"]),
            "channel": item["channel"], "speaker": state["speakers"][item["speaker"]], "text": item["text"],
            "observation": obs["id"], "confidence": obs["confidence"], "reviewer": item["actor"] or "",
            "reason": item["reason"] or "", "objections": [entry["id"] for entry in objections],
        })
    counts = Counter(row["status"] for row in rows)
    return {
        "hearing": state["hearing_id"], "revision": revision, "duration_ms": recording.duration,
        "start_ms": start, "end_ms": end, "rows": rows, "stages": dict(counts),
    }


def csv_cell(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def sheet_csv(sheet):
    fields = (
        "hearing", "ledger_revision", "id", "status", "channel", "speaker", "start", "end",
        "original_start_ms", "original_end_ms", "listening_start_ms", "listening_end_ms", "text",
        "observation", "confidence", "reviewer", "reason", "open_objections",
    )
    message = StringIO(newline="")
    writer = csv.writer(message)
    writer.writerow(fields)
    for item in sheet["rows"]:
        values = (
            sheet["hearing"], sheet["revision"], item["id"], item["status"], item["channel"],
            item["speaker"], item["start"], item["end"], item["start_ms"], item["end_ms"],
            item["context_start_ms"], item["context_end_ms"], item["text"], item["observation"],
            item["confidence"], item["reviewer"], item["reason"], " ".join(item["objections"]),
        )
        writer.writerow([csv_cell(value) for value in values])
    return message.getvalue().encode("utf-8-sig")
