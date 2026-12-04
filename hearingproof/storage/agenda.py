"""Maintain the running order and a speaker contact-free directory."""

from datetime import datetime, timezone
import re

from .ledger import RuleError, allocate, require, text_field


def directory(state):
    profiles = state.get("speaker_profiles", {})
    return [{"id": key, "name": name, **profiles.get(key, {})} for key, name in state["speakers"].items()]


def speaker_profile(state, body):
    actor = text_field(body.get("actor"), "actor", 100)
    key = text_field(body.get("id"), "speaker ID", 48)
    if re.fullmatch(r"[a-z][a-z0-9_-]*", key) is None:
        raise RuleError("Use lowercase letters, digits, hyphens or underscores for the ID")
    name = text_field(body.get("name"), "speaker display name", 150)
    role = text_field(body.get("role"), "hearing role", 150)
    entries = state.setdefault("speaker_profiles", {})
    previous = entries.get(key)
    expected = body.get("generation", 0)
    actual = previous["generation"] if previous else 0
    if type(expected) is not int or expected != actual:
        raise RuleError("Speaker details changed; reload the directory", 409)
    profile = {"role": role, "generation": actual + 1, "actor": actor}
    state["speakers"][key] = name
    entries[key] = profile
    return {"id": key, "name": name, **profile}


def agendas(state):
    return sorted(state.get("agenda", {}).values(), key=lambda topic: (topic["start_ms"], topic["id"]))


def outline_fields(state, recording, body):
    actor = text_field(body.get("actor"), "actor", 100)
    title = text_field(body.get("title"), "agenda title", 150)
    description = text_field(body.get("description"), "agenda description", 800)
    channel = body.get("channel")
    span = recording.span(body.get("start_ms"), body.get("end_ms"), channel)
    speaker = body.get("lead", "")
    if speaker:
        require(state["speakers"], speaker, "agenda lead")
    return {
        "title": title, "description": description, **span, "lead": speaker, "actor": actor,
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def save_topic(state, recording, body, identifier=None):
    entries = state.setdefault("agenda", {})
    if identifier:
        old = require(entries, identifier, "agenda topic")
        if type(body.get("generation")) is not int or body["generation"] != old["generation"]:
            raise RuleError("Agenda topic was edited; reload the agenda", 409)
        if body.get("action") == "remove":
            del entries[identifier]
            return {"id": identifier, "removed": True}
        fields = outline_fields(state, recording, body)
        item = {**old, **fields, "generation": old["generation"] + 1}
    else:
        fields = outline_fields(state, recording, body)
        identifier = allocate(state, "topic")
        item = {"id": identifier, "generation": 1, **fields}
    entries[identifier] = item
    return item


def check_agenda(state, recording):
    result = []
    agenda = agendas(state)
    for index, topic in enumerate(agenda):
        overlapping = [next_topic["id"] for next_topic in agenda[index + 1:]
                       if next_topic["start_ms"] < topic["end_ms"] and next_topic["channel"] == topic["channel"]]
        assigned = [row["id"] for row in state["revisions"].values() if
                    row["id"] not in state["successors"] and row["channel"] == topic["channel"] and
                    row["start_ms"] < topic["end_ms"] and row["end_ms"] > topic["start_ms"]]
        result.append({**topic, "related_revisions": assigned, "overlaps": overlapping,
                       "lead_name": state["speakers"].get(topic["lead"], "")})
    return {"duration_ms": recording.duration, "topics": result, "speakers": directory(state)}
