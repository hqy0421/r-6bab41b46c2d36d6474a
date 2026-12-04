"""Report observed, pending and accepted coverage without conflating channels."""

from collections import Counter

from ..storage.ledger import RuleError
from .editorial import is_active, open_disputes


def boundaries(query, total):
    try:
        start, end = int(query.get("start_ms", 0)), int(query.get("end_ms", total))
    except ValueError as error:
        raise RuleError("Use integer millisecond boundaries") from error
    if not 0 <= start < end <= total:
        raise RuleError("Use a non-empty interval within the recording")
    return start, end


def merge_spans(rows, start, end):
    spans = sorted((max(row["start_ms"], start), min(row["end_ms"], end)) for row in rows
                   if row["start_ms"] < end and row["end_ms"] > start)
    merged = []
    for left, right in spans:
        if merged and left <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], right))
        else:
            merged.append((left, right))
    return merged


def gaps(spans, start, end):
    missing = []
    current = start
    for left, right in spans:
        if left > current:
            missing.append((current, left))
        current = right
    if current < end:
        missing.append((current, end))
    return missing


def coverage(recording, state, query):
    start, end = boundaries(query, recording.duration)
    obs = list(state["observations"].values())
    active = [row for row in state["revisions"].values() if is_active(state, row)]
    channels = []
    speakers = Counter()
    for channel in recording.channels:
        data = {}
        for category, rows in (
            ("observed", obs),
            ("pending", (row for row in active if row["status"] == "pending")),
            ("accepted", (row for row in active if row["status"] == "accepted"
                          and not open_disputes(state, row["id"]))),
            ("disputed", (row for row in active if open_disputes(state, row["id"]))),
        ):
            relevant = [row for row in rows if row["channel"] == channel
                        and row["start_ms"] < end and row["end_ms"] > start]
            spans = merge_spans(relevant, start, end)
            data[category] = {
                "items": len(relevant),
                "covered_ms": sum(right - left for left, right in spans),
                "spans": spans,
            }
            if category == "accepted":
                for row in relevant:
                    speakers[row["speaker"]] += min(end, row["end_ms"]) - max(start, row["start_ms"])
        data["observation_gaps"] = gaps(data["observed"]["spans"], start, end)
        channels.append({"channel": channel, **data})
    return {"start_ms": start, "end_ms": end, "channels": channels,
            "credited_time": [{"id": key, "name": state["speakers"][key], "ms": ms} for key, ms in
                              sorted(speakers.items(), key=lambda item: (-item[1], item[0]))]}
