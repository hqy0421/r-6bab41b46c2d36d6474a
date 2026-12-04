"""Scratch end-to-end check of the batch replacement flow (not a test)."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "/workspace")

from hearingproof.service import Hearing
from hearingproof.storage.ledger import RuleError

tmp = Path(tempfile.mkdtemp())
h = Hearing(tmp / "hear.sqlite")


def post(parts, body):
    return h.post(parts.split("/"), body)


def get(path, query=""):
    if "?" in path:
        path, query = path.split("?", 1)
    return h.get(path.split("/"), query)


AUTH = {"actor": "Smoke editor", "reason": "Listened to both channels"}

# 1. Baseline batch + the canonical replay verification work.
r = post("recognize", {})[1]
print("legacy run drafts:", r["drafts"], "withheld:", r["withheld"])
split = post("review/draft-2", {**AUTH, "action": "split", "parts": [
    {"start_ms": 3800, "end_ms": 5400, "speaker": "witness", "channel": "floor", "text": "Open until dusk."},
    {"start_ms": 4500, "end_ms": 6200, "speaker": "resident", "channel": "public", "text": "No, until nine."},
]})[1]["revisions"]
accepted = [post(f"review/{p['id']}", {**AUTH, "action": "accept"})[1]["revisions"][0] for p in split]
quote_ids = [post("quotes", {**AUTH, "revision_id": a["id"]})[1]["id"] for a in accepted]
plan = {"title": "North Bank path", "sections": [{"title": "Closing hours", "quote_ids": quote_ids}]}
preview = post("preview", plan)[1]
edition = post("editions", {**AUTH, **plan, "expected_revision": preview["expected_revision"]})[1]
q_evidence_before = post("tools/quotes", None) if False else None
quotes_view = get("tools/quotes")[1]["quotes"]
frozen = {q["id"]: q.get("evidence", {}).get("anchor") for q in quotes_view}
print("quotes:", quote_ids, "frozen anchors:", json.dumps(frozen, ensure_ascii=False))

# 2. Start a pending v2 batch; old batch still readable.
started = post("recognize/batches", {"source": "v2", "actor": AUTH["actor"], "reason": "Re-run adjusted recognizer"})
print("start status:", started[0], "batch:", started[1]["id"], started[1]["status"])
bl = get("recognize/batches")[1]
print("batch list:", [(b["id"], b["status"], b["recognizer"]) for b in bl["batches"]], "open diffs:", bl["open_diffs"])
old_detail = get("recognize/batches/batch-1")[1]
print("old batch-1 candidates:", len(old_detail["observations"]), "revisions:", len(old_detail["revisions"]))
review_during = get("review")[1]
print("review during pending: batches:", [(b["id"], b["status"]) for b in review_during["batches"]],
      "rows:", len(review_during["revisions"]))

# 3. Run the pending batch.
run = post(f"recognize/batches/{started[1]['id']}/run", {})
print("run status:", run[0])
payload = run[1]
print("batch:", payload["batch"]["id"], payload["batch"]["status"],
      "drafts:", payload["receipt"]["drafts"], "withheld:", payload["receipt"]["withheld"])
print("uncovered:", payload["uncovered_drafts"], "unchanged:", payload["unchanged_matches"])
for d in payload["diffs"]:
    print("DIFF", d["id"], d["kinds"],
          "| old:", d["baseline"]["revision_id"], d["baseline"]["speaker"],
          d["baseline"]["start_ms"], d["baseline"]["end_ms"], d["baseline"]["channel"],
          "-> new:", d["candidate"]["revision_id"], d["candidate"]["speaker"],
          d["candidate"]["start_ms"], d["candidate"]["end_ms"], d["candidate"]["channel"])

# 4. Diff queue view + resolve one.
diffs = get("review/diffs?status=open")[1]
print("open diffs count:", diffs["counts"])
speaker_diff = next(d for d in diffs["diffs"] if "speaker" in d["kinds"])
res = post(f"review/diffs/{speaker_diff['id']}/resolve",
           {"action": "keep_baseline", **AUTH})
print("resolve:", res[0], res[1]["status"], res[1]["resolution"]["action"])
try:
    post(f"review/diffs/{speaker_diff['id']}/resolve", {"action": "keep_baseline", **AUTH})
except RuleError as e:
    print("double resolve ->", e.status, e)

# 5. New uncovered candidate can still be reviewed/accepted.
unc = payload["uncovered_drafts"][0]
acc = post(f"review/{unc}", {**AUTH, "action": "accept"})[1]["revisions"][0]
print("accepted uncovered:", acc["id"], acc["status"], acc["batch_id"])

# 6. Evidence preserved after swap + reopen.
h2 = Hearing(tmp / "hear.sqlite")
qv2 = h2.get(["tools", "quotes"], "")[1]["quotes"]
for q in qv2:
    if q["id"] in quote_ids:
        ev = q["evidence"]
        print("frozen evidence after reopen:", q["id"],
              ev["basis"]["observation_id"], ev["basis"]["recognizer"],
              ev["basis"]["observation_batch_id"], ev["anchor"]["from"], ev["anchor"]["to"])
edition_again = h2.get(["editions", edition["id"]], "")[1]
print("edition intact:", edition_again["id"], len(edition_again["sections"][0]["citations"]),
      "citation batch:", edition_again["sections"][0]["citations"][0]["basis"].get("observation_batch_id"))
# Old quote still composable in a fresh preview after batch swap.
plan2 = {"title": "After re-recognition", "sections": [{"title": "Still cited", "quote_ids": quote_ids}]}
prev2 = h2.post(["preview"], plan2)[1]
print("re-preview old quotes OK:", [c["basis"]["observation_id"] for c in prev2["sections"][0]["citations"]])
print("SMOKE OK")
