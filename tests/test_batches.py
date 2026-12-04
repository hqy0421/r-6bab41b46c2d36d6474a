"""Batch replacement: preserve verified work, queue collisions, keep evidence.

These tests exercise the same public surfaces as the baseline suite: direct
``Hearing`` calls and the loopback HTTP server.  The bundled
``fixtures/recognition-v2.json`` supplies a deterministic second batch whose
speaker and segmentation clash with the first batch on the same WAV.
"""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from hearingproof.service import Hearing, HearingServer
from hearingproof.storage.ledger import RuleError
from hearingproof.review import batches

AUTHOR = {"actor": "Batch editor", "reason": "Listened to the original audio"}


class ScriptedAdapter:
    """Deterministic recognizer returning exactly the given observations."""

    def __init__(self, name, observations):
        self.name = name
        self._observations = observations

    def recognize(self, recording):
        return [dict(row) for row in self._observations]


def row(start, end, channel, speaker, text, confidence=0.95, **extra):
    value = {"start_ms": start, "end_ms": end, "channel": channel,
             "speaker": speaker, "text": text, "confidence": confidence}
    value.update(extra)
    return value


class BatchDomainTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "hearing.sqlite"

    def hearing(self, **kwargs):
        return Hearing(self.database, **kwargs)

    def post(self, hearing, path, body):
        status, payload, _ctype = hearing.post(path.split("/"), body)
        return status, payload

    def get(self, hearing, path, query=""):
        return hearing.get(path.split("/"), query)[1]

    def recognize_v1(self, hearing):
        return self.post(hearing, "recognize", {})[1]

    def start_run(self, hearing, source, body=None, run=True):
        body = {"source": source, **AUTHOR, **(body or {})}
        if run:
            return self.post(hearing, "recognize/batches", {**body, "run": True})
        started = self.post(hearing, "recognize/batches", body)[1]
        return self.post(hearing, f"recognize/batches/{started['id']}/run", {})

    def test_migrate_legacy_ledger_into_batch_era(self):
        state = {
            "run": {"recognizer": "old-adapter", "observations": ["obs-1"], "drafts": ["draft-1"],
                    "withheld": []},
            "observations": {"obs-1": {"id": "obs-1"}},
            "revisions": {"draft-1": {"id": "draft-1", "source_id": "obs-1"}},
            "batches": {}, "diff_items": {}, "batch_serial": 0, "current_batch": None,
        }
        batches.migrate_state(state)
        self.assertEqual(state["batch_serial"], 1)
        self.assertEqual(state["batches"]["batch-1"]["recognizer"], "old-adapter")
        self.assertEqual(state["current_batch"], "batch-1")
        self.assertEqual(state["observations"]["obs-1"]["batch_id"], "batch-1")
        self.assertEqual(state["revisions"]["draft-1"]["batch_id"], "batch-1")

    def test_pending_batch_keeps_previous_batch_candidates_and_evidence(self):
        hearing = self.hearing(sources={"scripted": ScriptedAdapter("scripted-pending", [])})
        self.recognize_v1(hearing)
        accepted = self.post(hearing, "review/draft-1",
                             {"action": "accept", "text": "Verified opening line", **AUTHOR})[1]["revisions"][0]
        self.assertEqual(accepted["batch_id"], "batch-1")

        started = self.post(hearing, "recognize/batches",
                            {"source": "scripted", **AUTHOR})
        self.assertEqual(started[0], 201)
        batch = started[1]
        self.assertEqual(batch["id"], "batch-2")
        self.assertEqual(batch["status"], "pending")
        self.assertEqual(batch["observations"], [])

        overview = self.get(hearing, "recognize/batches")
        self.assertEqual([(b["id"], b["status"]) for b in overview["batches"]],
                         [("batch-1", "complete"), ("batch-2", "pending")])
        self.assertEqual(overview["current_batch"], "batch-1")
        self.assertEqual(overview["open_diffs"], 0)

        old = self.get(hearing, "recognize/batches/batch-1")
        self.assertEqual([item["id"] for item in old["observations"]],
                         ["obs-1", "obs-2", "obs-3", "obs-4"])
        self.assertEqual([item["id"] for item in old["revisions"]],
                         ["draft-1", "draft-2", "draft-3"])
        review = self.get(hearing, "review")
        self.assertTrue(any(item["id"] == accepted["id"] and item["status"] == "accepted"
                            for item in review["revisions"]))
        self.assertEqual(len(review["observations"]), 4)

    def test_run_classifies_speaker_segmentation_and_text_collisions(self):
        scripted = ScriptedAdapter("scripted-collisions", [
            row(7300, 10500, "public", "chair", "The map is Exhibit 7.", 0.95),
            row(150, 2900, "floor", "chair", "We are reviewing the North Bank path.", 0.96),
            row(3900, 6100, "floor", "witness", "Open until dusk, no until nine.", 0.9),
            row(10800, 11700, "floor", "chair", "A brand new closing remark.", 0.94),
            row(0, 100, "floor", "chair", "Murmur", 0.2),
        ])
        hearing = self.hearing(sources={"scripted": scripted})
        self.recognize_v1(hearing)
        status, result = self.start_run(hearing, "scripted")
        self.assertEqual(status, 200)
        self.assertEqual(result["batch"]["status"], "complete")
        self.assertEqual(result["receipt"]["drafts"],
                         ["draft-b2-1", "draft-b2-2", "draft-b2-3", "draft-b2-4"])
        self.assertEqual(result["receipt"]["withheld"], ["obs-b2-5"])
        self.assertEqual(result["uncovered_drafts"], ["draft-b2-4"])

        by_candidate = {item["candidate"]["revision_id"]: item for item in result["diffs"]}
        speaker_diff = by_candidate["draft-b2-1"]
        self.assertEqual(speaker_diff["kinds"], ["speaker", "text"])
        self.assertEqual(speaker_diff["baseline"]["revision_id"], "draft-3")
        self.assertEqual(speaker_diff["baseline"]["speaker"], "resident")
        self.assertEqual(speaker_diff["candidate"]["speaker"], "chair")
        self.assertEqual(speaker_diff["recording_sha256"], hearing.recording.digest)

        seg_diff = by_candidate["draft-b2-2"]
        self.assertEqual(seg_diff["kinds"], ["segmentation"])
        self.assertEqual(seg_diff["baseline"]["revision_id"], "draft-1")
        self.assertEqual((seg_diff["baseline"]["start_ms"], seg_diff["baseline"]["end_ms"]), (100, 3000))
        self.assertEqual((seg_diff["candidate"]["start_ms"], seg_diff["candidate"]["end_ms"]), (150, 2900))

        merged_diff = by_candidate["draft-b2-3"]
        self.assertEqual(merged_diff["kinds"], ["segmentation", "text"])
        self.assertEqual(merged_diff["baseline"]["revision_id"], "draft-2")

        # The uncovered candidate is an ordinary pending draft in Review.
        review = self.get(hearing, "review")
        new_draft = next(item for item in review["revisions"] if item["id"] == "draft-b2-4")
        self.assertEqual(new_draft["status"], "pending")
        self.assertEqual(new_draft["batch_id"], "batch-2")
        accepted = self.post(hearing, "review/draft-b2-4",
                             {"action": "accept", **AUTHOR})[1]["revisions"][0]
        self.assertEqual(accepted["status"], "accepted")
        self.assertEqual(accepted["batch_id"], "batch-2")

        # Earlier batch rows and receipts are untouched.
        old_batch = self.get(hearing, "recognize/batches/batch-1")
        self.assertEqual([r["id"] for r in old_batch["revisions"]],
                         ["draft-1", "draft-2", "draft-3"])
        self.assertEqual([o["id"] for o in old_batch["observations"]],
                         ["obs-1", "obs-2", "obs-3", "obs-4"])

    def test_diff_resolution_is_required_and_recorded(self):
        scripted = ScriptedAdapter("scripted-diffs", [
            row(7300, 10500, "public", "chair", "The map is Exhibit 7.", 0.95),
            row(150, 2900, "floor", "chair", "We are reviewing the North Bank path.", 0.96),
        ])
        hearing = self.hearing(sources={"scripted": scripted})
        self.recognize_v1(hearing)
        _, result = self.start_run(hearing, "scripted")
        speaker_diff = next(item for item in result["diffs"]
                            if "speaker" in item["kinds"])
        other_diff = next(item for item in result["diffs"] if item is not speaker_diff)
        diff_id = speaker_diff["id"]

        queue = self.get(hearing, "review/diffs", "status=open")
        self.assertEqual(queue["counts"]["open"], 2)
        self.assertEqual(queue["diffs"][0]["candidate_live"]["revision_id"], "draft-b2-1")

        # Invalid verdict and missing responsibility are rejected while open.
        with self.assertRaises(RuleError) as error:
            self.post(hearing, f"review/diffs/{diff_id}/resolve",
                      {"action": "bogus", **AUTHOR})
        self.assertEqual(error.exception.status, 422)
        with self.assertRaises(RuleError) as error:
            self.post(hearing, f"review/diffs/{diff_id}/resolve", {"action": "keep_baseline"})
        self.assertEqual(error.exception.status, 422)

        resolved = self.post(hearing, f"review/diffs/{diff_id}/resolve",
                             {"action": "keep_baseline", **AUTHOR})[1]
        self.assertEqual(resolved["status"], "resolved")
        self.assertEqual(resolved["resolution"],
                         {"action": "keep_baseline", **AUTHOR})

        with self.assertRaises(RuleError) as error:
            self.post(hearing, f"review/diffs/{diff_id}/resolve",
                      {"action": "keep_baseline", **AUTHOR})
        self.assertEqual(error.exception.status, 409)

        with self.assertRaises(RuleError) as error:
            self.post(hearing, "review/diffs/diff-999/resolve",
                      {"action": "take_new", **AUTHOR})
        self.assertEqual(error.exception.status, 404)

        reviewed = self.get(hearing, "review/diffs", "status=resolved")
        self.assertEqual([item["id"] for item in reviewed["diffs"]], [diff_id])
        open_queue = self.get(hearing, "review/diffs", "status=open")
        self.assertEqual([item["id"] for item in open_queue["diffs"]], [other_diff["id"]])
        self.assertEqual(self.get(hearing, "recognize/batches")["open_diffs"], 1)

    def test_failed_run_rolls_back_and_pending_batch_can_retry(self):
        class FailingAdapter:
            name = "failing-batch"

            def recognize(self, recording):
                yield row(0, 100, "floor", "chair", "First", 0.9)
                yield row(100, recording.duration + 500, "floor", "chair", "Outside", 0.9)

        hearing = self.hearing(sources={"fail": FailingAdapter()})
        self.recognize_v1(hearing)
        started = self.post(hearing, "recognize/batches", {"source": "fail", **AUTHOR})[1]
        self.assertEqual(started["status"], "pending")

        with self.assertRaises(RuleError) as error:
            self.post(hearing, f"recognize/batches/{started['id']}/run", {})
        self.assertEqual(error.exception.status, 502)

        overview = self.get(hearing, "recognize/batches")
        pending = next(b for b in overview["batches"] if b["id"] == started["id"])
        self.assertEqual(pending["status"], "pending")
        review = self.get(hearing, "review")
        self.assertEqual(len(review["observations"]), 4)
        self.assertFalse(any(item["id"].startswith("obs-b2") for item in review["observations"]))
        self.assertEqual(self.get(hearing, "review/diffs")["counts"]["total"], 0)

        # Swap in a working adapter under the same source key and retry.
        hearing.sources["fail"] = ScriptedAdapter("retry-batch", [
            row(10800, 11800, "floor", "chair", "Late addition.", 0.93),
        ])
        status, result = self.post(hearing, f"recognize/batches/{started['id']}/run", {})
        self.assertEqual(status, 200)
        self.assertEqual(result["batch"]["status"], "complete")
        self.assertEqual(result["uncovered_drafts"], ["draft-b2-1"])

    def test_quote_keeps_verification_evidence_through_swap_and_reopen(self):
        hearing = self.hearing()
        self.recognize_v1(hearing)
        accepted = self.post(hearing, "review/draft-1",
                             {"action": "accept", "text": "We are reviewing the North Bank path.",
                              **AUTHOR})[1]["revisions"][0]
        quote = self.post(hearing, "quotes",
                          {"revision_id": accepted["id"], **AUTHOR})[1]
        edition_plan = {"title": "Evidence survival", "sections": [
            {"title": "Opening", "quote_ids": [quote["id"]]}]}
        preview = self.post(hearing, "preview", edition_plan)[1]
        edition = self.post(hearing, "editions",
                            {**edition_plan, **AUTHOR, "expected_revision": preview["expected_revision"]})[1]
        frozen_anchor = quote["evidence"]["anchor"]
        self.assertEqual(quote["evidence"]["basis"]["observation_id"], "obs-1")
        self.assertEqual(quote["evidence"]["basis"]["observation_batch_id"], "batch-1")

        # A second, adjusted batch lands while the quote remains published-ready.
        _, run = self.start_run(hearing, "v2")
        # With draft-1 accepted (and therefore superseded by its accepted
        # successor), v2 still clashes on the opening, the merged hours line
        # and the map line: three differences.
        self.assertEqual(len(run["diffs"]), 3)
        opening_diff = next(item for item in run["diffs"]
                             if item["candidate"]["revision_id"] == "draft-b2-1")
        self.assertEqual(opening_diff["baseline"]["revision_id"], accepted["id"])
        self.assertEqual(opening_diff["baseline"]["batch_id"], "batch-1")

        quotes = self.get(hearing, "tools/quotes")["quotes"]
        stored_quote = next(item for item in quotes if item["id"] == quote["id"])
        self.assertEqual(stored_quote["evidence"]["anchor"], frozen_anchor)
        self.assertEqual(stored_quote["evidence"]["basis"]["recognizer"], "northbank-offline-v1")

        new_preview = self.post(hearing, "preview", edition_plan)[1]
        citation = new_preview["sections"][0]["citations"][0]
        self.assertEqual(citation["basis"]["observation_id"], "obs-1")
        self.assertEqual(citation["basis"]["observation_batch_id"], "batch-1")
        self.assertEqual(citation["anchor"]["channel"], "floor")

        # Reopen the ledger from disk: edition snapshot and quote evidence persist.
        reopened = self.hearing()
        self.assertEqual(reopened.get(["editions", edition["id"]], "")[1], edition)
        reopened_quotes = reopened.get(["tools", "quotes"], "")[1]["quotes"]
        reopened_quote = next(item for item in reopened_quotes if item["id"] == quote["id"])
        self.assertEqual(reopened_quote["evidence"]["anchor"], frozen_anchor)
        review = reopened.get(["review"], "")[1]
        self.assertEqual(review["current_batch"], "batch-2")
        self.assertEqual(review["open_diffs"], 3)

    def test_repeated_adjustment_collides_against_lines_adopted_from_batch_two(self):
        adapter_a = ScriptedAdapter("adjustment-a", [
            row(100, 3000, "floor", "chair", "First wording.", 0.96),
        ])
        adapter_b = ScriptedAdapter("adjustment-b", [
            row(100, 3000, "floor", "chair", "First wording adjusted.", 0.96),
            row(10800, 11800, "floor", "chair", "New tail from batch two.", 0.94),
        ])
        adapter_c = ScriptedAdapter("adjustment-c", [
            row(100, 3000, "floor", "witness", "First wording adjusted.", 0.95),
        ])
        hearing = self.hearing(sources={"a": adapter_a, "b": adapter_b, "c": adapter_c})
        self.recognize_v1(hearing)  # batch-1 is the bundled v1 fixture
        _, run_b = self.start_run(hearing, "b")
        # batch-2 candidate draft-b2-1 collides with legacy draft-1 (text); adopt it.
        candidate = run_b["receipt"]["drafts"][0]
        adopted = self.post(hearing, f"review/{candidate}", {"action": "accept", **AUTHOR})[1]["revisions"][0]
        self.assertEqual(adopted["batch_id"], "batch-2")
        # Batch-3 changes the speaker on the same verified interval.  The
        # adopted batch-2 line and the still-open batch-1 draft both cover
        # it, so both collisions are queued.
        _, run_c = self.start_run(hearing, "c")
        self.assertEqual(len(run_c["diffs"]), 2)
        diff = next(item for item in run_c["diffs"]
                    if item["baseline"]["revision_id"] == adopted["id"])
        self.assertIn("speaker", diff["kinds"])
        self.assertEqual(diff["baseline"]["batch_id"], "batch-2")
        self.assertEqual(diff["candidate"]["batch_id"], "batch-3")
        legacy_diff = next(item for item in run_c["diffs"]
                           if item["baseline"]["revision_id"] == "draft-1")
        self.assertIn("speaker", legacy_diff["kinds"])


class BatchHTTPTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "hearing.sqlite"
        self.hearing = Hearing(self.database)
        self.server = HearingServer(("127.0.0.1", 0), self.hearing)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.03})
        self.thread.start()
        self.addCleanup(self.stop_server)

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def request(self, path, body=None):
        request = Request(f"http://127.0.0.1:{self.server.server_port}{path}")
        if body is not None:
            request = Request(request.full_url, json.dumps(body).encode(),
                               {"Content-Type": "application/json"})
        try:
            response = urlopen(request, timeout=4)
        except HTTPError as error:
            response = error
        with response:
            value = response.read()
            if response.headers.get_content_type() == "application/json":
                value = json.loads(value)
            return response.code, value

    def post(self, path, body, expected=200):
        status, payload = self.request(path, body)
        self.assertEqual(status, expected, payload)
        return payload

    def test_v2_batch_over_http_queue_and_asset(self):
        self.post("/recognize", {})
        # Reproduce the sentence-by-sentence verification of the merged
        # overlap: split draft-2 into two channel-specific lines and accept.
        split = self.post("/review/draft-2", {**AUTHOR, "action": "split", "parts": [
            {"start_ms": 3800, "end_ms": 5400, "speaker": "witness", "channel": "floor",
             "text": "Open until dusk."},
            {"start_ms": 4500, "end_ms": 6200, "speaker": "resident", "channel": "public",
             "text": "No, until nine."},
        ]}, 201)["revisions"]
        accepted_parts = [self.post(f"/review/{part['id']}", {"action": "accept", **AUTHOR}, 201)["revisions"][0]
                          for part in split]
        accepted = self.post("/review/draft-3", {"action": "accept", **AUTHOR}, 201)["revisions"][0]
        quote = self.post("/quotes", {"revision_id": accepted["id"], **AUTHOR}, 201)

        sources = self.request("/recognize/sources")[1]["sources"]
        self.assertIn("v2", [item["key"] for item in sources])
        v2 = next(item for item in sources if item["key"] == "v2")
        self.assertEqual(v2["recognizer"], "northbank-offline-v2")

        started = self.post("/recognize/batches", {"source": "v2", **AUTHOR}, 201)
        self.assertEqual(started["status"], "pending")
        # While pending the first batch is still fully readable over HTTP.
        old = self.request("/recognize/batches/batch-1")[1]
        self.assertEqual(len(old["observations"]), 4)
        self.assertEqual(self.request("/review")[1]["batches"][0]["status"], "complete")

        run = self.post(f"/recognize/batches/{started['id']}/run", {})
        self.assertEqual(run["batch"]["status"], "complete")
        self.assertEqual(len(run["diffs"]), 4)
        speaker_diff = next(item for item in run["diffs"] if "speaker" in item["kinds"])
        self.assertEqual(speaker_diff["baseline"]["revision_id"], accepted["id"])
        self.assertEqual(speaker_diff["candidate"]["speaker"], "chair")
        # Every sentence the editor verified via the split is the baseline for
        # one of the segmentation clashes.
        baseline_ids = {item["baseline"]["revision_id"] for item in run["diffs"]}
        for verified in accepted_parts:
            self.assertIn(verified["id"], baseline_ids)
        self.assertIn("draft-1", baseline_ids)

        queue = self.request("/review/diffs?status=open")[1]
        self.assertEqual(queue["counts"]["open"], 4)
        self.post(f"/review/diffs/{speaker_diff['id']}/resolve",
                  {"action": "take_new", **AUTHOR}, 200)
        self.assertEqual(self.request("/review/diffs?status=open")[1]["counts"]["open"], 3)

        quotes = self.request("/tools/quotes")[1]["quotes"]
        stored = next(item for item in quotes if item["id"] == quote["id"])
        self.assertEqual(stored["evidence"]["basis"]["observation_id"], "obs-3")
        self.assertEqual(stored["evidence"]["basis"]["observation_batch_id"], "batch-1")

        status, asset = self.request("/workbench/assets/batches.js")
        self.assertEqual(status, 200)
        self.assertIn(b"batchesView", asset)
        status, page = self.request("/workbench")
        self.assertEqual(status, 200)
        self.assertIn(b"app.js", page)


if __name__ == "__main__":
    unittest.main()
