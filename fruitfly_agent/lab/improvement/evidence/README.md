# Navigate Execution Evidence

[Up: Improvement](../README.md)

Existing Agent and execution hosts retain raw records. This module organizes
those records without another recorder or model request. Editors and evaluators
share the same granted evidence service.

[Coverage](#inspect-coverage-and-source-relationships) · [Execution facts](#inspect-compact-execution-facts) · [Read limits](#bound-an-investigation) · [Large batches](#investigate-large-batches) · [Source events](#decode-complete-event-units)

| Layer | Content |
|---|---|
| Overview | Task, output excerpt/reference, deliverables, termination and usage |
| Event directory | Source spans, event kinds, timestamps and reported durations/status |
| Originals | Complete messages, commands, outputs, files and execution facts |

`organize_evidence` derives immutable `evidence/overview.json`,
`evidence/events.json`, `evidence/digest.json` (5-dimension Harness component
signals and raw artifact locators for the progressive evidence funnel),
`evidence/coverage.json`, and `evidence/sources.json` after collection. They
are rebuildable views; originals remain authoritative. Incomplete or unindexed
sources are explicit.
A successful tool status does not establish success of every command it contains.

| Operation | Behavior |
|---|---|
| `catalog` | Page granted paths or filter/sort an event directory |
| `search` | Literal search over one or more granted sources, with continuation |
| `read` | Original text pages or supported images. Supply an event index path and `event_id` to read the linked body or source range. |

Results carry the returned resource identity and character intervals. Projections
separately retain original source locators; reading a projection does not prove
that its original bytes were supplied. A text citation ID
identifies the actual returned source span, not the whole file. Catalog entries
are navigation, not proof that their source contents were read. Empty matches,
unsupported binary data and collection failures remain distinct. Page sizes bound
individual responses; cumulative supply is bounded separately. Private verification inputs remain
outside development grants.

| File | Responsibility |
|---|---|
| `configuration.py` | Strict read/catalog/search limits shared by editor and evaluator |
| `rounds.py` | Cross-round references to hypotheses, receipts, assessments and selections |
| `batch.py` | Compact execution table, observation supply and deterministic batch coverage |
| `summaries.py` | Backend-neutral facts, accounting scopes and condition identities without evidence bodies |
| `indexing.py` | Deterministic overview and event extraction |
| `catalog.py`, `query.py` | Paged navigation and literal retrieval |
| `resources.py`, `access.py` | Immutable access and supply receipts |
| `tools.py`, `session.py` | Agent-facing access and role invocation composition |
| `__init__.py`, `task_sets.py` | Detached single-task and task-set workspaces |

The public `EvidenceReader` contract is in
[Improvement contracts](../../../improvement/contracts/evidence.py). Retrieval can
be replaced through `reader_factory(workspace, settings=EvidenceSettings(...))` on
`AgentEditor` or `ModelEvaluator`, without changing evaluator policy. The reader
must preserve grant checks, exact source spans and supply receipts. The bundled
reader loads source files in host memory; a disk index is not implemented. The bundled implementation uses
no vector database, generated summary or extra retrieval Agent.

Offline checks: `tests.lab.test_evidence_index`, `tests.lab.test_search_reporting`,
`tests.lab.test_improvement_configuration`.

Cross-round navigation contains relationships and references, not a second ledger
of copied observations. Existing candidate manifests retain `expected_effect`;
assessment and selection artifacts retain their own judgments and assurance.

## Inspect coverage and source relationships

The organizer also produces `evidence/coverage.json` and `evidence/sources.json`.
Coverage separates collection, parsing, indexing, outputs, usage and identity.
Each dimension is complete, partial, unknown or not applicable. Summary `complete`
means scoped evidence completeness; `execution_diagnostics_complete` preserves
the separate execution fact. A missing capture receipt, unindexed required source
or unknown usage cannot become complete merely because terminal diagnostics exist.

JSONL splits only at physical LF boundaries, preserving CRLF and Unicode character
coordinates. A malformed record remains an explicit gap; valid records are still
indexed. Formatted ATIF steps, JSON arrays and request-receipt arrays retain original
source ranges. Tool calls/results join by source and call ID, including unmatched
results. Request, operation, phase and status fields survive where recorded.
ATIF is marked as a derived view; navigation entries must not be counted as extra
executions. Existing execution facts remain the authority for aggregate counters. Consecutive streaming deltas share one navigation range with a record count; their full original text remains pageable.

The overview includes actual output, final-answer state, file counts and gaps.
Source lists remain behind `sources_path`; file catalogs are paged separately.
Reorganization derives views from current original identities and invalidates stale
overviews. Original bytes remain unchanged. `catalog` can additionally filter an
event directory by tool name/call ID, request ID, operation ID, phase or status;
cataloging still grants no source-content citation.

| File | Additional responsibility |
|---|---|
| `decoding.py` | Format recognition and original character ranges |
| `events.py` | Event normalization and source-local relationships |
| `coverage.py` | Separate evidence dimensions and explicit gaps |

[Eval](../../../../fruitfly_eval/README.md#organize-retained-evidence) can materialize
these views offline after a benchmark. This module has no Harbor dependency and
performs no collection, model request or container operation.

Evidence completeness applies to registered records and selected captured file
versions. It does not prove that every task-specific output requirement is known
or met; file scope and exclusions remain visible in the capture manifest.

## Keep batch entry points compact

The task-set `INDEX.json` lists the task directory, evaluation metadata, edit
grants and organized-view references. It records reference/task counts rather
than repeating every archived file path. Use `catalog` with a task prefix to
load further paths. All registered resources remain granted through the existing reader. External
source locators require explicit supplementation before their bytes are granted.

Single-task root indexes likewise keep source paths behind paged catalog access
and describe component identities without embedding complete component text.
See the [development guide](../DEVELOPER_GUIDE.md) for portable stage bundles.

## Bound an investigation

`defaults.yaml` owns all read, catalog, search and supply numeric defaults.
Typed settings derive their defaults from this package resource; Python retains
validation and hard response-size limits. Stage allowances override cumulative
supply for an invocation.

`evidence.supply.max_characters` defaults to 256000 and `max_pages` to 64.
The bundled reader shares those cumulative limits across read/search, including
repeated pages. A search response counts once regardless of its number of matched
source spans; every returned character and exact citation still counts. The tool facade additionally bounds catalog/read/search calls.
Exhausted reads return `budget_exhausted`, no source citation, and a request to
submit using existing evidence with uncovered scope declared. Invocation request
count is bounded by max_pages plus supply.completion_requests (default 32) opportunities to finish. A request
measurement checks input, uncertainty margin and output reserve before Provider
execution; estimates retain their declared quality. Context exhaustion stops with
`evidence_context_budget_exhausted` instead of sending another oversized request.

Search defaults exclude harness content and explicitly supplemented `originals/`.
Specify granted paths to search those originals. Host reads emit
`evidence-host-read`; `evidence-page` and supply receipts identify content actually
returned to the role. Neither event proves semantic understanding or citation.

Eval supplies one compact reading trajectory, task and final-answer material,
execution facts and an external source catalog. Text/argument excerpts declare
original lengths and truncation; each step locates its original source span.
The catalog is metadata, not an original-byte grant. Deep reads require an explicit
hash-checked supplement through the [Eval adapter](../../../../fruitfly_eval/improvement/README.md).
Unpacked external bytes remain unavailable after source removal. Existing retained
batches remain immutable; rebuilding never reconstructs unknown historical state.

Organizer and historical Editor workspaces share `context/overview.json`,
`context/executions.json` and `context/coverage.json`. Execution resources use
`context/executions/<run-id>/` in both roles, so newly organized references are
readable by the Editor without changing their source identity. Batch counts cover
all supplied records; they do not imply all trajectories were read. Per-record
observations stay distinct from status and missing diagnostics remain unknown.

## Delegate assigned evidence

`delegation.py` builds immutable child views from exact parent-granted paths. It
uses the existing Subagent service and exposes only its configured read-only tool
subset plus validated findings submission. Parent and child workspaces keep
separate direct-reading/citation receipts while sharing supply and request
counters. Accepted findings record delegated citations separately; copying a
citation into prose or reading a directory does not authorize it.

Run supplies explicit persistent role/child Sessions and Provider lifecycles.
Enable the stage control through the [developer guide](../DEVELOPER_GUIDE.md#delegate-read-only-evidence-investigation).
Offline execution checks are in `tests.run.test_research_delegation`; CLI wiring
and guide publication are covered by `tests.experiments.test_stage_cli`.

`defaults.yaml` also owns session entry/repair guidance and evidence/findings tool
descriptions. `instructions.repair` substitutes the literal `{error}` marker; it
does not evaluate templates. Typed settings validate bounded nonempty text.

## Retain incremental organization

`parts.py` supplies `catalog_parts` and `read_part` only when the host provides a
durable part store and retention is enabled. Owner defaults declare retention and
tool instructions. Validated child findings are saved before parent integration.
Current grants, exact source hashes, worker/model settings and mission/implementation
conditions determine eligibility. Historical source citations remain delegated
provenance; reading a derived part never becomes a direct original-reading receipt.
See [reuse operations](../DEVELOPER_GUIDE.md#reuse-completed-organization-parts).


## Inspect compact execution facts

[ObservationIndex](observations.py) indexes the batch once by run ID. Each
lookup retains source order and conflicting rows. Only eligible execution
observations determine an official outcome. Conflicts remain unknown.

[Digest loading](digest.py) checks the execution, status, signal sections and
raw artifact references before reuse. It recomputes the outcome from current
observations and diagnostics. A missing or incompatible digest is rebuilt.
[Investigation](investigation.py) owns the shared material paths. Grouping
consumes them without selecting a method inside Evidence.


Batch execution rows include recorded elapsed time, model calls, scoped usage,
tool counters and material/harness/condition/state identities. Missing facts and
usage remain unknown. Turn-level counts remain separate from execution totals.
The summary contains output identity/length and evidence count, not output bodies
or full resource catalogs. It performs no ranking or causal attribution. Outcome
observations remain separate from execution status; completed does not mean passed.
Offline checks: `tests.lab.test_evidence_summaries`.

Detailed research workspaces apply the injected [I evidence selector](../evidence_selection/README.md).
All execution summaries remain available; detailed task and execution paths are
limited to selected cases. Metadata links to output bodies instead of copying
them. Selection reasons and omitted scope are separate from original-reading
coverage.

Prepared research hosts install effective role-safe context mechanisms and route
`resource://` history references through their scoped reader. Archive reads and
[working-file reads](../../agents/work_products/README.md) are derived material,
not new evidence citations. Enabled working-file tools remain usable after the
original evidence supply is exhausted, so a role can retain progress and submit.

## Inspect distributions and reading scope

[statistics.py](statistics.py) derives `context/statistics.json` from supplied
execution rows. Counts retain population, known and unknown denominators. Batch
observations stay separate from execution observations. Counter distributions use
execution totals; overlapping durations and differently scoped tokens are not
summed. `context/summaries/<run-id>.json` provides each compact row independently.

Sources can attach `ObservationSemantics` (`outcome`: `met`, `unmet`, `unknown`;
`direction`: `higher`, `lower`, `none`, `unknown`; `scope`: `execution`, `batch`).
Unknown semantics remain uninterpreted, regardless of numeric value or metric
name. These declarations describe observations and grant no execution authority.

Access receipts also derive merged character intervals for explicit reads and
search excerpts. These are separate from selection, delegated source references
and collection coverage. They do not establish complete understanding. Event
catalog entries report `source_granted`; an index can describe an external source
without granting its bytes.

Repeated identical failed tool batches stop before another Provider request once
`supply.repeated_error_limit` recovery opportunities (default 3) are exhausted.
Parallel failures in one batch count as one opportunity. Successful tool results
reset the consecutive-error count. This bound shares the invocation's original time and
reading allowance; it does not convert failures into accepted research decisions.
No-read synthesis alone does not trigger this guard.

## Investigate large batches

Use `catalog(kind="executions", cursor=0, limit=8)` to page complete compact
execution entries. Optional `status` filters recorded execution state. Oversized
entries point to their pageable `context/summaries/<run-id>.json`. Navigation does
not supply source citations. Original trajectories remain lazy during preflight.
`context/preflight.json` records inspected entry documents, candidate files and
effective reading controls; it does not certify all archived originals.

Research children can `save_findings` using the same sourced block schema as
`submit_findings`. Each block respects the worker result limit; the shared owner
limits cumulative block content to 256000 characters. Final summaries with blocks
are limited to 6000 characters. The final submission retains block references
and their validated sources. Parents receive a compact summary and paths to
detailed results. Incremental parts are saved before successful submission returns.
Each validated block also updates a partial index. The child status includes
its artifact ID, path and block count. The parent can read the index while the
child runs and after cancellation. Execution state is recorded independently
of partial evidence availability.
`findings.py` validates individual blocks; delegation and part services own their
publication and reuse.

`provenance.py` retains exact text source intervals keyed by path and citation.
Organizer publication includes `organization/provenance.json`; blob dependencies
remain discoverable from its artifact references. Identical bytes at different
granted paths share a content identity without losing source attribution.

See [public execution accounting](../../../../fruitfly_eval/improvement/README.md#read-public-execution-accounting) for native receipt adaptation,
reported subtotals and public Harbor termination evidence.

Imported reading scopes report the presence of native thinking, compaction
and image extensions separately from the ordinary trajectory projection.
The scope supplies counts and source identities. Reading extension bodies
requires an explicit original-material grant.

When retained-part storage is enabled, validated partial blocks are discoverable
after reopening the store. Reading one revalidates its material identities and
worker conditions against the current grant. Partial reads do not establish
direct original-source citations.

Use `catalog(kind="executions", compact=true, limit=8)` for a short navigation
page. It preserves run/task identity, execution state, elapsed time, model calls,
counters and diagnostic completeness, and links the full citable summary.
Omitting `compact` preserves complete execution rows. Full summaries remain
available with their original provenance.
Use `catalog(kind="executions", run_id="<exact-run-id>")` to locate a complete
execution record and its observations without paging the observations extension.
Read its summary path for citations. Organizer `context/material-scope.json`
provides compact authorization counts and the full selection receipt reference.

## Decode complete event units

`read_source_unit(record, event, read)` resolves a granted event into an immutable
`SourceUnit`. It reads the complete argument/result body when the event declares
one, or decodes the inline projected message. Citation coordinates continue to
address the retained resource, never its original-source locator. Missing grants,
changed bytes, invalid ranges and truncated inline content fail explicitly. The
semantic text excludes projected provenance wrappers. This reader performs no
mechanism inference or model request.

Offline checks: `tests.lab.test_evidence_source_units`.

Grouping eligibility, contrastive selection and context attachment belong to
[Grouping](../grouping/README.md). Evidence continues to own exact granted body
decoding and deterministic 5-dimension `digest.json` summaries; it does not infer
task correctness.

Initial role messages remain single JSON objects. `initial_evidence` contains
bounded source pages returned by the ordinary reader, including citation IDs,
source intervals and charged supply. `context/material-index.json` provides exact
file navigation; it is not a reading receipt. Organizer extraction reserves the
configured `supply.synthesis_reserve_percent` for parent synthesis cumulatively.
