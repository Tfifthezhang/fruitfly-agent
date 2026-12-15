# Resolve execution evidence

[Up](../README.md)

Use `SessionIndex` to list recent successful tool results or resolve a unique
Session result, call ID or mounted history reference. The index reads the canonical
Session incrementally. It retains identifiers and digests. Mounted owners resolve
their own scoped references. Closing the resource registry retires those references.

The task owner excludes task-state operations by declared permission. Only explicit
citations attach a result to an item. A successful result proves execution alone.
Recovery checks original digests. Final responses have a separate receipt and
cannot satisfy a tool requirement.

Run `.venv/bin/python -m unittest tests.run.test_progress_candidates tests.workflows.test_task_progress` offline.

Use `SessionIndex.observed(after, limit)` to count successful, eligible tool results after an exclusive Session entry position and retrieve recent references newest first. This query establishes timing only. It does not establish relevance or validate a task outcome.
