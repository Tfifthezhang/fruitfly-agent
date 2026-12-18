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

## Correct a rejected plan

Create a plan with a nonblank objective and at least one item. Each item needs a unique ID and a nonblank description. Text fields allow up to 1200 characters. Start IDs with an ASCII letter and use only ASCII letters, digits, underscores and hyphens after it. The limit is 48 characters. Use the same IDs in dependencies.

```json
{"objective":"Review files","items":[{"id":"t1","description":"Read specs"},{"id":"t2","description":"Inspect files","dependencies":["t1"]}]}
```

For structured validation failures, inspect `code`, `field`, `hint`, `plan_exists` and `current_revision`. A rejected validation leaves the revision unchanged.

| Code | Correction |
| --- | --- |
| `invalid_item_id` | Rename the item and update references. |
| `duplicate_item` | Check the indicated conflict before assigning a new ID. |
| `missing_objective`, `missing_items` | Provide all creation fields listed in `missing_fields`. |
| `invalid_task_text` | Supply nonblank text within the indicated limit without NUL. |
| `unknown_dependency`, `duplicate_dependency`, `dependency_cycle` | Correct the reference, remove repeated IDs or break the reported cycle. |
| `item_limit_exceeded`, `dependency_limit_exceeded` | Reduce the count to the configured limit. |

Successful updates list the tools exposed on the next request in `available_plan_tools`. At revision zero, resubmit the corrected plan. The model can use `get_plan` only after creation. Inspect the current plan after a revision conflict. Check uncertain effects before retrying.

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

## Handle new messages before completion

A change to the nonempty set of pending messages or uncertain operations triggers one review on the next request, even below the evidence interval. Simultaneous reminders share one projection. Standalone lists show up to five entries. Inspect the full state with `get_plan` and page message text with `get_plan(source=...)`. Ordinary steering leaves running work in progress.

| Blocker | Repair |
| --- | --- |
| `pending_user_messages` | Classify each inspected source once through `update_plan.message_actions`. Also check `unknown`. |
| `unreviewed_operations`, `invalid_reviewed_call` | Inspect existing effects. List only checked members of `unknown` once in `reviewed_calls`. Omit it when empty. |
| `unknown_user_source` | Refresh the plan and use each pending ID through only one input path. |
| `invalid_transition`, `missing_evidence` | Check status and prerequisites. Start pending or interrupted work before completion and cite relevant successful results in `evidence_refs`. |

For example, a failed run interrupts cropping. Two messages limit delivery and confirm continuation. With no uncertain operations, submitting a successful result in `reviewed_calls` rejects the entire write. If only the report changes, submit the following update. Replace all sample references with current IDs.

```json
{"message_actions":[{"source":"session:21","kind":"constraint","text":"Deliver prepared assets and a report only."},{"source":"session:34","kind":"confirmation"}],"affected_items":["report"]}
```

One revision clears both messages and preserves independent inspection evidence. No assembly item exists. Keep cropping, inspect effects, resume with `record_progress` if interrupted and cite a successful crop result to finish. If the affected roots are unknown, omit them for conservative invalidation. A Session ID can identify a message, uncertain effect or result. Check membership before using it.

## Withdraw one explicit step

Only use this update when the user clearly withdraws an existing step. Ask about unclear intent and leave the source pending. Resolve uncertain operations separately first.

```json
{"message_actions":[{"source":"session:42","kind":"constraint","text":"Skip assembly and deliver the inspection report.","cancel_item":"assemble","keep_dependents":["report"]}],"affected_items":["assemble"]}
```

If assembly needs inspection and the report needs assembly and credits, the report now needs inspection and credits. The transaction invalidates results on the original branch, records cancellation and substitutes prerequisites in order without duplicates. Unrelated evidence survives. Completing all remaining items leaves a mixed plan `partial`.

Use one constraint with nonblank text and exactly the target in `affected_items`. Only distinct questions or confirmations may accompany it, plus an optional revision. List all open direct dependents once. For a leaf omit `keep_dependents` or pass an empty list. On `dependent_review_required`, inspect `expected_dependents` and confirm each still makes sense. Only pending or needs-revision dependents can move. Completed direct dependents prevent withdrawal.

On `invalid_scope_change`, check the indicated field. Closed, reviewing, waiting-for-user, response-only and verification-required targets are protected. Graph limits still apply. Validation failures preserve the entire committed snapshot. The runtime checks structure and references. It cannot establish intent from prose, stop running processes or undo file operations.
