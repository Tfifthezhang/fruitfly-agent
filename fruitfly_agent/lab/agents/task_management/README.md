# Track an objective with task-management

[Up](../README.md)

Enable the optional H component `task-management` in the profile editor. The host must supply a Session and a dedicated task store. A new Session starts empty. The model chooses when dependent work needs a plan.

## Enable tracking for one profile

Open `/config` and select **Agent workflow → Task management**, then apply the draft. Alternatively merge these entries into the profile's existing `H` mapping. Keep existing model bindings. Choose only one externalization method.

```yaml
H:
  read-tool: {default: true}
  task-management: {default: true}
  task-context: {default: true}
  task-verification: {default: true}
  selective-externalization: {default: true}
```

Only `task-management` is needed for planning and controls. [Focused context](../../context_manager/augmentation/task_context/README.md) and [verification](../verification/README.md) extend it independently. [Selective externalization](../../context_manager/externalization/methods/selective/README.md) depends on the read tool.

## Track work across requests

| Tool | Effect |
| --- | --- |
| `update_plan` | Create an objective at revision zero. Append items, requirements and constraints. Acknowledge user message IDs after reviewing changes. |
| `get_plan` | Inspect ten items from an offset, with pending corrections and recent operation references. Pass a user source ID to page original text, including after compaction. |
| `record_progress` | Start available items, record blockers or failures, submit work for review and cite successful results before completion. |
| `request_user_input` | Mark one item waiting and display the question. Independent items remain available. Replies use normal user input and grant no tool permissions. |

All writes require the current revision. IDs must be unique. Dependencies must form an acyclic graph. Reopening an item invalidates evidence and checks downstream. New requirements invalidate prior work. Use `new_objective` only after closure. A fresh plan preserves earlier revisions in history.

[Task controls](../../../interactive/terminal/COMMANDS.md) operate through a public snapshot and control port. [Storage](../../../run/storage/README.md) retains the authoritative revision across compaction and restart. Recovery checks original user and result digests. Inspect interrupted effects before resuming. A missing operation result requires explicit review through `reviewed_calls`. No operation is automatically replayed.

The structured method installs tools and bounded request reminders. Two consecutive errors trigger recovery guidance. The completion follow-up is disabled by default and capped at one. The owner grants instruction edits and reminder spacing through `improvement.py`. Item limits and the follow-up cap are protected. Use a fresh Session for isolated trials.

For example, an objective can contain `draft` and a dependent `review`. After a successful tool call, cite its call ID or unique Session reference. Once `draft` is complete, `review` can start. If the user reopens `draft`, the previous review loses its evidence. After restart, inspect `/plan blockers` and use `/plan continue` when ready. Review the correction IDs before completing work.

Run `.venv/bin/python -m unittest tests.workflows.test_task_progress tests.run.test_progress_candidates` offline.
