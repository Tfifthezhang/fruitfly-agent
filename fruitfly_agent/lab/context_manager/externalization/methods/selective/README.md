# Shorten older tool results with selective-externalization

[Up](../../README.md)

Select **Context → Externalization → Selective externalization** (`selective-externalization`) with `read-tool` in the externalization group. The stage preserves recent results, errors, images and unmatched messages. It replaces older long single-block results with a preview and a scoped reference. Read the reference before relying on omitted material. The original Session owns the full message. The stage does not rewrite it. Improvement can change the threshold, preview length, recent window and usage guidance.

Run `.venv/bin/python -m unittest tests.workflows.test_task_progress` offline.
