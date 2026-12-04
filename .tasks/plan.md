# Recognition batch replacement — implementation plan

Requirements (from user prompt):
- R1 Replace local recognition results WITHOUT losing sentence-verified work.
- R2 While new batch pending/no results, old batch candidates+evidence remain queryable.
- R3 New candidates colliding with old draft speaker/segmentation on same audio -> pending diffs.
- R4 Uncovered regions stay available for new review.
- R5 Repeated re-recognition; confirmed quotes always carry the evidence from verification time.

Tasks:
1. Backend: state shape + migration; batch lifecycle module review/batches.py
2. Ingestion with batch-scoped IDs + legacy batch-1 registration/stamping
3. Collision matching + diff items + resolve + views
4. Routes in service.py (sources registry, /recognize/batches*, /review/diffs*)
5. Quote evidence batch provenance + frozen quote evidence snapshot
6. fixtures/recognition-v2.json (speaker + segmentation collisions + uncovered tail)
7. Frontend batches.js (batch manager + diff queue) + app.js nav + resources allowlist + CSS + review batch filter/focus
8. examples/replay_batches.py smoke driver
9. tests/test_batches.py; run full suite; live server smoke; JS syntax check
10. README update
