"""Drive an already running, empty HearingProof instance through public HTTP."""
import argparse
import json
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8745")
    args = parser.parse_args()
    issuer = {"actor": "Demo editor", "reason": "Checked the two synthetic audio channels"}

    def post(path, body):
        request = Request(args.url.rstrip("/") + path, json.dumps(body).encode(),
                          {"Content-Type": "application/json"})
        with urlopen(request, timeout=5) as response:
            return json.load(response)

    post("/recognize", {})
    split = post("/review/draft-2", {**issuer, "action": "split", "parts": [
        {"start_ms": 3800, "end_ms": 5400, "speaker": "witness", "channel": "floor", "text": "Open until dusk."},
        {"start_ms": 4500, "end_ms": 6200, "speaker": "resident", "channel": "public", "text": "No, until nine."},
    ]})
    quote_ids = []
    for part in split["revisions"]:
        accepted = post(f"/review/{part['id']}", {**issuer, "action": "accept"})["revisions"][0]
        quote_ids.append(post("/quotes", {**issuer, "revision_id": accepted["id"]})["id"])
    plan = {"title": "North Bank path", "sections": [{"title": "Closing hours", "quote_ids": quote_ids}]}
    preview = post("/preview", plan)
    edition = post("/editions", {**issuer, **plan, "expected_revision": preview["expected_revision"]})
    with urlopen(args.url.rstrip("/") + f"/editions/{edition['id']}.txt", timeout=5) as response:
        print(response.read().decode("utf-8"), end="")


if __name__ == "__main__":
    main()
