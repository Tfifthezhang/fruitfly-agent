# Application Lifecycle

[Up: Interactive](../README.md)

Own application state, execution permission, queued inputs, runtime switching, and resource retirement. Frontends and injected services cannot create a separate application lifecycle authority.

| File / entry | Responsibility |
|---|---|
| [application.py](application.py): AgentApplication | Submit/queue/steer/cancel work; start, restore, rebuild, activate, and close runtimes |
| [runtime.py](runtime.py): RuntimeHandle | Concrete resource owner; start once per component identity and close in reverse order |

Construct `AgentApplication` with a [RuntimeFactory](../contracts/runtime.py).
The factory supplies a handle that satisfies the runtime protocol. The default
implementation is [RuntimeHandle](runtime.py). Run assembles concrete resources.

## Inspect research capabilities

Application exposes `workflow_configuration()` and `improvement_targets()`
through the injected Improvement service. History and log queries are optional.
With a service present, a missing history query returns an empty tuple. Use the
[experiment CLI](../../experiments/README.md) to execute a research stage.
Candidate review and task materials are independently available.

Saving a correction requires an idle Application with no pending inputs.
[Session materials](../session/README.md) own provenance. Reviewing retained
experience uses the same idle check and requires the host's review capability.

## Replace a runtime

The submission lock and state checks control admission. If preparation or
startup fails, the current runtime stays active. After a successful switch,
Application records failures to retire the previous handle. Shutdown waits
are bounded and resources still in use remain owned.

`apply_configuration()` accepts idle applications with no queued work. It calls
the injected Factory's `prepare_configuration(session_path=...)` with the current
path, starts the replacement and invokes its activation callback, then retires
the old handle. The host owns draft resolution and transactional persistence;
Application knows only the prepared handle. The Factory must retain the draft
and old configuration on failed preparation or activation. It retains conversation
identity without copying or replaying messages. `rebuild()` retains its
fresh-session default and reloads saved configuration. Frontends call the injected
operation rather than inspecting runtime or Session internals. See
[configuration behavior](../../../CONFIGURATION.md#apply-settings-to-the-current-conversation).

Configuration rollback belongs to the injected host; Application does not edit
files. External service effects do not automatically roll back. No source reload,
model training, or new environment variables. Lifecycle limits and authorization
behavior are described by the parent guide.

`submit`, `enqueue` and `steer` accept text or text/image block lists. Preflight
copies inputs and checks declared support before queueing. `load_attachment`
delegates explicitly selected local files to the runtime Session's injected host
reader. Cancellation clears queued content without committing it to history.

```bash
.venv/bin/python -m unittest tests.interactive.test_application tests.interactive.test_run_control tests.interactive.test_extensions -v
```

Checks use fake Providers and owned local resources.

## Measure lifecycle and queued work

A host can inject a Core `ObservationContext` through RuntimeHandle. Application
records queue residence and submission-lock waiting independently of Agent work.
Removed pending items finish as cancelled. The concrete handle records component
startup and close; Run records preparation or recovery. These are passive facts,
not lifecycle authority. Cleanup finishes before its Session writer is released.
Optional `operations` exposes background work independently of the active Agent
turn; closing its owning runtime still retires that work.

## Schedule optional idle work

A handle can supply an independent maintenance service. Application records input
completion and starts maintenance when idle with no queued input. Maintenance
already underway can finish alongside a new submission. Runtime replacement
retires maintenance before closing its resources. Maintenance cannot activate a new state. `retained_action` prepares a replacement
before a commit, then uses the ordinary checked activation boundary. Inspection
uses frozen active documents. Hosts without maintenance retain existing behavior.

Optional `subagents` exposes a read-only host monitor. The injected session loop
owns the parent execution scope and retires children before the submission ends;
Application retains its existing cancellation and runtime replacement authority.
No child monitor starts work or consumes a result.
