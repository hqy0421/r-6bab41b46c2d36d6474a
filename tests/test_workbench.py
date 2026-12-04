from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from urllib.parse import urlencode

from hearingproof.service import Hearing
from hearingproof.storage.ledger import RuleError


class WorkbenchAPITest(TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "hearing.sqlite"
        self.hearing = Hearing(self.path)

    def request(self, path, **query):
        return self.hearing.get(path.split("/"), urlencode(query))[1]

    def send(self, path, **body):
        return self.hearing.post(path.split("/"), body)[1]

    def accept(self):
        self.send("recognize")
        row = self.send("review/draft-1", action="accept", text="Old Bank report",
                        actor="Editorial", reason="Listened to original")
        return row["revisions"][0]

    def test_waveform_uses_distinct_channels_and_sample_edges(self):
        data = self.request("listen/waveform", start_ms=4500, end_ms=4800, bins=17)
        self.assertEqual(len(data["channels"]["floor"]), 17)
        self.assertNotEqual(data["channels"]["floor"], data["channels"]["public"])
        self.assertEqual(data["frame_edges"][0], data["sample_rate"] * 4500 // 1000)
        self.assertEqual(data["frame_edges"][-1], data["sample_rate"] * 4800 // 1000)
        with self.assertRaises(RuleError):
            self.request("listen/waveform", start_ms=4800, end_ms=4500)

    def test_agenda_bookmarks_and_playlists_survive_reopen(self):
        speaker = self.send("tools/speakers", id="guest", name="Guest", role="Access adviser", actor="Laura")
        topic = self.send("tools/agenda", start_ms=200, end_ms=400, channel="floor",
                          title="Opening", description="Set the context", actor="Laura", lead=speaker["id"])
        note = self.send("tools/notebook", start_ms=200, end_ms=400, channel="floor",
                         title="First minute", note="Check the title", kind="Listen again", actor="Laura")
        clip = {key: note[key] for key in ("start_ms", "end_ms", "channel", "title")}
        result = self.send("tools/playlists", title="Review earlier", clips=[clip], actor="Laura")
        self.hearing = Hearing(self.path)
        self.assertEqual(self.request("tools/agenda")["topics"][0]["lead_name"], "Guest")
        self.assertEqual(self.request("tools/notebook", q="Laura")["entries"][0]["id"], note["id"])
        self.assertEqual(self.request("tools/playlists")["playlists"][0]["duration_ms"], 200)
        with self.assertRaises(RuleError):
            self.send(f"tools/playlists/{result['id']}", action="remove", generation=0)
        removed = self.send(f"tools/agenda/{topic['id']}", action="remove", generation=1)
        self.assertTrue(removed["removed"])

    def test_glossary_queue_and_worksheet_keep_editorial_facts_distinct(self):
        row = self.accept()
        term = self.send("tools/glossary", preferred="North Bank", variants=["Old Bank"],
                         basis="Official meeting agenda", actor="Laura")
        assignment = self.send("tools/assignments", revision_id=row["id"], editor="Jess",
                               kind="Check spelling", details="Verify precise wording", actor="Laura")
        matches = self.request("tools/glossary")["matches"]
        self.assertEqual(matches[0]["term"], term["id"])
        self.assertEqual(matches[0]["found"], "Old Bank")
        self.assertEqual(matches[0]["text_end"], 8)
        result = self.request("tools/worksheet", stage="accepted", end_ms=row["start_ms"] + 200)
        selected = result["rows"][0]
        self.assertEqual(selected["id"], row["id"])
        self.assertEqual(selected["context_end_ms"], row["start_ms"] + 200)
        self.assertEqual(self.request("tools/activity")["editors"][0]["accepted_revisions"], 1)
        self.send(f"tools/assignments/{assignment['id']}", revision_id=row["id"], editor="Jess",
                  kind="Check spelling", stage="Done", details="Compared agenda", generation=1, actor="Laura")
        with self.assertRaises(RuleError) as error:
            self.request("tools/worksheet.csv", expected_revision=result["revision"])
        self.assertEqual(error.exception.status, 409)
        self.assertEqual(self.request("tools/assignments")["workload"], {})

    def test_draft_remains_internal_and_exposes_ineligible_quote(self):
        row = self.accept()
        quote = self.send("quotes", revision_id=row["id"], actor="Laura", reason="Opening context")
        draft = self.send("tools/edition-drafts", title="Draft edition", actor="Laura",
                          sections=[{"title": "Opening", "quote_ids": [quote["id"]]}])
        self.assertEqual(self.request("editions")["editions"], [])
        self.send("objections", revision_id=row["id"], actor="Jess", reason="Needs checking", claim="Wrong word")
        self.hearing = Hearing(self.path)
        checked = self.request("tools/edition-drafts")["drafts"][0]
        self.assertEqual(checked["id"], draft["id"])
        self.assertEqual(checked["issues"][0]["reason"], "Open objection")
        with self.assertRaises(RuleError):
            self.send("preview", title="Draft edition", sections=draft["sections"])
