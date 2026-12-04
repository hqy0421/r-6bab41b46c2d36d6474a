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

A second driver exercises repeated recognition replacement end to end: it builds the same verified state, starts the bundled adjusted `v2` batch while the first batch stays queryable, runs it, prints the collision differences and resolves one, then re-checks that the published quotes still carry their original listening evidence:

```sh
python3 -m examples.replay_batches --url http://127.0.0.1:8745
```

```sh
python3 -m unittest discover -s tests -v
```

## Browser workbench

Open http://127.0.0.1:8745/workbench on the same machine and enter an editor name. The
Review page loads the checked-in recognition suggestions and lets you listen, revise,
split and accept each line. Accepted lines can be selected as publication excerpts or
challenged through the objection tool. Editions supports saved drafts, previews,
publication, and comparison of committed versions.

The **Batch diffs** page (`#diffs`) manages recognition replacement. Start a new
batch from any configured recognizer source (the bundled `v2` fixture is an adjusted
re-segmentation of the same recording) as a pending batch, or start and run it at
once. While a batch is pending, Review and the batch browser still show every earlier
batch's candidates, observations and audio. When a run finishes, the page queues
collision differences between new candidates and the active old lines on the same
original audio — speaker, channel, segmentation and wording changes — with both sides
playable and linkable into Review. Regions no old line covers appear as ordinary
pending candidates and can be reviewed immediately. Each difference records a
keep-old / take-new decision with the editor's name and listening note; the decision
never rewrites the old verified line, and adopting a new candidate still goes through
the normal accept/correct/split workflow on Review. The Review grid has a recognition
batch filter, and every revision inspector shows its batch provenance; opening a
difference's side jumps to the matching Review card and opens its inspector.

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
| POST /recognize | Send an empty object for the original single-shot recognition (batch-1). Returns accepted-for-review draft IDs and withheld observation IDs. Repeated calls replay the stored outcome. A body containing `source`, `new_batch`, `start_batch`, `replace` or `batch` instead starts (and runs immediately through) the named batch pipeline. |
| GET /recognize/sources | Configured recognizer sources: the live adapter (`default`) plus bundled fixture sources such as `v2` (`northbank-offline-v2`). |
| POST /recognize/batches | Send `source` (key or recognizer name; defaults to the live adapter), optional `actor` and `reason`, and `run: true` to execute immediately. Without `run` creates a `pending` batch (`batch-N`) with no results; with `run` returns the batch receipt, collision `diffs` and `uncovered_drafts`. |
| GET /recognize/batches | List all batches with status, counts and the current batch, plus `open_diffs`. |
| GET /recognize/batches/{batch_id} | Batch summary plus its observations, reviewable revisions (with active/successor flags) and its diff items. Batch-1 is the legacy receipt; later IDs are `batch-2`, `batch-3`, … |
| POST /recognize/batches/{batch_id}/run | Run a pending batch against its source. A completed batch replays its stored result. Ingestion writes namespaced `obs-bN-i` / `draft-bN-i` rows and computes collision diffs atomically; a recognizer failure rolls the batch back to pending and returns 502. |
| GET /review | Read the original model observations, the speaker roster and all human revision history, plus `batches` summaries and `open_diffs` count. |
| GET /review/diffs | Collision queue. Query `status=open` (default), `resolved` or `all`, and optional `batch=batch-N`. Each item carries frozen `candidate` and `baseline` side snapshots, `kinds` (`speaker`, `channel`, `segmentation`, `text`), overlap milliseconds and live side records. |
| POST /review/diffs/{diff_id}/resolve | Send `action` of `keep_baseline` or `take_new` with `actor` and a non-empty `reason`. Records the comparison decision; 409 if already resolved, 404 for unknown diff, 422 for an invalid action or missing attribution. |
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

## Replacing recognition without losing verified work

Recognition is treated as a repeatable input, never as an overwrite of editorial work. The original `/recognize` receipt is registered as `batch-1` with its legacy `obs-N` / `draft-N` IDs untouched; every later run is a `batch-N` whose rows use `obs-bN-i` / `draft-bN-i` IDs and a separate sequence. Starting a batch only inserts a `pending` record, so until its run completes the Review page, the batch browser and the HTTP reads all keep serving the previous batch's candidates, observations and evidence. A failed run rolls back its ingestion and leaves the batch pending for retry.

When a batch runs, its new candidates are compared with the revisions that were active before ingestion. A pair collides when it overlaps on the **same channel** (one microphone track is the same original sound); cross-channel pairs are compared only at intersection-over-union of at least 0.8, so the recording's deliberate simultaneous speakers on `floor` and `public` are not mistaken for one line. Each collision records the change kinds present — speaker assignment, channel, boundary segmentation and normalized wording — and exact-equal pairs are counted as unchanged rather than queued. A collision diff stores immutable `candidate` / `baseline` snapshots plus the recording SHA-256, overlap length and both live record IDs; resolving it records who decided which side and why, but does not mutate either line. New candidates that overlap no active old line are returned as `uncovered_drafts` and appear as normal pending drafts in Review, where the editor can accept, correct or split them exactly like batch-1 lines. Editorial actions always append successor revisions and never rewrite prior rows; descendants inherit their source batch.

Every quote freezes the evidence of the moment it was confirmed in `quote.evidence`: the quote and revision IDs, selected text span and speaker, the recording anchor (SHA-256, channel and half-open millisecond interval with `from`/`to` timecodes), and the basis chain — source observation ID, recognizer name, observation and revision batch IDs, the editor and selection reason, the selector and the decision history. Later batches, re-runs or new editions cannot alter that snapshot; editions deep-copy their citation snapshots, so a published edition keeps the evidence it was published with even after the recognition input changes repeatedly. The tests in `tests/test_batches.py` cover migration of the legacy ledger, the pending window, collision classification and resolution lifecycle, failure rollback and retry, evidence survival across a batch swap and a SQLite reopen, and the full HTTP workflow including the workbench assets.

The local adapter implements the Recognizer protocol in hearingproof/audio/recognition.py. To swap the default recognizer, construct `Hearing(db_path, adapter=my_adapter)`; the running service uses the bundled deterministic adapter. Additional batch sources are passed as `sources={"my-key": adapter}`. The service automatically registers the bundled `fixtures/recognition-v2.json` as the `v2` source (`northbank-offline-v2`), a deliberately adjusted re-recognition of the same hash-pinned recording. The included adapters return deterministic observations paired by hash to the bundled WAV, including a deliberate merge and a withheld hypothesis. The recording uses synthesized voices for fictional participants. The local service binds only to loopback and the editable API is intended for a trusted workstation.
