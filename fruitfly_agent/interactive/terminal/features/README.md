# Terminal Features

[Up: Terminal](../README.md)

Keep each user-facing function's command flow and menus in one package. Features capture explicit host operations and share supplied I/O/rendering interfaces. They do not receive Application or TerminalFrontend internals.

| Package / file | Responsibility |
|---|---|
| [Startup](startup/README.md) | Offline launch choices, failure feedback and cancellable startup waiting |
| [Configuration](configuration/README.md) | Future-session choices, model forms, and rebuild requests |
| [Resume](resume/README.md) | Session selection, restoration requests, and history display |
| [tool_services/approval.py](tool_services/approval.py) | TTY-only external process startup review while ordinary terminal input is suspended |
| [Retained state](retained_state/README.md) | Memory and Skill inspection and batch review |
| [assembly.py](assembly.py): bind_commands | Bind available built-in features and cancellation to the terminal registry |
| [new_session.py](new_session.py) | Idle fresh-session requests with draft protection |
| [tasks.py](tasks.py) | Independent child and operation snapshots, explicit detail namespaces and operation cancellation |
| [Composer](composer/README.md) | Structured text/image drafts, paste, path selection and rejected-input recovery |

Each feature exports its menu entry and a handler factory. Factories return synchronous/asynchronous handlers accepted by [TerminalCommandRegistry](../commands.py). CommandResult lets the input loop display output and handle exit. Application's public methods remain authoritative for work exclusion and runtime switching.

Add a feature package and register its handler through `command_handlers` or `frontend.commands.register()`. The input loop requires no new branch. Handlers needing a menu borrow the frontend's public menu scope while being dispatched; do not create a second stdin loop. Built-in feature assembly binds concrete callbacks without exposing private state.

Features depend on [Contracts](../../contracts/README.md), [I/O](../io/README.md), [Rendering](../rendering/README.md), and public bindings/registration interfaces. They do not import other feature packages. Shared behavior belongs to an appropriate lower layer. Feature-specific errors and effects belong to the injected service.

No new environment variables or model training. Existing confirmation steps govern model search, configuration saving, and external evaluation. Offline checks use fake Providers, controllers, and local state.

```bash
.venv/bin/python -m unittest tests.interactive.test_extensions tests.interactive.test_terminal tests.workflows.test_resume_history tests.workflows.test_optional_eval -v
```

[tasks.py](tasks.py) registers read-only child execution list/detail views.
It consumes the optional monitor binding and works independently of configuration
menus and the input loop.

Snapshot handlers build shared `CommandPanel` sections through
[`panel_result`](../rendering/panels.py), keeping structured output and plain text
consistent. Each list invocation reads its service once. Subagent details read
only the requested execution; operation output and cancellation retain their
separate explicit routes.

`/tasks agent AGENT_ID [RUN_ID]` retains exact child-execution selection.
`/tasks operation HANDLE [OFFSET]` reads bounded retained output; `/tasks cancel
HANDLE` requests operation cancellation. Missing one service does not hide the
other. Lists take one snapshot per available service and do not auto-refresh.

[Plan controls](plan.py) read the current runtime capability through terminal bindings. See [commands](../COMMANDS.md#follow-an-objective).
