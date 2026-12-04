# HearingProof

HearingProof is a local HTTP workbench for preparing a transcript of the synthetic North Bank path hearing. Recognition proposes observations from a checked-in two-channel recording. An editor can inspect the audio, reject doubtful suggestions, split overlapping speakers, correct words and timing, and record the reason for each review. An edition cites only the selected accepted text and retains the evidence that supported publication.

## Run with Python 3.12

The service and tests use the standard library. No network dependency, model, or key is required. From this directory:

```sh
python3 -m hearingproof.service --db var/hearing.sqlite --port 8745
```

From another terminal, run this once against an empty database:

```sh
python3 -m examples.replay
```

The demo prints two quotes with different speakers and channels even though both came from the same merged recognition observation. You can listen to the entire synthesized recording at http://127.0.0.1:8745/recording.wav and to a single channel at http://127.0.0.1:8745/clip?start_ms=4500&end_ms=5400&channel=public.

```sh
python3 -m unittest discover -s tests -v
```

## Browser workbench

Open http://127.0.0.1:8745/workbench on the same machine and enter an editor name. The
Review page loads the checked-in recognition suggestions and lets you listen, revise,
split and accept each line. Accepted lines can be selected as publication excerpts or
challenged through the objection tool. Editions supports saved drafts, previews,
publication, and comparison of committed versions.

Use Listen for per-channel waveforms and levels, Notebook for listening points, and
Playlists to replay chosen audio ranges in order. Session plan manages the running
order and speaker directory. Queue maintains editorial work independently of transcript
acceptance. Glossary highlights spelling variants for listening, and the report tabs
show evidence history, coverage, activity, and printable review worksheets. The
worksheet CSV identifies the ledger revision used to build the report.

## HTTP workflow

| Method and path | Input and result |
| --- | --- |
| GET /recording | Recording hash, duration, sample rate, channel names |
| GET /recording.wav | The complete stereo WAV |
| GET /clip | Pass start_ms, end_ms and channel in the query. Returns a mono WAV for that interval. |
| POST /recognize | Send an empty object. Returns accepted-for-review draft IDs and withheld observation IDs. Repeated calls replay the stored outcome. |
| GET /review | Read the original model observations, the speaker roster and all human revision history. |
| POST /review/{revision_id} | Send an action of accept, reject or split. Always include actor and reason. Accept may correct text, speaker, channel, start_ms and end_ms; split requires those five fields for each object in parts. |
| POST /objections | Send revision_id of an active accepted revision, claim, actor and reason. |
| GET /objections | List objections and decisions. |
| POST /objections/{objection_id}/resolve | Send actor and reason with action dismiss or uphold. Uphold also needs a correction object with at least one changed editorial field. |
| POST /quotes | Send revision_id of an eligible accepted revision, actor, reason, and optionally start/end Unicode code-point offsets. Offsets describe a half-open interval in the accepted text. |
| POST /preview | Send title and sections, an ordered array of objects with title and ordered quote_ids. Returns composed quotes and expected_revision. |
| POST /editions | Send the same plan as preview with actor and reason. Pass expected_revision from the preview for an optimistic commit guard. |
| GET /editions | List committed editions. |
| GET /editions/{edition_id} | Return the committed JSON snapshot and its citation evidence. Suffix the ID with .txt for plain text. |

Times are nonnegative integer milliseconds with half-open endpoints. A quote can select a substring. Its audio timecode covers the parent accepted editorial segment. The recognition adapter does not supply word timestamps. When a model marks a draft as overlapping, the editor may split it across channels or reject it before creating any quote. Splits create pending parts, each with the original observation ID and its own interval, channel and speaker. Call accept for each part the editor confirms. Same-channel parts of a split may touch at their endpoints.

Recognition suggestions below 0.70 or without a roster speaker remain visible in raw evidence and produce no draft. An open objection blocks a quote from selection or fresh publication. An upheld objection retires the accepted revision and supplies a new one. Existing quotes continue to point to their selected historical revision and must be selected again for a new publication from its successor. Previously published editions retain their original content and supporting evidence.

The local adapter implements the Recognizer protocol in hearingproof/recognition.py. To swap it, construct Hearing with an adapter instance. The included adapter returns deterministic observations paired by hash to the bundled WAV, including a deliberate merge and a withheld hypothesis. The recording uses synthesized voices for fictional participants. The local service binds only to loopback and the editable API is intended for a trusted workstation.
