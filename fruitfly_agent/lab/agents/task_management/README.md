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

Model tools may omit the revision. Request preparation captures it before the model runs. Successful writes advance this cursor within the same sequential batch. User controls always require the current revision. A concurrent change causes a conflict. Repeating an identical item or objective at the current revision leaves it unchanged. IDs must be unique. Dependencies must form an acyclic graph. Reopening an item invalidates evidence and checks downstream. New requirements invalidate prior work. Supply `affected_items` only when the affected roots are known. Their dependents also lose prior evidence. Use `new_objective` only after closure. A fresh plan preserves earlier revisions in history.

[Task controls](../../../interactive/terminal/COMMANDS.md) operate through a public snapshot and control port. [Storage](../../../run/storage/README.md) retains the authoritative revision across compaction and restart. Recovery checks original user and result digests. Inspect interrupted effects before resuming. A missing operation result requires explicit review through `reviewed_calls`. No operation is automatically replayed.

The structured method installs tools and bounded request reminders. Two consecutive errors trigger recovery guidance. The completion follow-up is disabled by default and capped at one. The owner grants instruction edits and reminder spacing through `improvement.py`. Item limits and the follow-up cap are protected. Use a fresh Session for isolated trials.

For example, an objective can contain `draft` and a dependent `review`. After a successful tool call, cite its call ID or unique Session reference. Once `draft` is complete, `review` can start. If the user reopens `draft`, the previous review loses its evidence. After restart, inspect `/plan blockers` and use `/plan continue` when ready. Review the correction IDs before completing work.

Run `.venv/bin/python -m unittest tests.workflows.test_task_progress tests.run.test_progress_candidates` offline.

## Reconcile progress

Use `get_plan(item_id=...)` for one item. Select relevant references from
`available_evidence`. These are candidates from [Session evidence](../evidence/README.md).
Failed writes return the revision, pending messages and candidate references.
Recheck current state before retrying. The optional completion reminder lists
outstanding work and recent results. It never replays an operation.

Read pending sources before passing exact IDs in `acknowledge`. Use `questions`
only for informational messages. The model makes this distinction. A mixed
message can still change requirements. Neither field grants permissions.

An item declared `response_only` can start only after the other items close.
The final committed answer records delivery on normal completion. This records
no external success. Use one such item per objective. An explicit review request
marks user acceptance pending. Use `/plan accept ID` for completed work or
`/plan reopen ID` for revision. The verifier never accepts on the user's behalf.

## Review changes and delivery

For typed handling, pass `message_actions` to `update_plan`. Each action uses an
exact pending `source` and a `kind`. A question or confirmation resolves a source
without changing work. Confirmation grants no authority. For a constraint,
requirement, feedback or correction provide `text`. The owner applies changes and
dependency invalidation in the same commit. Uncertain messages and separate new
objectives stay pending. The model must preserve every change in mixed messages.

Use `[[completed:ID]]`, `[[verified:ID]]` and `[[accepted:ID]]` for checkable
delivery claims. The structured method compares those labels with recorded
status, passing receipts and explicit acceptance. It also checks `session:N`
citations against attached evidence and user sources. Inspect discrepancies
through `/plan checks`. When enabled, the bounded follow-up can request a
correction. The check does not interpret arbitrary prose, prove citation
relevance, or suppress streamed replies. Outstanding items remain visible.

## Reconcile progress with recent work

The structured method counts successful non-management tool results since plan creation or the latest progress write. Each new interval triggers one review, even if a batch crosses multiple intervals. An interrupted item takes priority on recovery. Inspect existing effects and use `record_progress` to resume or report a blocker. Reminders never replay tools or change completion status.

The Session position at item start survives interruption. Observed results after that position may include concurrent work. Inspect them before submitting evidence. Older items without a start position use general recent references. The optional focus view carries the same review guidance as the standalone reminder.
