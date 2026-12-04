import concurrent.futures
import io
import json
import struct
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from hearingproof.service import Hearing, HearingServer


AUTHOR = {"actor": "Test editor", "reason": "Checked the synthetic audio"}


class BrokenAdapter:
    name = "fault-fixture"

    def recognize(self, recording):
        yield {"start_ms": 0, "end_ms": 100, "channel": "floor", "speaker": "chair",
               "text": "First", "confidence": 0.9}
        yield {"start_ms": 100, "end_ms": recording.duration + 1, "channel": "floor",
               "speaker": "chair", "text": "Outside recording", "confidence": 0.9}


class HearingHTTPTest(unittest.TestCase):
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
            request = Request(request.full_url, json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            response = urlopen(request, timeout=4)
        except HTTPError as error:
            response = error
        with response:
            value = response.read()
            if response.headers.get_content_type() == "application/json":
                value = json.loads(value)
            return response.code, value

    def post(self, path, body, expected=201):
        status, payload = self.request(path, body)
        self.assertEqual(status, expected, payload)
        return payload

    def recognize(self):
        return self.post("/recognize", {}, 200)

    def accept(self, ident, **fields):
        return self.post(f"/review/{ident}", {"action": "accept", **AUTHOR, **fields})["revisions"][0]

    def quotation(self, row, **fields):
        return self.post("/quotes", {"revision_id": row["id"], **AUTHOR, **fields})

    def plan(self, *quotes):
        return {"title": "North Bank minutes", "sections": [
            {"title": "Public testimony", "quote_ids": [quote["id"] for quote in quotes]}]}

    def split_body(self):
        return {"action": "split", **AUTHOR, "parts": [
            {"start_ms": 3800, "end_ms": 5400, "channel": "floor", "speaker": "witness", "text": "Open until dusk."},
            {"start_ms": 4500, "end_ms": 6200, "channel": "public", "speaker": "resident", "text": "No, until nine."},
        ]}

    def test_two_audible_channels_overlap(self):
        metadata = self.request("/recording")[1]
        self.assertEqual(metadata["duration_ms"], 12000)
        clips = []
        for channel in ("floor", "public"):
            status, pcm = self.request(f"/clip?start_ms=4500&end_ms=4800&channel={channel}")
            self.assertEqual(status, 200)
            with wave.open(io.BytesIO(pcm)) as audio:
                self.assertEqual((audio.getnchannels(), audio.getframerate(), audio.getnframes()), (1, 16000, 4800))
                clips.append([row[0] for row in struct.iter_unpack("<h", audio.readframes(4800))])
        self.assertNotEqual(clips[0], clips[1])
        self.assertGreater(sum(abs(a) > 260 and abs(b) > 260 for a, b in zip(*clips)), 50)
        self.assertEqual(self.request("/clip?start_ms=20&end_ms=20&channel=floor")[0], 422)
        self.assertEqual(self.request("/clip?start_ms=0&end_ms=1&channel=missing")[0], 422)

    def test_suggest_refuse_and_replay_idempotently(self):
        response = self.recognize()
        self.assertEqual(response["drafts"], ["draft-1", "draft-2", "draft-3"])
        self.assertEqual(response["withheld"], ["obs-4"])
        review = self.request("/review")[1]
        self.assertEqual(review["observations"][-1]["flags"], ["low_confidence", "unknown_speaker"])
        self.assertEqual(response, self.recognize())
        self.assertEqual(review, self.request("/review")[1])
        self.post("/review/draft-2", {"action": "accept", **AUTHOR}, 409)
        self.post("/quotes", {"revision_id": "draft-1", **AUTHOR}, 409)

    def test_adapter_failure_rolls_back_partial_results(self):
        self.hearing.adapter = BrokenAdapter()
        self.post("/recognize", {}, 502)
        review = self.request("/review")[1]
        self.assertEqual((review["revision"], review["observations"], review["revisions"]), (0, [], []))

    def test_split_retains_original_and_publishes_two_attributions(self):
        self.recognize()
        before = self.request("/review")[1]["observations"]
        bad = self.split_body()
        bad["parts"][1]["channel"] = "floor"
        self.post("/review/draft-2", bad, 422)
        self.assertEqual(len(self.request("/review")[1]["revisions"]), 3)
        split = self.post("/review/draft-2", self.split_body())["revisions"]
        revised = [self.accept(row["id"]) for row in split]
        quotes = [self.quotation(row) for row in revised]
        edition = self.post("/editions", {**self.plan(quotes[1], quotes[0]), **AUTHOR})
        resident, witness = edition["sections"][0]["citations"]
        self.assertEqual((resident["speaker"]["id"], resident["anchor"]["channel"], resident["anchor"]["from"]),
                         ("resident", "public", "00:00:04.500"))
        self.assertEqual((witness["speaker"]["id"], witness["anchor"]["channel"], witness["anchor"]["to"]),
                         ("witness", "floor", "00:00:05.400"))
        self.assertEqual({item["basis"]["observation_id"] for item in (resident, witness)}, {"obs-2"})
        review = self.request("/review")[1]
        self.assertEqual(before, review["observations"])
        root = next(row for row in review["revisions"] if row["id"] == "draft-2")
        self.assertFalse(root["active"])
        self.assertEqual(root["successors"], [row["id"] for row in split])
        status, text = self.request(f"/editions/{edition['id']}.txt")
        self.assertEqual(status, 200)
        self.assertIn(b"North Bank resident [00:00:04.500", text)

    def test_objection_invalidates_old_plan_and_preserves_old_edition(self):
        self.recognize()
        row = self.accept("draft-3")
        quote = self.quotation(row)
        plan = self.plan(quote)
        edition = self.post("/editions", {**plan, **AUTHOR})
        objection = self.post("/objections", {"revision_id": row["id"], "claim": "Exhibit title", **AUTHOR})
        self.post("/preview", plan, 409)
        resolve = f"/objections/{objection['id']}/resolve"
        self.post(resolve, {"action": "uphold", "correction": {"end_ms": 12000}, **AUTHOR}, 422)
        self.assertEqual(self.request("/objections")[1]["objections"][0]["status"], "open")
        decision = self.post(resolve, {**AUTHOR, "action": "uphold",
                                      "correction": {"text": "The map is Exhibit Seven."}}, 200)["decision"]
        self.post("/preview", plan, 409)
        new_quote = self.post("/quotes", {"revision_id": decision["replacement_id"], **AUTHOR})
        preview = self.post("/preview", self.plan(new_quote), 200)
        citation = preview["sections"][0]["citations"][0]
        self.assertEqual(citation["basis"]["decisions"][0]["objection_id"], objection["id"])
        self.assertEqual(self.request(f"/editions/{edition['id']}")[1], edition)
        self.assertEqual(self.request("/editions")[1]["editions"][0]["id"], edition["id"])

    def test_concurrent_accept_only_forks_with_explicit_split(self):
        self.recognize()
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            joined = list(pool.map(lambda text: self.request("/review/draft-1", {
                "action": "accept", "text": text, **AUTHOR})[0], ("Version one.", "Version two.")))
        self.assertEqual(sorted(joined), [201, 409])
        stored = self.request("/review")[1]["revisions"]
        self.assertEqual(len([row for row in stored if row["status"] == "accepted"]), 1)

    def test_edition_snapshot_and_optional_revision_guard_survive_reopen(self):
        self.recognize()
        row = self.accept("draft-1", text="Élan 🗨 North Bank")
        quote = self.quotation(row, start=5, end=6)
        self.assertEqual(quote["excerpt"], "🗨")
        plan = self.plan(quote)
        before = self.post("/preview", plan, 200)
        self.accept("draft-3")
        self.post("/editions", {**plan, **AUTHOR, "expected_revision": before["expected_revision"]}, 409)
        after = self.post("/preview", plan, 200)
        edition = self.post("/editions", {**plan, **AUTHOR, "expected_revision": after["expected_revision"]})
        fresh = Hearing(self.database)
        self.assertEqual(fresh.get(["editions", edition["id"]], "")[1], edition)
        self.assertEqual(fresh.get(["review"], "")[1], self.request("/review")[1])

    def test_rejection_and_objection_dismissal_have_separate_effects(self):
        self.recognize()
        rejected = self.post("/review/draft-3", {"action": "reject", **AUTHOR})["revisions"][0]
        self.post("/quotes", {"revision_id": rejected["id"], **AUTHOR}, 409)
        row = self.accept("draft-1")
        objection = self.post("/objections", {"revision_id": row["id"], "claim": "Check floor mic", **AUTHOR})
        self.post("/quotes", {"revision_id": row["id"], **AUTHOR}, 409)
        self.post(f"/objections/{objection['id']}/resolve", {"action": "dismiss", **AUTHOR}, 200)
        quote = self.quotation(row)
        citation = self.post("/preview", self.plan(quote), 200)["sections"][0]["citations"][0]
        self.assertEqual(citation["basis"]["decisions"][0]["action"], "dismiss")


if __name__ == "__main__":
    unittest.main()
