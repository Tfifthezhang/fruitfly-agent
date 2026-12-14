# Offline Workflows

[Up: Tests](../README.md)

Exercise actual Application, Run assembly, and terminal paths with offline models.

| Files | Protects |
|---|---|
| `test_startup_recovery.py / test_startup_terminal.py` | Unreachable remote recovery through the shared editor, offline panel exit, unchanged failed-recovery history, cleanup failure, Ctrl+C/SIGINT and terminal restoration |
| [test_resource_streams.py](test_resource_streams.py) | Original transfer, cancellation, remote permissions, recovery, selectors and hash checks |
| [test_multimodal.py](test_multimodal.py) | Attachment submission, queue/steering copies, resource saving, nonvision preflight, CLI, terminal and recovery hash checks |
| `test_execution_policy.py` | Isolated configuration candidates, effective native limits and verified H-only activation |
| `test_terminal_reflow.py` | Actual TTY resize retains completed table output and redraws drafts without another model request |
| `test_terminal_scrollback.py` | Multi-turn long answers and output received during an asynchronous menu remain in native scrollback after return and exit |
| `test_terminal_interrupt.py` | Actual Ctrl+C/SIGINT, quiet-run continuation, clean exit, and terminal restoration in ANSI and non-ANSI terminals |
| `test_decoupling.py / test_offline_example.py` | Public extensions, interchangeable improvers/targets, and the installed-check model wizard |
| `test_improvement.py / test_evolution.py` | Preview, adoption, explicit policy, and interrupted activation reconciliation |
| `test_improvement_pipeline.py` | Public stages, task evidence, independent phase times, component execution and pending experience review |
| `test_editor_evolution.py` | Actual I prompt loading, two isolated generations, paired private verification, proof reuse and failure/cancellation |
| `test_task_packs.py / test_coding_improvement.py / test_unified_packs.py` | Discovery, frozen tasks, corrections, and scoring |
| `test_optional_eval.py` | Normal CLI and offline conversation with Eval imports prohibited |
| [test_task_progress.py](test_task_progress.py) | Tracking, cancellation, recovery integrity, evidence, corrections and task controls |
| `test_runtime_permissions.py` | External grants and fresh authorization after recovery |
| `test_resume_history.py` | Persisted startup/picker/path recovery, visible history, unchanged context, and cancellation/failure |

Verify usable integration, not model quality. New algorithms should reuse generic production paths.

```bash
.venv/bin/python -m unittest discover -s tests/workflows -t . -v
```

Terminal interrupt workflows also exercise permission Enter/numeric/arrow selection, Esc denial, Ctrl+C cancellation, and session approval in ANSI and non-ANSI PTYs.

`test_evolution_scope.py` verifies frozen stop parameters and independent phase times
across successive host jobs. No model service is contacted.

`test_candidate_configuration.py` executes changed tool parallelism through the
native Core loop, exports the complete candidate, reloads it through ordinary
configuration, and verifies unchanged baseline files.

`test_working_memory_improvement.py` verifies two generations of actual memory
candidate execution, activation and recovery using a fake Provider.

`test_layered_compaction_improvement.py` verifies both deterministic readback-policy
and hybrid summary-prompt candidates through real isolated execution, trial
artifacts, independent fake verification, activation and Session recovery.

`test_improvement_evidence.py` verifies the real Eval collector, facts, organizer and both role workspaces through paged source reads and citation receipts.

Multimodal workflows use explicit image references and preserve save/recovery, rejection, queueing and cancellation behavior. Evidence workflows supplement selected original bytes before granting them to both editing and assessment.

`test_subagents` covers the complete public Application path: one capability switch,
parent/child result integration, monitor rebinding after configuration replacement,
running inspection and parent cancellation with confirmed child retirement.

`test_multimodal` includes static source extraction, media download, read/save and same-Session recovery after the web-fetch tool is disabled, without replaying HTTP.
