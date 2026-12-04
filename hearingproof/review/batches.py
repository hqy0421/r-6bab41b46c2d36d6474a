"""Versioned recognition batches and collision review between batches.

A recognition batch is one recognition outcome for the checked-in recording.
The first batch keeps the historical unscoped ids (``obs-1``, ``draft-1``,
...); every later batch is namespaced (``obs-b2-1``, ``draft-b2-1``) so the
observations, drafts, revisions, quotes and editions produced by earlier
sentence-by-sentence review are never overwritten.

A batch starts in the ``pending`` state, before its adapter has produced
results.  Until it is run, the previous batch stays the current batch and its
candidates and evidence remain readable through ``/review`` and
``GET /recognize/batches/{id}``.  Running a pending batch ingests its
observations and drafts and compares the new candidates with the active
editorial lines inherited from earlier batches.  Pairs that collide on the
same channel and audio interval but differ in speaker, channel, segmentation
or wording become open difference items for the editor to check.
"""

from ..storage.ledger import RuleError, allocate, require, text_field
from .editorial import is_active, responsibility

PENDING = "pending"
COMPLETE = "complete"
FAILED = "failed"

DIFF_OPEN = "open"
DIFF_RESOLVED = "resolved"

KIND_SPEAKER = "speaker"
KIND_CHANNEL = "channel"
KIND_SEGMENTATION = "segmentation"
KIND_TEXT = "text"

RESOLVE_KEEP_OLD = "keep_baseline"
RESOLVE_TAKE_NEW = "take_new"


def optional_text(value, label, limit=400):
    if value is None:
        return None
    return text_field(value, label, limit)


def migrate_state(state):
    """Add batch era keys to a ledger document written by the baseline app."""
    state.setdefault("batches", {})
    state.setdefault("diff_items", {})
    state.setdefault("batch_serial", 0)
    state.setdefault("current_batch", None)
    run = state.get("run")
    if run and not state["batches"]:
        state["batch_serial"] = max(state["batch_serial"], 1)
        state["batches"]["batch-1"] = {
            "id": "batch-1", "seq": 1, "source": "default",
            "recognizer": run.get("recognizer"), "status": COMPLETE,
            "actor": None, "reason": None,
            "observations": list(run.get("observations", [])),
            "drafts": list(run.get("drafts", [])),
            "withheld": list(run.get("withheld", [])),
            "diff_ids": [], "error": None,
        }
        state["current_batch"] = "batch-1"
    for observation in state["observations"].values():
        observation.setdefault("batch_id", "batch-1")
    for revision in state["revisions"].values():
        if not revision.get("batch_id"):
            source = state["observations"].get(revision.get("source_id"))
            revision["batch_id"] = (source or {}).get("batch_id", "batch-1")


def ensure_legacy_batch(state, run):
    """Register the one-shot ``POST /recognize`` receipt as batch-1.

    The legacy route keeps its exact response and unscoped ids; this only
    attaches batch metadata so the new batch browser and evidence chain can
    treat the first recognition like every later batch.
    """
    batch = state["batches"].get("batch-1")
    if batch is None:
        state["batch_serial"] = max(state.get("batch_serial", 0), 1)
        batch = {
            "id": "batch-1", "seq": 1, "source": "default",
            "recognizer": run["recognizer"], "status": COMPLETE,
            "actor": None, "reason": None,
            "observations": list(run["observations"]), "drafts": list(run["drafts"]),
            "withheld": list(run["withheld"]), "diff_ids": [], "error": None,
        }
        state["batches"]["batch-1"] = batch
        state["current_batch"] = "batch-1"
    for observation_id in run["observations"]:
        state["observations"][observation_id]["batch_id"] = "batch-1"
    for draft_id in run["drafts"]:
        state["revisions"][draft_id]["batch_id"] = "batch-1"
    return batch


def summary(batch):
    return {key: batch.get(key) for key in (
        "id", "seq", "source", "recognizer", "status", "actor", "reason",
        "observations", "drafts", "withheld", "diff_ids", "error",
    )}


def list_batches(state):
    batches = sorted(state["batches"].values(), key=lambda row: row["seq"])
    open_diffs = sum(1 for item in state["diff_items"].values()
                     if item["status"] == DIFF_OPEN)
    return {
        "batches": [summary(batch) for batch in batches],
        "current_batch": state.get("current_batch"),
        "open_diffs": open_diffs,
    }


def batch_detail(state, batch_id):
    batch = require(state["batches"], batch_id, "recognition batch")
    observations = [state["observations"][oid] for oid in batch["observations"]
                    if oid in state["observations"]]
    revisions = []
    for rid in batch["drafts"]:
        row = state["revisions"].get(rid)
        if row is None:
            continue
        revisions.append({**row, "active": is_active(state, row),
                          "successors": state["successors"].get(rid, [])})
    diffs = [state["diff_items"][did] for did in batch["diff_ids"]
             if did in state["diff_items"]]
    return {"batch": summary(batch), "observations": observations,
            "revisions": revisions, "diffs": diffs}


def start_batch(state, source_key, recognizer_name, body):
    """Create a pending batch.  No recognition data is ingested yet."""
    actor = optional_text(body.get("actor"), "actor", 100)
    reason = optional_text(body.get("reason"), "reason", 400)
    seq = state["batch_serial"] + 1
    state["batch_serial"] = seq
    batch_id = f"batch-{seq}"
    if batch_id in state["batches"]:  # pragma: no cover - defensive
        raise RuleError("A batch with this sequence already exists", 409)
    batch = {
        "id": batch_id, "seq": seq, "source": source_key,
        "recognizer": recognizer_name, "status": PENDING,
        "actor": actor, "reason": reason,
        "observations": [], "drafts": [], "withheld": [],
        "diff_ids": [], "error": None,
    }
    state["batches"][batch_id] = batch
    return batch


def overlaps(left, right):
    return left["start_ms"] < right["end_ms"] and right["start_ms"] < left["end_ms"]


def intersection_ms(left, right):
    return max(0, min(left["end_ms"], right["end_ms"]) - max(left["start_ms"], right["start_ms"]))


def union_ms(left, right):
    return max(left["end_ms"], right["end_ms"]) - min(left["start_ms"], right["start_ms"])


def classify(candidate, baseline):
    """Return the difference kinds between a new candidate and an old line."""
    kinds = []
    if candidate["speaker"] != baseline["speaker"]:
        kinds.append(KIND_SPEAKER)
    if candidate["channel"] != baseline["channel"]:
        kinds.append(KIND_CHANNEL)
    if (candidate["start_ms"], candidate["end_ms"]) != \
            (baseline["start_ms"], baseline["end_ms"]):
        kinds.append(KIND_SEGMENTATION)
    if candidate["text"].strip() != baseline["text"].strip():
        kinds.append(KIND_TEXT)
    return kinds


def side_snapshot(state, revision):
    source = state["observations"].get(revision["source_id"], {})
    return {
        "revision_id": revision["id"],
        "source_observation_id": revision["source_id"],
        "batch_id": revision.get("batch_id") or source.get("batch_id"),
        "speaker": revision["speaker"],
        "speaker_label": state["speakers"].get(revision["speaker"], revision["speaker"]),
        "text": revision["text"],
        "start_ms": revision["start_ms"], "end_ms": revision["end_ms"],
        "channel": revision["channel"], "status": revision["status"],
        "active": is_active(state, revision),
        "actor": revision.get("actor"), "reason": revision.get("reason"),
    }


def find_collisions(state, batch, candidates, baseline):
    """Pair new candidates with current editorial lines on the same audio.

    Same-channel time overlap is the primary collision key (a channel is one
    microphone track of the shared recording).  Across channels a pair is only
    considered when the intervals are nearly the same span, so simultaneous
    speakers on different channels are not mistaken for one another.
    """
    items = []
    unchanged = 0
    for candidate in candidates:
        edges = []
        for old in baseline:
            if not overlaps(candidate, old):
                continue
            same_channel = candidate["channel"] == old["channel"]
            overlap_ms = intersection_ms(candidate, old)
            iou = overlap_ms / union_ms(candidate, old) if union_ms(candidate, old) else 0
            if not same_channel and iou < 0.8:
                continue
            kinds = classify(candidate, old)
            if not kinds:
                unchanged += 1
                continue
            # Same-channel, strongly overlapping pairs rank first.
            score = overlap_ms + (10 ** 12 if same_channel else 0) + int(iou * 1000)
            edges.append((score, old, kinds, overlap_ms))
        for _score, old, kinds, overlap_ms in sorted(edges, key=lambda edge: edge[0], reverse=True):
            items.append({
                "id": allocate(state, "diff"),
                "batch_id": batch["id"],
                "status": DIFF_OPEN,
                "kinds": kinds,
                "overlap_ms": overlap_ms,
                "recording_sha256": state["recording_sha256"],
                "candidate": side_snapshot(state, candidate),
                "baseline": side_snapshot(state, old),
                "resolution": None,
            })
    return items, unchanged


def run_batch(state, recording, batch_id, adapter, ingest):
    """Execute a pending batch via the supplied ingestion callable.

    ``ingest(state, recording, adapter, batch)`` inserts the batch's
    observations and draft revisions and returns the recognition receipt.
    Keeping ingestion in the audio module lets validation stay with the
    recognizer protocol.
    """
    batch = require(state["batches"], batch_id, "recognition batch")
    if batch["status"] == COMPLETE:
        return {"batch": summary(batch), "replayed": True,
                "diffs": [state["diff_items"][did] for did in batch["diff_ids"]
                          if did in state["diff_items"]]}
    if batch["status"] != PENDING:
        raise RuleError("Only a pending batch can be run", 409)
    baseline = [row for row in state["revisions"].values() if is_active(state, row)]
    receipt = ingest(state, recording, adapter, batch)
    batch["recognizer"] = receipt["recognizer"]
    batch["observations"] = list(receipt["observations"])
    batch["drafts"] = list(receipt["drafts"])
    batch["withheld"] = list(receipt["withheld"])
    candidates = [state["revisions"][rid] for rid in batch["drafts"]]
    diffs, unchanged = find_collisions(state, batch, candidates, baseline)
    for item in diffs:
        state["diff_items"][item["id"]] = item
    batch["diff_ids"] = [item["id"] for item in diffs]
    batch["unchanged_matches"] = unchanged
    batch["status"] = COMPLETE
    batch["error"] = None
    state["current_batch"] = batch["id"]
    uncovered = [rid for rid in batch["drafts"]
                if not any(item["candidate"]["revision_id"] == rid for item in diffs)]
    return {"batch": summary(batch), "receipt": receipt, "diffs": diffs,
            "unchanged_matches": unchanged, "uncovered_drafts": uncovered}


def diffs_view(state, query):
    status = query.get("status", DIFF_OPEN)
    if status not in (DIFF_OPEN, DIFF_RESOLVED, "all"):
        raise RuleError("Unknown difference status")
    batch_filter = query.get("batch", "")
    rows = list(state["diff_items"].values())
    if status != "all":
        rows = [item for item in rows if item["status"] == status]
    if batch_filter:
        require(state["batches"], batch_filter, "recognition batch")
        rows = [item for item in rows if item["batch_id"] == batch_filter]
    enriched = []
    for item in sorted(rows, key=lambda row: (row["batch_id"], row["id"])):
        live_candidate = state["revisions"].get(item["candidate"]["revision_id"])
        live_baseline = state["revisions"].get(item["baseline"]["revision_id"])
        enriched.append({
            **item,
            "candidate_live": side_snapshot(state, live_candidate) if live_candidate else None,
            "baseline_live": side_snapshot(state, live_baseline) if live_baseline else None,
        })
    counts = {
        "open": sum(1 for item in state["diff_items"].values() if item["status"] == DIFF_OPEN),
        "resolved": sum(1 for item in state["diff_items"].values() if item["status"] == DIFF_RESOLVED),
        "total": len(state["diff_items"]),
    }
    return {"diffs": enriched, "counts": counts}


def resolve_diff(state, diff_id, body):
    item = require(state["diff_items"], diff_id, "difference")
    if item["status"] != DIFF_OPEN:
        raise RuleError("This difference has already been reviewed", 409)
    action = body.get("action")
    if action not in (RESOLVE_KEEP_OLD, RESOLVE_TAKE_NEW):
        raise RuleError("Choose keep_baseline or take_new")
    author = responsibility(body)
    item["status"] = DIFF_RESOLVED
    item["resolution"] = {"action": action, **author}
    return item
