# Organize a Contrastive Batch

[Up: Organizer](../../README.md)

Select `method: contrastive` under `improvement-organizer.parameters.settings`
for small contrastive groups produced by [causal_contrastive](../../../grouping/methods/causal_contrastive/README.md) or [coding_causal_contrastive](../../../grouping/methods/coding_causal_contrastive/README.md).

## Design

1. **Deterministic contrastive extraction** (`extractor.py`): extracts each
   member's outcome, elapsed time, unfinished timeout calls, captured deliverables,
   and up to `max_events_per_member` critical chronological events directly from
   `agent/0/reading-trajectory.jsonl` (or `evidence/events.json` fallback), binding
   exact source spans under `context/contrastive/<run_id>.json`.
2. **Single-shot Contrastive Fork Card** (`algorithm.py`): runs one tool-free
   synthesis completion (plus at most one validation repair attempt) to produce
   a standard `schema_version: 2` guide, findings, `reflection-packet.json`, and
   `organization/contrastive-dossier.json`.

Offline checks: `tests.lab.test_contrastive_organizer`.
