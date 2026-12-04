import json
from pathlib import Path
from typing import Iterable, Mapping, Protocol

from ..storage.ledger import RuleError, text_field


class Recognizer(Protocol):
    @property
    def name(self) -> str: ...
    def recognize(self, recording) -> Iterable[Mapping]: ...


class FixtureRecognizer:
    name = "northbank-offline-v1"

    def __init__(self, path, name=None):
        self.path = Path(path)
        if name is not None:
            self.name = name

    def recognize(self, recording):
        fixture = json.loads(self.path.read_text(encoding="utf-8"))
        if (fixture["recording_sha256"] != recording.digest or fixture["duration_ms"] != recording.duration
                or fixture["channels"] != list(recording.channels)):
            raise RuntimeError("Replay metadata does not match the loaded recording")
        return fixture["observations"]


def validate_row(row, recording, name, observation_id, draft_id, batch_id, roster):
    """Validate one adapter row and build its observation plus eligible draft."""
    confidence = row["confidence"]
    if type(confidence) not in (int, float) or not 0 <= confidence <= 1:
        raise RuleError("Invalid recognizer confidence")
    span = recording.span(row["start_ms"], row["end_ms"], row["channel"])
    text = text_field(row["text"], "recognizer text")
    speaker = text_field(row["speaker"], "recognizer speaker", 80)
    overlap = row.get("overlap", False)
    if type(overlap) is not bool:
        raise RuleError("Invalid overlap marker")
    reasons = []
    if confidence < 0.7:
        reasons.append("low_confidence")
    if speaker not in roster:
        reasons.append("unknown_speaker")
    if overlap:
        reasons.append("overlap")
    observation = {
        "id": observation_id, **span, "text": text, "speaker": speaker,
        "confidence": confidence, "overlap": overlap, "flags": reasons,
        "recording_sha256": recording.digest, "recognizer": name,
        "batch_id": batch_id,
    }
    draft = None
    if not {"low_confidence", "unknown_speaker"}.intersection(reasons):
        draft = {
            "id": draft_id, **span, "speaker": speaker, "text": text,
            "source_id": observation_id, "parent_id": None,
            "status": "pending", "actor": None, "reason": None,
            "batch_id": batch_id,
        }
    return observation, draft


def recognize(state, recording, adapter):
    if state["run"]:
        return state["run"]
    observations = {}
    revisions = {}
    try:
        name = text_field(adapter.name, "recognizer", 80)
        for index, row in enumerate(adapter.recognize(recording), 1):
            observation_id = f"obs-{index}"
            observation, draft = validate_row(
                row, recording, name, observation_id, f"draft-{index}",
                "batch-1", state["speakers"])
            observations[observation_id] = observation
            if draft is not None:
                revisions[draft["id"]] = draft
        if not observations:
            raise RuleError("Empty recognizer result")
    except (RuleError, KeyError, TypeError, AttributeError, OSError, RuntimeError, ValueError) as error:
        raise RuleError("Recognizer failed to produce a valid observation batch", 502) from error
    state["observations"].update(observations)
    state["revisions"].update(revisions)
    state["run"] = {
        "recognizer": name, "observations": list(observations), "drafts": list(revisions),
        "withheld": [row["id"] for row in observations.values() if
                     {"low_confidence", "unknown_speaker"}.intersection(row["flags"])],
    }
    return state["run"]


def ingest_batch(state, recording, adapter, batch):
    """Ingest a later batch with batch-namespaced ids.

    Validation and withholding rules mirror :func:`recognize`; every id is
    scoped by the batch sequence so earlier batches stay untouched.
    """
    observations = {}
    revisions = {}
    seq = batch["seq"]
    batch_id = batch["id"]
    try:
        name = text_field(adapter.name, "recognizer", 80)
        for index, row in enumerate(adapter.recognize(recording), 1):
            observation_id = f"obs-b{seq}-{index}"
            draft_id = f"draft-b{seq}-{index}"
            observation, draft = validate_row(
                row, recording, name, observation_id, draft_id,
                batch_id, state["speakers"])
            observations[observation_id] = observation
            if draft is not None:
                revisions[draft["id"]] = draft
        if not observations:
            raise RuleError("Empty recognizer result")
    except (RuleError, KeyError, TypeError, AttributeError, OSError, RuntimeError, ValueError) as error:
        raise RuleError("Recognizer failed to produce a valid observation batch", 502) from error
    state["observations"].update(observations)
    state["revisions"].update(revisions)
    return {
        "batch_id": batch_id, "recognizer": name,
        "observations": list(observations), "drafts": list(revisions),
        "withheld": [row["id"] for row in observations.values() if
                     {"low_confidence", "unknown_speaker"}.intersection(row["flags"])],
    }
