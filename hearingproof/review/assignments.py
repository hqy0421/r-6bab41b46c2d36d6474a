"""Maintain the editorial work queue independently of transcript decisions."""

from collections import Counter
from datetime import date, datetime, timezone

from ..storage.ledger import RuleError, allocate, require, text_field
from .editorial import is_active


STAGES = ("Open", "In progress", "Done")
KINDS = ("Listen", "Check spelling", "Check attribution", "Proof for edition")


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def due_date(value):
    if value in ("", None):
        return ""
    try:
        day = date.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise RuleError("Enter a due date in YYYY-MM-DD format") from error
    return day.isoformat()


def task_fields(state, body):
    row = require(state["revisions"], body.get("revision_id"), "revision")
    kind, stage = body.get("kind"), body.get("stage", "Open")
    if kind not in KINDS or stage not in STAGES:
        raise RuleError("Choose a task type and stage")
    if not is_active(state, row) and stage != "Done":
        raise RuleError("Choose an active revision for new editorial work", 409)
    return {
        "revision_id": row["id"], "kind": kind, "stage": stage, "due": due_date(body.get("due")),
        "editor": text_field(body.get("editor"), "assigned editor", 100),
        "details": text_field(body.get("details"), "task details", 600),
        "assigned_by": text_field(body.get("actor"), "actor", 100),
    }


def store(state, body, ident=None):
    fields = task_fields(state, body)
    tasks = state.setdefault("assignments", {})
    existing = require(tasks, ident, "assignment") if ident is not None else None
    version = existing["generation"] if existing else 0
    if version and (type(body.get("generation")) is not int or body["generation"] != version):
        raise RuleError("Assignment changed in another tab", 409)
    duplicates = [row for row in tasks.values() if row["id"] != ident
                  and (row["revision_id"], row["editor"], row["kind"]) ==
                  (fields["revision_id"], fields["editor"], fields["kind"]) and row["stage"] != "Done"]
    if duplicates and fields["stage"] != "Done":
        raise RuleError("This revision and task type are already assigned to that editor", 409)
    key = ident if existing else allocate(state, "work")
    value = {"id": key, "generation": version + 1, "created": existing["created"] if existing else stamp(),
             "updated": stamp(), **fields}
    tasks[key] = value
    return value


def dashboard(state, query):
    staff = query.get("editor", "").casefold()
    stage = query.get("stage")
    today = datetime.now(timezone.utc).date().isoformat()
    assignments = []
    workload = Counter()
    for task in state.get("assignments", {}).values():
        revision = state["revisions"][task["revision_id"]]
        if stage and task["stage"] != stage or staff and staff not in task["editor"].casefold():
            continue
        current = is_active(state, revision)
        overdue = task["stage"] != "Done" and bool(task["due"]) and task["due"] < today
        if task["stage"] != "Done":
            workload[task["editor"]] += 1
        assignments.append({**task, "current_revision": current, "overdue": overdue,
                            "audio": {field: revision[field] for field in ("start_ms", "end_ms", "channel")},
                            "preview": revision["text"][:200]})
    assignments.sort(key=lambda task: (task["stage"] == "Done", task["due"] or "9999-12-31",
                                       task["audio"]["start_ms"], task["id"]))
    eligible = [{key: row[key] for key in ("id", "speaker", "text")} for row in state["revisions"].values()
                if is_active(state, row) and row["status"] != "rejected"]
    return {"assignments": assignments, "workload": dict(workload), "stages": STAGES, "kinds": KINDS,
            "eligible": eligible}
