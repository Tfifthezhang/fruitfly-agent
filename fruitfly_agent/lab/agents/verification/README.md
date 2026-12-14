# Verify execution evidence with task-verification

[Up](../README.md)

Select **Agent workflow → Task verification** (`task-verification`) alongside [task-management](../task_management/README.md). Start an item with `requires_check`, then submit it for review with successful result references. Call `verify_progress` with the current revision and item ID. The evidence-based method checks the cited Session results, records the receipt and reports unchecked requirements. Missing evidence returns unavailable. If an item specifies `required_tools`, every named tool must have a successful cited result. Missing operations fail the check. Changed evidence invalidates the receipt.

An execution receipt cannot prove semantic quality. Inspect original sources and report any remaining limitations. A child checkpoint is derived work. Read it through the parent’s scoped work-product tools and cite the parent result. The owner exposes review guidance and visible source count through Improvement. Verification has no separate storage or model role.

Run `.venv/bin/python -m unittest tests.workflows.test_task_progress` offline.
