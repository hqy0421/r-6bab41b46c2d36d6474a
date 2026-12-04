from . import editorial
from ..storage.ledger import RuleError, allocate, require, text_field


def file_objection(state, body):
    revision = editorial.active_revision(state, body.get("revision_id"), ("accepted",))
    objection = {
        "id": allocate(state, "obj"), "revision_id": revision["id"], "status": "open",
        "claim": text_field(body.get("claim"), "claim", 1200), **editorial.responsibility(body),
        "decision": None,
    }
    state["disputes"][objection["id"]] = objection
    return objection


def resolve(state, recording, objection_id, body):
    objection = require(state["disputes"], objection_id, "objection")
    if objection["status"] != "open":
        raise RuleError("Objection already resolved", 409)
    revision = editorial.active_revision(state, objection["revision_id"], ("accepted",))
    author = editorial.responsibility(body)
    action = body.get("action")
    replacement = None
    if action == "uphold":
        if len(editorial.open_disputes(state, revision["id"])) != 1:
            raise RuleError("Resolve the other objections before replacing this revision", 409)
        fields = corrected_fields(state, recording, revision, body)
        replacement = editorial.successor(state, revision, fields, "accepted", author)["id"]
    elif action != "dismiss":
        raise RuleError("Choose uphold or dismiss")
    objection["status"] = "resolved"
    objection["decision"] = {"action": action, "replacement_id": replacement, **author}
    return objection


def corrected_fields(state, recording, revision, body):
    change = body.get("correction")
    if not isinstance(change, dict) or not change:
        raise RuleError("An upheld objection needs a correction")
    fields = editorial.corrected_fields(state, recording, revision, change)
    if all(revision[key] == value for key, value in fields.items()):
        raise RuleError("An upheld objection must change at least one revision field")
    return fields
