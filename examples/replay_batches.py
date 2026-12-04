"""Drive the recognition-batch replacement workflow over HTTP.

Runs against an already running HearingProof instance (see README):

    python3 -m hearingproof.service --db var/hearing.sqlite --port 8745
    python3 -m examples.replay_batches

It first builds the same sentence-verified state as ``examples.replay``
(split the merged overlap, accept both parts, quote and publish), then starts
the adjusted ``v2`` recognition batch while the first batch stays queryable,
runs it, prints the collision differences, resolves one and re-checks that the
published quote still carries its original listening evidence.
"""
import argparse
import json
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8745")
    args = parser.parse_args()
    issuer = {"actor": "Batch demo editor", "reason": "Checked every line against the synth audio"}

    def call(method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = Request(args.url.rstrip("/") + path, data,
                          {"Content-Type": "application/json"} if data else {})
        if method != "GET":
            request.method = method
        with urlopen(request, timeout=5) as response:
            return json.load(response)

    def post(path, body):
        return call("POST", path, body)

    def get(path):
        return call("GET", path)

    post("/recognize", {})
    split = post("/review/draft-2", {**issuer, "action": "split", "parts": [
        {"start_ms": 3800, "end_ms": 5400, "speaker": "witness", "channel": "floor",
         "text": "Open until dusk."},
        {"start_ms": 4500, "end_ms": 6200, "speaker": "resident", "channel": "public",
         "text": "No, until nine."},
    ]})["revisions"]
    quote_ids = []
    for part in split:
        accepted = post(f"/review/{part['id']}", {**issuer, "action": "accept"})["revisions"][0]
        quote_ids.append(post("/quotes", {**issuer, "revision_id": accepted["id"]})["id"])
    plan = {"title": "North Bank path", "sections": [{"title": "Closing hours", "quote_ids": quote_ids}]}
    preview = post("/preview", plan)
    edition = post("/editions", {**issuer, **plan, "expected_revision": preview["expected_revision"]})
    print(f"Published {edition['id']} with {len(quote_ids)} verified quotes.")

    # Start the replacement batch; it is pending and changes nothing yet.
    batch = post("/recognize/batches", {"source": "v2", **issuer,
                                        "reason": "Adjusted speaker model and re-segmentation"})
    print(f"Started {batch['id']} ({batch['status']}) from {batch['recognizer']}.")
    previous = get("/recognize/batches/batch-1")
    print(f"Previous batch still queryable: {len(previous['observations'])} observations, "
          f"{len(previous['revisions'])} drafts.")

    run = post(f"/recognize/batches/{batch['id']}/run", {})
    print(f"Batch {run['batch']['id']} complete: {len(run['diffs'])} collision differences, "
          f"{len(run['uncovered_drafts'])} uncovered candidates.")
    for diff in run["diffs"]:
        old, new = diff["baseline"], diff["candidate"]
        print(f"  {diff['id']} {','.join(diff['kinds']):28s} "
              f"old {old['revision_id']} {old['speaker']} {old['start_ms']}-{old['end_ms']} {old['channel']}"
              f"  <->  new {new['revision_id']} {new['speaker']} {new['start_ms']}-{new['end_ms']} {new['channel']}")

    speaker_diff = next(diff for diff in run["diffs"] if "speaker" in diff["kinds"])
    decision = post(f"/review/diffs/{speaker_diff['id']}/resolve",
                    {**issuer, "action": "keep_baseline",
                     "reason": "Listened: the public-channel map line is the resident."})
    print(f"Resolved {decision['id']} as {decision['resolution']['action']}.")

    quotes = get("/tools/quotes")["quotes"]
    for quote in quotes:
        if quote["id"] in quote_ids:
            evidence = quote["evidence"]["basis"]
            anchor = quote["evidence"]["anchor"]
            print(f"Quote {quote['id']} keeps evidence {evidence['observation_id']} "
                  f"({evidence['recognizer']}, {evidence['observation_batch_id']}) "
                  f"at {anchor['from']}-{anchor['to']} {anchor['channel']}.")
    print("Batch workflow demo complete. Open the workbench at", args.url + "/workbench#diffs")


if __name__ == "__main__":
    main()
