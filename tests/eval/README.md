# Eval Tests

[Up: Tests](../README.md)

Verify single-configuration requests, Harbor mapping, artifacts, and reports offline.

| Files | Protects |
|---|---|
| `test_catalog.py / test_execution.py` | Availability, execution, failure handling, and reports |
| `test_harbor_runner.py / test_harbor_preflight.py` | Progress, logs, retry boundaries, resource profiles and commands |
| `test_harbor_results.py` | Official rewards, unknown values, timeout usage and exact trial loading |
| `test_harbor_installation.py / test_harbor_agent.py` | Source/wheel staging and installed Agent lifecycle |
| `test_harbor_credentials.py` | Credential discovery, configuration staging and secret precedence |
| `test_material_resources.py` | Frozen source/wheel imports, templates, resource identities, cache invalidation, exclusions and duplicate YAML rejection |
| `test_preparation.py` | Machine settings, controller dependency receipts, link/content/image drift, frozen tasks, assets, setup patches and cache boundaries |
| `test_verifier_environments.py` | Public environment extension, role isolation, inherited/step verifier definitions, versioned datasets and exact verifier ownership |
| `test_harbor_lifecycle.py` | Scoped stop, timeout/process/container cleanup, startup cancellation, PID reuse and multiple phase failures |
| `test_task_batches.py` | Shared GPU/resource filtering, Compose services, inventories before startup, exact task/attempt coverage and three catalog selections |
| `test_cli.py` | Evaluation-only CLI and saved reports |
| `test_task_selection.py / test_task_set_source.py` | Exact prepared subsets, separate leaves, quota settlement and private verifier exclusion |
| `test_runtime.py` | Default/explicit selection, snapshots, model/credential dependencies, execution parameter preservation/rejection, remote-environment rejection, artifact integrity and installation identities |
| `test_execution_facts.py` | Terminal diagnostics, legacy unknown facts, collection failure versus absence and excluded private verifier data |
| `test_trajectory.py` | ATIF tools/observations, zero and unknown usage, malformed-session rejection |
| `test_backend_preparation.py / test_isolated_backend.py / test_native_bridge.py` | Backend capability dispatch, isolated protocol, literal native invocation and private trial mounts |
| `test_workbuddy_*.py` | Complete dataset/shared-resource snapshots, exact selected probes, pinned source/engine, official attribution, API/Go preservation and native import/compare |
| `../support/harbor.py`, `../support/workbuddy.py` | Isolated optional SDK and controller substitutes |

The real container supervisor process test runs only on Linux with `/proc`.
Other systems exercise ownership doubles and host-process cleanup. Default tests
do not claim actual remote image, verifier cache or model compatibility.

No downloads, Docker jobs, or real models. Synthetic rewards validate report semantics, not capability. Request format baselines belong to Contracts.

```bash
.venv/bin/python -m unittest discover -s tests/eval -t . -v
```

`test_improvement.py` exercises the optional adapter through actual Improvement
ports, frozen preparation doubles, candidate configuration and held quota. It
excludes private verifier files and tests cancellation without Docker or models.

`test_improvement_process.py` checks controller launch, private-log forwarding
and cancellation during process creation with process doubles.

`test_operation_evidence` checks allowance-capacity analysis, missing/unexpected
coverage and common Agent observation collection without changing official rewards.
Task-batch checks include zero-result reports and review-required resume drafts.

`test_evidence_capture.py` owns scoped file bytes, limits, protected paths and public hook binding. `test_organization.py` owns independent CLI organization, hash-preserving portable export, failed-start visibility and active-run rejection. `test_trajectory.py` also protects physical Unicode-containing JSONL and usage independence from conversion.

`test_reading_materials.py` covers compact default imports, original source spans, duplicate exclusion, partial records and explicit hash-checked supplements. Private verifier content stays excluded.

`test_execution_facts.py` covers native Usage conversion and partial accounting.
`test_harbor_results.py` covers public timeout projection without exposing raw command output.

`test_model_access.py` owns private access descriptors, model binding, task grant
retirement and absence of upstream credentials in container material.

`test_access_files.py` covers container identity, private publication, failed
uploads, cancellation and scoped file retirement.


`test_cache_access.py` covers scoped cache roots and symlink refusal;
`test_controller_identity.py` checks interpreter installation scope independently
of checkout metadata. Actual optional SDK admission is covered by the explicitly
selected [WorkBuddy contract check](../integration/README.md#workbuddy-sdk-contracts).

## Check private process engines

Run `python -m unittest tests.eval.test_process_backend tests.eval.test_interaction_bridge tests.eval.tau2.test_agent tests.eval.appworld.test_environment`.
These checks use a private socket, scripted Provider, fake environments and
isolated temporary source snapshots. The [official integration check](../integration/README.md#check-an-interaction-engine)
is separate.
