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

    def __init__(self, path):
        self.path = Path(path)

    def recognize(self, recording):
        fixture = json.loads(self.path.read_text(encoding="utf-8"))
        if (fixture["recording_sha256"] != recording.digest or fixture["duration_ms"] != recording.duration
                or fixture["channels"] != list(recording.channels)):
            raise RuntimeError("Replay metadata does not match the loaded recording")
        return fixture["observations"]


def recognize(state, recording, adapter):
    if state["run"]:
        return state["run"]
    observations = {}
    revisions = {}
    try:
        name = text_field(adapter.name, "recognizer", 80)
        for index, row in enumerate(adapter.recognize(recording), 1):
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
            if speaker not in state["speakers"]:
                reasons.append("unknown_speaker")
            if overlap:
                reasons.append("overlap")
            observation_id = f"obs-{index}"
            observations[observation_id] = {
                "id": observation_id, **span, "text": text, "speaker": speaker,
                "confidence": confidence, "overlap": overlap, "flags": reasons,
                "recording_sha256": recording.digest, "recognizer": name,
            }
            if not {"low_confidence", "unknown_speaker"}.intersection(reasons):
                ident = f"draft-{index}"
                revisions[ident] = {
                    "id": ident, **span, "speaker": speaker, "text": text, "source_id": observation_id,
                    "parent_id": None, "status": "pending", "actor": None, "reason": None,
                }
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
