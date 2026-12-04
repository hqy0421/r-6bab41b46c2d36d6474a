"""Read the hearing's local terminology and highlight spellings for review."""

from collections import defaultdict
import re
import unicodedata

from ..storage.ledger import RuleError, allocate, require, text_field
from .editorial import is_active


def canonical(text):
    return unicodedata.normalize("NFKC", text).casefold().strip()


def tokens(value):
    return re.findall(r"[^\W_]+", canonical(value), flags=re.UNICODE)


def token_spans(value):
    # Report original code-point positions even when canonicalisation expands a token.
    for match in re.finditer(r"[^\W_]+", value, flags=re.UNICODE):
        yield canonical(match.group()), match.start(), match.end()


def read_terms(state):
    return sorted(state.get("terms", {}).values(), key=lambda item: (canonical(item["preferred"]), item["id"]))


def store_term(state, body, ident=None):
    entries = state.setdefault("terms", {})
    previous = require(entries, ident, "terminology record") if ident is not None else None
    if previous:
        generation = body.get("generation")
        if type(generation) is not int or generation != previous["generation"]:
            raise RuleError("Terminology changed. Reload the current entry.", 409)
        if body.get("action") == "remove":
            del entries[ident]
            return {"id": ident, "removed": True}
    pref = text_field(body.get("preferred"), "preferred form", 150)
    if not tokens(pref):
        raise RuleError("Preferred form must contain a letter or number")
    variants = body.get("variants")
    if not isinstance(variants, list) or not 1 <= len(variants) <= 30:
        raise RuleError("Enter one to thirty variant spellings")
    variants = [text_field(item, "variant form", 150) for item in variants]
    if any(not tokens(item) for item in variants):
        raise RuleError("Each variant must contain a letter or number")
    normal = [tuple(tokens(item)) for item in variants]
    if len(normal) != len(set(normal)) or tuple(tokens(pref)) in normal:
        raise RuleError("Use different spellings for the preferred and variant forms")
    if any(tuple(tokens(row["preferred"])) == tuple(tokens(pref)) and row["id"] != ident
           for row in entries.values()):
        raise RuleError("A terminology entry already has that preferred form", 409)
    fields = {
        "preferred": pref, "variants": variants,
        "basis": text_field(body.get("basis"), "spelling evidence", 600),
        "actor": text_field(body.get("actor"), "actor", 100),
    }
    key = ident if previous else allocate(state, "term")
    value = {"id": key, "generation": previous["generation"] + 1 if previous else 1, **fields}
    entries[key] = value
    return value


def collect_variants(terms):
    lookup = defaultdict(list)
    for item in terms:
        for variant in item["variants"]:
            words = tokens(variant)
            lookup[words[0]].append((words, item))
    return lookup


def wording_report(state):
    terms = read_terms(state)
    matches = []
    lookup = collect_variants(terms)
    for row in state["revisions"].values():
        if not is_active(state, row) or row["status"] not in ("accepted", "pending"):
            continue
        words = list(token_spans(row["text"]))
        canonical_words = [word for word, _, _ in words]
        for index, first in enumerate(canonical_words):
            alternatives = lookup.get(first, ())
            for spelling, item in alternatives:
                end_index = index + len(spelling)
                if canonical_words[index:end_index] != spelling:
                    continue
                start, end = words[index][1], words[end_index - 1][2]
                matches.append({
                    "term": item["id"], "revision_id": row["id"], "preferred": item["preferred"],
                    "found": row["text"][start:end], "text_start": start, "text_end": end, "basis": item["basis"],
                    "state": row["status"], "channel": row["channel"],
                    "start_ms": row["start_ms"], "end_ms": row["end_ms"],
                    "speaker": state["speakers"][row["speaker"]],
                })
    matches.sort(key=lambda item: (item["start_ms"], item["text_start"], item["term"]))
    return {"terms": terms, "matches": matches}
