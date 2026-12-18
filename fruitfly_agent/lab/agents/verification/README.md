# Verify execution evidence with task-verification

[Up](../README.md)

Select **Agent workflow → Task verification** (`task-verification`) alongside [task-management](../task_management/README.md). Start an item with `requires_check`, then submit it for review with successful result references. Call `verify_progress` with the current revision and item ID. The evidence-based method checks the cited Session results, records the receipt and reports unchecked requirements. Missing evidence returns unavailable. If an item specifies `required_tools`, every named tool must have a successful cited result. Missing operations fail the check. Changed evidence invalidates the receipt.

An execution receipt cannot prove semantic quality. Inspect original sources and report any remaining limitations. A child checkpoint is derived work. Read it through the parent’s scoped work-product tools and cite the parent result. The owner exposes review guidance and visible source count through Improvement. The task owner stores receipts.

Run `.venv/bin/python -m unittest tests.workflows.test_task_progress` offline.

## Choose a check

A direct completion request on a required item runs the deterministic check
when there is no current passing receipt. Inspect `actual_status` and `check`.
A failed or unavailable check leaves the item under review. A check covers only
the stated scope. For a known exact text result, declare `expected_text_sha256`
as the lowercase SHA-256 of the expected UTF-8 tool result text. At least one
cited result from the required tools must match, or any cited result when no
tool is specified. This does not inspect a mutable file behind a result.

For a scoped work product, set `artifact_name` and cite its publication receipt.
The check matches producer, name, current revision and content digest against
the host store. Missing storage yields an unavailable check. Replacing the
product invalidates completed work and dependents at reconciliation with the
verifier installed. A successful receipt cannot establish external file state.

## Request advisory review

The default `settings.model_review` is false. Enabling it exposes `quality` on
`verify_progress`. Calling with `quality=true` sends the objective, item,
requirements, constraints and cited tool result text to `models.roles.task_reviewer`
and may incur charges. This role inherits the executor unless explicitly bound.
Only cite content the reviewer may receive. No tools, file reads or parent conversation are supplied.
Only authorized inline images can be forwarded. Audio and video are excluded from advisory review. Image forwarding is disabled by default. Set a positive `settings.review_image_bytes`
to allow image blocks from cited tool results, measured in total base64 bytes.
The execution model must receive images and the reviewer must support vision.
Over-budget materials yield an unavailable advisory result. Check `image_count`
before claiming visual coverage. The reviewer never opens paths from text. A checkpoint receipt contains metadata only.

The review runs once per distinct material set per runtime. Oversized or absent
materials yield an unavailable review. The owner bounds input bytes, response
tokens and time. Improvement can edit the advisory prompt. The advisory findings
do not change deterministic outcomes or establish user acceptance.

Alternatively set `expected_json` to a string encoding a nonempty JSON object.
The selected top-level fields must match in one successful result, including
their JSON types. Duplicate keys in a result fail the comparison. Literal matches
do not establish the truth of tool output or authenticate a model-written check.
