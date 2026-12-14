# Run Tests

[Up: Tests](../README.md)

`test_host_services.py` exercises search receipts, candidate activation checks, evolution operations, and model-setup rollback using explicit fake capabilities without a Factory. Architecture checks protect the corresponding service boundaries.

Verify configuration, model selection, assembly, manifest, CLI, candidates, retention, and recovery.

| Files | Protects |
|---|---|
| [test_progress_candidates.py](test_progress_candidates.py) | Isolated task and context candidates, scoped child handoffs and passive host lookup |
| `test_component_configuration.py` | Shared H/S/I parsing/assembly, exact text, derived configuration, portable candidate reload, registered resource capture and source integrity |
| `test_parameter_defaults.py` | Default intent, text/number updates in actual requests, complete frozen parameters, protected H/S/I and stale-source rejection |
| `test_runtime_spec.py` | Shared profile types, Core defaults, explicit reference conflicts and strict scalar candidates |
| `test_configuration_application.py` | Same-Session model changes, original history, empty-session application, failed startup recovery and exclusive writer lease lifetime |
| `test_configuration.py / test_profiles.py` | Selection drafts, YAML, and persistence |
| `test_execution_policy.py` | Guarded/unrestricted native file and shell behavior, environment inheritance, cancellation and launch validation |
| `test_execution_limits.py` | Configured task tool limits, runtime identity and detached-trial facts |
| `test_defaults.py` | Default restoration drafts, model/key preservation, save/discard and read-only default files |
| `test_model_setup.py` | First-run form, editable medium parameter defaults, JSON retries before credentials, server-default opt-out, secret isolation, rollback and immediate offline assembly |
| `test_model_catalog.py` | Uniform menu field order, transport last, comment/literal preservation, flow entries and semantic equality across old/new model entries |
| `test_mechanism_setup.py` | Guided SSH enable/repair, hidden account/password, per-field retries, shared model/SSH persistence and rollback |
| `test_web_setup.py` | Hidden web keys, pending service/variable bindings, direct fetch, cancel/discard, rollback and same-process startup |
| `test_assembly.py / test_resources.py` | Runtime identity, complete visible runtime descriptions, registration-owned display categories and failed assembly cleanup |
| `test_web_tools.py` | Search credential injection, network-read policy, offline Application search/fetch, recovery and HTTP resource cleanup |
| `test_mcp_tools.py` | Optional stdio tool preparation, selected identity, separate approvals, current-config recovery, failed apply and multi-server cleanup |
| `test_ssh_environment.py` | Distinct local/remote descriptions, draft/save isolation, successful and failed activation, SSH selection, secret-free identity, remote file tools, current-target recovery and failed-resource cleanup |
| `test_cli.py` | CLI arguments, explicit startup panel choices, --configure, missing-key setup/cancellation, invalid-file preservation, save failure, one-shot, resume and rebuild |
| `test_improvement_versions.py / test_task_prompt_catalog.py / test_base_prompt_flow.py` | Candidate scope, prompt selection, and recovery |

Fake Providers and temporary files. No model fees or benchmark containers.

Configuration and assembly tests share local setup helpers while keeping model inputs, manifest expectations, and rejection assertions in each scenario. Each test owns a temporary workspace; repeated assembly scenarios reset Provider call counts.

```bash
.venv/bin/python -m unittest discover -s tests/run -t . -v
```

Assembly checks record permission identity while allowing configuration changes on resume, require the current authorizer, protect the Session writer, and construct fresh approval services.

`test_model_usage.py` verifies main/auxiliary observations, atomic
receipts and rejection before an additional Provider invocation.

Assembly details live in `test_assembly.py`; manifest/environment recovery rules
live in `test_recovery.py`, and content-addressed storage in `test_artifacts.py`.
CLI parsing is covered by `test_cli.py`; execution, configuration startup and
session discovery have separate `test_cli_execution.py`,
`test_cli_configuration.py` and `test_session_discovery.py` owners. Model wizard
interaction, persistence and declaration validation use `test_model_setup.py`,
`test_model_persistence.py` and `test_model_configuration.py`, sharing an explicit
workspace fixture rather than importing test classes.

`test_layered_compaction.py` checks default assembly without auxiliary Providers,
explicit hybrid roles, conditional H grants and exclusive reducer/reader selection.

Lifecycle observation regressions verify manifest-first startup, lazy role model
metadata, byte-preserving failed/idle recovery and separate observation archives.
The usual Application configuration tests retain ownership of activation rollback.

`test_retained_state.py` owns atomic checkpoints, unknown-call retry and corruption
rejection. `test_memory_lifecycle.py` covers threshold generation, same-Session
review, isolated H/S/I identity, verified content activation and restart.
`test_retained_resources.py` checks packaged resources in frozen execution.

`test_clipboard.py` covers bounded platform clipboard access with fake subprocesses. Frozen-source tests import and execute compact materials and composer code without checkout fallback.

`test_subagents` owns grouped capability assembly, model inheritance and explicit
role selection, independent child resources and parent Session writer reuse.

`test_subagent_resources` executes a child from frozen package material in an
isolated process, including its declared default YAML and without checkout imports.

`test_research_delegation` owns parent-model delegation into independent evidence
children, exact grants, source attribution, shared allowances, candidate editing
from delegated evidence and cancellation/Provider retirement. CLI material
publication stays in `tests.experiments.test_stage_cli`.

`test_organization_parts` owns durable part round-trips, idempotent saves, corrupt
locators and forged citation rejection. `test_research_delegation` additionally
covers named worker execution/configuration and partial-result reuse after parent
failure, including invalidation after material, mission or model changes. Frozen
research execution and retained parts are covered by `test_subagent_resources`.

`test_parameter_defaults` also checks role presentation-setting round-trips,
complete frozen values, method imports and shared stage-default resources without
checkout fallback. `tests.improvement.test_stage_timing` verifies runtime default
updates and explicit overrides; Lab owns actual prompt/tool and preview behavior.

`test_subagent_resources` also loads web media defaults and validates an image from frozen source without checkout fallback.
