import argparse
import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .audio import playlists, recognition
from .edition import drafts, publication
from .review import assignments, batches, dispute, editorial, terminology, worksheet
from .storage.ledger import Ledger, RuleError, require
from .audio.recording import Recording
from .storage import agenda, notebook
from .web import requests, resources


FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
MAX_BODY = 512 * 1024


class Hearing:
    def __init__(self, database, fixtures=FIXTURES, adapter=None, sources=None):
        self.recording = Recording(fixtures / "northbank.wav", ("floor", "public"))
        self.adapter = adapter if adapter is not None else recognition.FixtureRecognizer(fixtures / "recognition.json")
        initial = {
            "hearing_id": "northbank-path", "recording_sha256": self.recording.digest,
            "speakers": {"chair": "Chair", "witness": "Access witness", "resident": "North Bank resident"},
            "serial": 0, "run": None, "observations": {}, "revisions": {}, "successors": {},
            "disputes": {}, "quotes": {}, "editions": {},
            "batches": {}, "diff_items": {}, "batch_serial": 0, "current_batch": None,
        }
        self.ledger = Ledger(database, initial)
        # Bring ledgers created by the baseline build up to the batch era.
        with self.ledger.change() as (_revision, state):
            batches.migrate_state(state)
        _, state = self.ledger.read()
        if state["recording_sha256"] != self.recording.digest:
            raise ValueError("Database belongs to a different recording")
        # Named recognition sources usable for replacement batches.  The
        # "default" source is the adapter used by the legacy POST /recognize
        # and is resolved live so swapping Hearing.adapter takes effect.
        self.sources = {"default": self.adapter}
        second_fixture = fixtures / "recognition-v2.json"
        if second_fixture.exists():
            self.sources["v2"] = recognition.FixtureRecognizer(
                second_fixture, name="northbank-offline-v2")
        if sources:
            self.sources.update(sources)

    def source_adapter(self, key):
        if key == "default":
            return self.adapter
        adapter = self.sources.get(key)
        if adapter is not None:
            return adapter
        for candidate in self.sources.values():  # also accept recognizer name
            if getattr(candidate, "name", None) == key:
                return candidate
        return None

    def start_and_run_batch(self, state, body):
        source_key = body.get("source") or "default"
        adapter = self.source_adapter(source_key)
        if adapter is None:
            raise RuleError(f"Unknown recognition source {source_key!r}", 404)
        batch = batches.start_batch(state, source_key, adapter.name, body)
        result = batches.run_batch(state, self.recording, batch["id"], adapter,
                                   recognition.ingest_batch)
        return 200, result, None

    def get(self, parts, query):
        if parts[:1] == ["workbench"]:
            return resources.resource(parts)
        if len(parts) == 2 and parts[0] == "listen":
            return 200, requests.audio_view(parts, self.recording, query), None
        if not parts:
            return 200, {"hearing": "North Bank path", "recording": "/recording",
                         "review": "/review", "objections": "/objections", "editions": "/editions",
                         "workbench": "/workbench"}, None
        if parts == ["recording"]:
            return 200, self.recording.describe(), None
        if parts == ["recording.wav"]:
            return 200, self.recording.path.read_bytes(), "audio/wav"
        if parts == ["clip"]:
            args = parse_qs(query, keep_blank_values=True)
            if set(args) != {"start_ms", "end_ms", "channel"} or any(len(vals) != 1 for vals in args.values()):
                raise RuleError("A clip needs start_ms, end_ms, and channel")
            try:
                start, end = (int(args[name][0]) for name in ("start_ms", "end_ms"))
            except ValueError as error:
                raise RuleError("Clip boundaries must be integer milliseconds") from error
            return 200, self.recording.clip(start, end, args["channel"][0]), "audio/wav"

        revision, state = self.ledger.read()
        if parts in (["tools", "worksheet"], ["tools", "worksheet.csv"]):
            params = requests.query_values(query)
            expected = params.get("expected_revision")
            if expected is not None and expected != str(revision):
                raise RuleError("The hearing changed. Generate a fresh worksheet before exporting.", 409)
            report = worksheet.worksheet(state, self.recording, params, revision)
            if parts[1].endswith(".csv"):
                return 200, worksheet.sheet_csv(report), "text/csv; charset=utf-8"
            return 200, report, None
        if parts[:1] == ["tools"]:
            return 200, requests.editorial_view(parts, state, self.recording, query), None
        if parts == ["review"]:
            payload = editorial.read_review(state)
            payload.update(batches.list_batches(state))
            return 200, {"revision": revision, **payload}, None
        if parts == ["recognize", "sources"]:
            return 200, {"sources": [{"key": key, "recognizer": adapter.name}
                                     for key, adapter in self.sources.items()]}, None
        if parts == ["recognize", "batches"]:
            return 200, batches.list_batches(state), None
        if len(parts) == 3 and parts[:2] == ["recognize", "batches"]:
            return 200, batches.batch_detail(state, parts[2]), None
        if parts == ["review", "diffs"]:
            return 200, batches.diffs_view(state, requests.query_values(query)), None
        if parts == ["objections"]:
            return 200, {"objections": list(state["disputes"].values())}, None
        if parts == ["editions"]:
            return 200, {"editions": [{"id": row["id"], "title": row["title"], "actor": row["actor"]}
                                     for row in state["editions"].values()]}, None
        if len(parts) == 2 and parts[0] == "editions":
            name = parts[1]
            plain = name.endswith(".txt")
            edition = require(state["editions"], name.removesuffix(".txt"), "edition")
            if plain:
                return 200, publication.edition_text(edition).encode("utf-8"), "text/plain; charset=utf-8"
            return 200, edition, None
        raise RuleError("Unknown endpoint", 404)

    def post(self, parts, body):
        if parts == ["preview"]:
            revision, state = self.ledger.read()
            return 200, {"expected_revision": revision, **publication.preview(state, body)}, None
        with self.ledger.change() as (revision, state):
            if parts == ["tools", "notebook"]:
                return 201, notebook.add_entry(state, self.recording, body), None
            if len(parts) == 3 and parts[:2] == ["tools", "notebook"]:
                return 200, notebook.change_entry(state, self.recording, parts[2], body), None
            if parts == ["tools", "speakers"]:
                return 200, agenda.speaker_profile(state, body), None
            if len(parts) in (2, 3) and parts[0] == "tools":
                key = parts[1]
                ident = parts[2] if len(parts) == 3 else None
                if key == "playlists":
                    return 200, playlists.store(state, self.recording, body, ident), None
                if key == "edition-drafts":
                    return 200, drafts.store(state, body, ident), None
                if key == "agenda":
                    return 200, agenda.save_topic(state, self.recording, body, ident), None
                if key == "assignments":
                    return 200, assignments.store(state, body, ident), None
                if key == "glossary":
                    return 200, terminology.store_term(state, body, ident), None
            if parts == ["recognize"]:
                if (body.get("new_batch") or body.get("start_batch") or body.get("replace")
                        or body.get("batch") or body.get("source")):
                    # A recognition request naming a replacement batch goes
                    # through the versioned batch pipeline (start + run now).
                    return self.start_and_run_batch(state, body)
                result = recognition.recognize(state, self.recording, self.adapter)
                batches.ensure_legacy_batch(state, result)
                return 200, result, None
            if parts == ["recognize", "batches"]:
                source_key = body.get("source") or "default"
                adapter = self.source_adapter(source_key)
                if adapter is None:
                    raise RuleError(f"Unknown recognition source {source_key!r}", 404)
                batch = batches.start_batch(state, source_key, adapter.name, body)
                if body.get("run"):
                    result = batches.run_batch(state, self.recording, batch["id"], adapter,
                                               recognition.ingest_batch)
                    return 200, result, None
                return 201, batch, None
            if len(parts) == 4 and parts[:2] == ["recognize", "batches"] and parts[3] == "run":
                batch_id = parts[2]
                batch = require(state["batches"], batch_id, "recognition batch")
                adapter = self.source_adapter(batch["source"])
                if adapter is None:
                    raise RuleError("The recognition source for this batch is not configured", 502)
                result = batches.run_batch(state, self.recording, batch_id, adapter,
                                          recognition.ingest_batch)
                return 200, result, None
            if len(parts) == 4 and parts[0] == "review" and parts[1] == "diffs" and parts[3] == "resolve":
                return 200, batches.resolve_diff(state, parts[2], body), None
            if len(parts) == 2 and parts[0] == "review":
                rows = editorial.edit(state, self.recording, parts[1], body)
                return 201, {"revisions": rows}, None
            if parts == ["objections"]:
                return 201, dispute.file_objection(state, body), None
            if len(parts) == 3 and parts[0] == "objections" and parts[2] == "resolve":
                return 200, dispute.resolve(state, self.recording, parts[1], body), None
            if parts == ["quotes"]:
                return 201, publication.quote(state, body), None
            if parts == ["editions"]:
                return 201, publication.publish(state, revision, body), None
            raise RuleError("Unknown endpoint", 404)


class HearingServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, hearing):
        self.hearing = hearing
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.handle_request(False)

    def do_POST(self):
        self.handle_request(True)

    def read_body(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as error:
            raise RuleError("Invalid content length", 400) from error
        if not 0 <= length <= MAX_BODY:
            raise RuleError("Request body exceeds the supported size", 413)
        if not length:
            return {}
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeError, ValueError) as error:
            raise RuleError("Expected a UTF-8 JSON object", 400) from error
        if not isinstance(body, dict):
            raise RuleError("Expected a JSON object", 400)
        return body

    def handle_request(self, writing):
        try:
            target = urlsplit(self.path)
            parts = target.path.strip("/").split("/") if target.path.strip("/") else []
            if writing:
                result = self.server.hearing.post(parts, self.read_body())
            else:
                result = self.server.hearing.get(parts, target.query)
        except RuleError as error:
            result = error.status, {"error": str(error)}, None
        except Exception:
            logging.exception("Hearing request failed")
            result = 500, {"error": "Hearing service could not handle the request"}, None
        status, payload, content_type = result
        if content_type is None:
            content_type = "application/json; charset=utf-8"
            payload = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        if content_type.startswith("text/html"):
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(payload)


def main():
    parser = argparse.ArgumentParser(description="HearingProof editorial HTTP service")
    parser.add_argument("--db", type=Path, default=Path("var/hearing.sqlite"))
    parser.add_argument("--port", type=int, default=8745)
    args = parser.parse_args()
    with HearingServer(("127.0.0.1", args.port), Hearing(args.db)) as server:
        print(f"HearingProof on http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
