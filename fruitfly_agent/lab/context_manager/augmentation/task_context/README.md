# Focus requests with task-context

[Up](../README.md)

Select **Context → Context augmentation → Task context** (`task-context`) with [task-management](../../../agents/task_management/README.md). The focused augmentation stage reads the active snapshot and appends a request-local message. It prioritizes ongoing work and includes recent evidence IDs. It leaves the transcript unchanged. Inspect omitted items with `get_plan`. The token setting uses a conservative UTF-8 byte cap. The owner exposes usage guidance and projection limits to Improvement. No additional model or durable state is required.

Run `.venv/bin/python -m unittest tests.workflows.test_task_progress` offline.

The task owner supplies an independent focus view. Without a task source the stage adds no message. The renderer prioritizes the current item, review guidance and observed references before other plan details. It folds the standalone reminder into the projection when the guidance fits. Oversized custom guidance retains the standalone reminder. The projection keeps whole fields within the byte budget and marks omissions
for `get_plan`. Available evidence identifies candidates. Submitted evidence
identifies results already associated with work. Neither list authorizes action.
