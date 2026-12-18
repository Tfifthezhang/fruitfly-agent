# Workspace Storage

[Up: Run](../README.md)

Persist immutable text, candidate records, and readable outputs. Storage validates contents and record formats; it does not judge quality, construct runtimes, or activate Application.

| File / entry | Responsibility |
|---|---|
| [sessions.py](sessions.py): `SessionLeases` | Share one exclusive Session writer during serialized runtime replacement |
| [artifacts.py](artifacts.py): `DataArtifactStore` | Store and verify immutable text and binary bytes under SHA-256 identities |
| [media.py](media.py): `SessionMedia` | `stage` freezes authorized bytes until its commit callback runs. Closing the context releases temporary data. `resolve` checks Session grants, MIME, size, byte limit and SHA-256. Recovery verifies recorded artifacts. A host may call `child.accept_from(parent, resource_id)` for a single verified artifact on the shared store. This does not copy other grants. |
| [prompts.py](prompts.py): `resolve_base_prompt` | Resolve built-in or stored prompt contents without assembly |
| [candidates.py](candidates.py): `CandidateRecord`, `CandidateStore` | Create, read, update, replace, and delete records |
| [improvement_runs.py](improvement_runs.py): `ImprovementRunStore` | Atomic experiment summaries and verified journal reads, scoped to configuration/profile |
| [experience.py](experience.py): `ExperienceStore` | Pending lesson review, optimistic library commit and exact S snapshots |
| [verification.py](verification.py): `VerificationUseStore` | Atomic private-suite claims; unknown work remains consumed |
| [results.py](results.py): `save_task_result` | Export latest complete task/configuration/profile/target results |
| [retention.py](retention.py): `compact_candidates` | Protect references before deleting obsolete owned records and contents |

`SessionLeases.acquire(path, resume=True)` reuses a writer already owned by this pool. Each idempotent release decrements its reference count; the final release closes the writer and unlocks the file. Fresh acquisition retains Core locking and validation. The pool grants no execution authority and has no runtime/configuration dependencies. Application must serialize replacement; it does not permit concurrent writers or sharing across processes.

`replace_record` replaces an existing validated record. `delete` removes a record; callers must apply retention rules first. Candidate business rules belong to the [improvement host](../improvement/README.md).

| Data | Location |
|---|---|
| Immutable text and media | Daily CLI uses `~/.fruitfly/projects/<project-id>/artifacts/`. Embedded research hosts use `.fruitfly/artifacts/`. |
| Candidates | `.fruitfly/improvement/candidates/` |
| Experiment summaries | `.fruitfly/improvement/runs/`; all submitted outcomes, including no candidate |
| Readable results | `.fruitfly/improvement/task-results/` |

Experiment records use their independent schema version 1. History retains candidate and journal references; referenced candidates remain protected during compaction. Run history is not automatically pruned. A running record left by an interrupted process is not permission to replay work. Exports are not runtime inputs. Malformed or suspicious references stop cleanup; arbitrary unowned artifacts are not swept. Keep secrets out of stored text and reports. No model calls or module-specific environment variables.

```bash
.venv/bin/python -m unittest tests.lab.test_base_prompt tests.run.test_improvement_versions tests.run.test_task_prompt_catalog -v
```

[snapshots.py](snapshots.py) stores verified text trees and materializes fresh directories. [versions.py](versions.py) stores H/I/S and modification manifests with verified referenced contents. Source snapshots include package Python files and declared build inputs, excluding local sessions, secrets and caches. Candidate compaction follows structured artifact references and protects experiment manifests before collecting obsolete prompt text. Hashes describing task/trace identities need not identify stored artifacts.

Content-addressed artifact files use the bare lowercase SHA-256 digest as the filename under `.fruitfly/artifacts/`. External consumers can copy explicitly referenced immutable files after checking their content hash; they must not copy the whole workspace store or infer mutable learning state from it.

Job plans use schema 2 for execution metadata and normalized requests. Submitted-run
summaries keep their independent schema 1; old histories remain readable. Pending
lessons retain their own schema 1, including initial library identity and review
status. Only explicit commit changes the S snapshot. Verification claims use a
locked atomic ledger; completed-proof reuse does not claim a new use. These stores
do not validate model quality or grant activation authority.

`evolution.py` owns atomic schema-2 evolution jobs under `.fruitfly/evolution/`,
including phase, strategy identity, charged root usage and deadline. Schema-1 jobs
remain readable; writes normalize updated jobs. Storage does not score or adopt.

## Include parameter resources in source identity

`capture_source_tree` includes Python and the build-declared package resources,
using the shared Runtime specification inventory. Owner default YAML, Provider
services and initialization templates therefore enter H/I source snapshots.
Unregistered workspace files and secrets are excluded. Materialized source trees
contain the resources required by their own imports, without checkout fallback.

## Commit retained state

[retained_state.py](retained_state.py) stores locked atomic checkpoints.
[markdown_memory.py](markdown_memory.py) projects editable Markdown from daily
project and personal directories into the same retained document contract.
[workspace_migration.py](workspace_migration.py) copies verified legacy daily
artifacts and closed Sessions to the corresponding workspace and keeps the
source available. The migration receipt makes a completed copy idempotent.

[retained_scopes.py](retained_scopes.py) routes owner-declared `user` collections to
`.fruitfly/memory/state.json`; workspace collections retain
`.fruitfly/retained/<scope>/state.json`. Immutable user evidence and call responses
live under the injected personal root's `artifacts/`. Source migration is an explicit
validated import and preserves historical unknown operations.
Immutable document and source-evidence bytes reuse ArtifactStore. Checkpoints retain
source identity, extraction progress, completed-turn progress, pending updates and
operation outcomes. Maintenance journals capture bounded inputs and per-call
responses before validation. Auto-publication changes content and cursors together
under the checkpoint lock. Conflicts preserve generated responses for inspection. Evidence character counts, artifact hashes, operation states
and progress bounds are validated. Repeated observations are idempotent. Unknown requests are not
replayed, even after new input; an explicit retry authorization preserves the
unknown operation record. Rejected batches do not rewind completed extraction. Active and pending
references participate in retention. State writes synchronize the temporary file
before atomic replacement. Activation failures restore the prior checkpoint.
Executable documents are frozen by their owning targets; maintenance evidence and
control records are captured separately for isolation. No model quality decision
belongs to this store.

## Retain research activities

[research.py](research.py) stores immutable revisions and activity attempts in
`jobs/<study>/research-events.jsonl` under the Improvement root. Envelopes bind
sequence, previous hash and event content. Mutations require `.research-owner`
exclusive ownership. Readers validate journal integrity and state transitions.
An abandoned owner marker does not retain the OS lock after its process exits. Stage outputs and role events reference the shared artifact
store and remain visible to reference-aware candidate retention.

`research_bundles.py` publishes typed stage bundles and relative root locators in
an explicit study output directory. Artifacts are shared across runs. A complete
study can move without an unrelated checkout cache. Inputs from another study
copy available transitive dependencies into the destination store.

Research ownership uses an OS file lock. An exited process releases ownership
even when the marker file remains. Unresolved external work still requires an
explicit retry decision. The journal is validated before a writer starts;
role-event appends use the validated owner cache instead of reparsing the complete
journal on every evidence read.

`organization_parts.py` stores immutable validated `OrganizationPart` records in
the supplied artifact store and atomic per-part locators under the study output
root's `organization-parts/<branch>/`. Parts retain question/context, exact grants,
findings, citation spans, producer and reuse conditions. Discovery does not replay
work or choose a latest result. Source/default resource identities invalidate reuse
conservatively after implementation changes. Missing/corrupt dependencies cannot
become applicable findings.


## Cache session discovery

`session_index.py` keeps disposable metadata in `.fruitfly/cache/session-index/`.
Entries bind resolved path, device, inode, size, modification and change times.
Discovery refreshes changed files and probes writer locks on every call. Cache
errors fall back to source inspection; selected recovery always validates actual
history and required artifacts. Cache data grants no recovery authority.

[work_products.py](work_products.py) owns attributed working-file stores. Each
revision retains content and predecessor manifests through immutable artifact
references. Publication locks its writer, checks the expected revision, flushes
content and atomically replaces the locator. Parent views inspect the shared
collaboration scope; child writers access their own namespace. Research role
repairs reuse a stage-scoped `roles/<role>/shared.work/` store. Working files
survive failure, but persistence does not authorize automatic execution or reuse.

Research diagnostic manifests bind a run to its event artifacts and terminal
Session snapshots. These declared dependencies must exist at publication; missing
required diagnostics fail publication. Bare content identities remain distinct
from stored resources. Cross-study copying retains diagnostics, while ordinary
organization input projection excludes `diagnostics/` outputs from model grants.
Failed runs reference retained diagnostics through their reports; no successful
bundle is fabricated for a failed activity.

Research role usage retains parent receipts separately from child Session
terminal receipts. Child sessions are deduplicated by artifact identity. Combined
reported token subtotals include available terminal child usage; unfinished
sessions have unknown final usage. Provider attempts and parent request counts
retain separate accounting scopes.
A research report materializes its diagnostic trace for failed as well as
completed invocations. The trace still references immutable event and Session
artifacts. Transfer the output root's `artifacts/` directory with run reports and
retained-part pointers for an independently readable archive. Bundle publication
validates required retained event/Session dependencies before publishing.

Retained publication adopts a validated pending batch under the checkpoint lock.
The stored library survives process restart independently of the active runtime.
Duplicate publication fails explicitly. Maintenance uses a separate nonblocking
file lease so checkpoint reads and evidence appends remain available. Retry
requires that lease and cannot replace an operation still running in another host.

Measured comparison bundles publish `comparison.json` and byte-preserving
`summary.md`, `metrics.csv` and `tasks.csv` resources. All are retained in the same
artifact dependency closure. Metric definitions belong to
[Assessment](../../lab/improvement/assessment/methods/measured/README.md).

## Resolve daily locations

[locations.py](locations.py) owns pure project identities and Session locations.
Daily automatic configuration discovery uses `~/.fruitfly/config.yaml`.
Daily records belong to `~/.fruitfly/projects/<project-id>/`: Sessions use
`sessions/<session-id>/session.jsonl`, with `operations/`, `work/` and
`subagents/<agent-id>/session.jsonl` beneath the same Session directory.
Project memory Markdown remains in the working directory's `.fruitfly/memory/`.
Research output remains project-owned. Locations do not interpret content or
select algorithms. Core accepts explicit Session paths; Lab receives injected
runtime factories and stores.

## Import existing project records explicitly

Preview without writes:

```bash
.venv/bin/python -m fruitfly_agent.run.storage.workspace_migration --cwd /path/to/project
```

Add `--apply` to copy verified closed Sessions, side resources and immutable
artifacts. `--include-configuration` also copies project settings, component files
and credentials into the personal directory. Existing different files reject the
operation; source files remain untouched. Close project sessions before applying.
The operation performs no model calls. New startup does not invoke this import.

The same import validates retained checkpoints through their registered owners
and renders Skill packages and layered memory Markdown into native project
content directories. Internal checkpoints move to the global project state;
immutable dependencies are copied and hash-checked. Unresolved retained operations
and conflicting outputs reject migration. `--include-configuration` also
materializes existing personal retained content when present. Successful imports
record `state/migration.json`; sources remain available for inspection.

## Read retained media through scoped references

SessionMedia IDs use `sha256:...`. The media view mounts
`resource://<session scope>/media/<digest>` for read. Authorization checks
the grant without consuming a stream. Metadata reads inspect only a prefix.
Streaming export and recovery verify hashes incrementally. Each streamed
acquisition records its origin even when its content already exists. A matching hash in another Session is not
a grant. Recovery with the web-fetch tool disabled can read prior granted resources;
closure retires the runtime view, not retained immutable bytes. See
[media acquisition](../../lab/tools/web/README.md#acquire-source-images).

## Project display names

[projects.py](projects.py) enumerates project identity records and stores editable names
in display.json. Empty names restore the directory-derived label. Writes check the
previous display revision and publish atomically. Legacy SSH directories can be
renamed before their identity record is available.

## Recover task progress

[TaskStateStore](task_state.py) writes a separate `task/state/current.json` locator in the Session root. Each revision references immutable artifact content and the preceding locator. The store checks hashes and expected revisions. A synchronized Session metadata entry anchors each published revision. Recovery rejects a locator older than the recorded revision. Missing or corrupt referenced content stops recovery. Ordinary work-product tools have no task locator access. Keep the Session, task directory and artifacts together.
