# Terminal

[Up: Interactive](../README.md) · [Command reference](COMMANDS.md) · [Configuration](../../../CONFIGURATION.md)

Application owns sessions and work. The terminal collects input and presents
events. Use the [command reference](COMMANDS.md#daily-use) for everyday tasks.

## Daily use

Run `python -m fruitfly_agent` in a configured environment. Open `/config` to
stage changes. The [configuration menu](COMMANDS.md#configure) collects a
decision before Run saves or applies the draft.

| Task | Reference |
|---|---|
| Complete a command or inspect background output | [Command input](COMMANDS.md#complete-a-command) |
| Review capacity or restore history | [Context](COMMANDS.md#read-context-capacity) · [Recovery](COMMANDS.md#restore-a-conversation) |
| Inspect a tool or retained content | [Tools](COMMANDS.md#inspect-tool-execution) · [Retained content](COMMANDS.md#inspect-retained-content) |

## Attach local images

Paste a clipboard image or select local images, audio and video using `@path` with a compatible model.
See [image input and limits](COMMANDS.md#attach-local-images).

## Switch models and start fresh

Use `/model [ALIAS]` to keep the conversation or `/new` to begin a fresh one.
See [draft handling](COMMANDS.md#switch-models-and-start-fresh).

## Inspect the active harness

`/status` shows active configuration and permissions.
See [runtime fields](COMMANDS.md#inspect-the-active-harness).

## Respond to permission requests

Review the operation and scope before granting access. Open the
[approval guide](COMMANDS.md#respond-to-permission-requests) for key bindings
and revocation.

## Inspect subagents

Use `/tasks` for a snapshot. The [task commands](COMMANDS.md#inspect-subagents)
distinguish child runs, background output and cancellation.

## Input and display

| Environment | Behavior |
|---|---|
| ANSI terminal | Live input, bracketed paste, cancellation and native scrollback. Temporary menus restore the chat display. |
| Other POSIX terminals | A stoppable line reader handles interrupts during work. |
| Redirected input | Lines run in order. A queued `/cancel` cannot interrupt the current line. |

Use native selection to copy text. `/history` opens a scrollable viewport on
ANSI terminals. `/history close` restores the native screen. Other streams
support `/history older`. Resizing preserves the input draft and cursor.
`NO_COLOR` disables styling. See [I/O](io/README.md) for display modes.

The terminal shows activity milestones and bounded tool output. Reasoning text
and summaries stay hidden. Display limits leave the saved history and model
input unchanged. An active SSH connection displays the latest observation.
Use `/trace` for failure details.

## Modules

| File / package | Responsibility |
|---|---|
| [frontend.py](frontend.py) | Single input owner, menu lending, and command dispatch |
| [bindings.py](bindings.py), [commands.py](commands.py) | Optional host capabilities and asynchronous command registration |
| [I/O](io/README.md) | Line/key readers, live terminal control, menu primitives, and shared safe text utilities |
| [Rendering](rendering/README.md) | Events, history, Markdown, welcome, and branding |
| [Features](features/README.md) | Configuration, recovery, retained content and task inspection |

I/O does not import rendering or feature modules. Rendering consumes I/O primitives and frontend contracts. Feature packages consume contracts, bindings, and I/O/rendering interfaces; they do not import one another. TerminalFrontend and feature assembly compose them through callbacks.

```bash
.venv/bin/python -m unittest discover -s tests/interactive -t . -v
```

## Read status and context

`/status` uses the latest prepared input estimate, with a same-model usage
receipt as fallback. Missing measurements appear as unknown. Percentages can
exceed 100% while the bar stops at full. The message count tracks original
committed messages across reductions. See [status semantics](../README.md#state-and-events)
and [context capacity](COMMANDS.md#read-context-capacity).

Context preparation can publish `processing_context` activity through the passive
Core hook. The terminal renders `Context: <stage>` with outcome/reason labels when
available, including archive and summary work. These observations do not add
compactions; only committed projections count. Stage content and policy belong
to the selected Lab component.

Configuration menus delegate row construction to
[presentation.py](features/configuration/presentation.py) and confirmation to
[review.py](features/configuration/review.py). These helpers accept snapshots,
display data and input callbacks. Saving remains with the configuration host.

## Register a command

`TerminalFrontend(command_handlers={...})` accepts synchronous or asynchronous handlers. Each receives an `InteractiveCommand` and returns a `CommandResult`. The frontend forwards results to the renderer and handles exit; handlers capture only the service operations they need. Registered terminal commands run before the frontend-neutral CommandRouter fallback. Results may provide a read-only `CommandPanel` alongside their plain-text fallback; the renderer chooses the layout without adding command-specific input-loop branches.

```python
from fruitfly_agent.interactive.contracts.commands import CommandResult
from fruitfly_agent.interactive.terminal import TerminalFrontend

# application is an already constructed host. This example makes no model request.
async def describe(command):
    return CommandResult(text=f"Runtime: {application.runtime_manifest['digest']}\n")

frontend = TerminalFrontend(application)
frontend.commands.register("describe", describe, summary="Show the runtime identity")
# await frontend.run() starts terminal input.
```

Names are lowercase, path-free tokens. Duplicate registration raises an error. Terminal descriptions override same-name base descriptions in the same order as execution. `frontend.commands.register(name, handler, replace=True)` explicitly replaces a registered terminal handler. Custom commands appear in default `/help` and completion automatically. Optional `summary`, `usage` and `discoverable` registration fields control discovery. Hidden registrations still retain execution behavior. Original `command_handlers={...}` mappings remain supported without metadata. Default help uses the effective registry; explicitly supplied help handlers retain their dispatch priority. Handler exceptions propagate through the frontend's normal cleanup; handlers own their service-specific diagnostics.

[Built-in features](features/README.md) register configuration, recovery, inspection and cancellation outside the input loop. The frontend owns stdin and lending/restoring the menu display. A handler needing a menu can use `frontend.menu_scope()` while the main loop is dispatching it; do not start a second reader. Operations that change work or runtimes must call Application's public APIs so its state checks remain authoritative.

## Bind optional host operations

[TerminalBindings](bindings.py) names queueing, waiting, recovery, configuration readers, history, authorization, and notification operations. `from_session()` provides the default adapter for existing embedding hosts; `TerminalFrontend(bindings=...)` permits explicit binding. Compatibility discovery is confined to this adapter. Live readers follow runtime replacement.

Hosts can supply project switching and read-only monitors through these
bindings. The CLI registers `/cd` when the host provides directory switching.
Use the [experiment CLI](../../experiments/README.md) for Improvement stages.

`FormIO` in [forms.py](features/configuration/forms.py) supplies menu selection, input, rendering, and staging callbacks. Forms do not receive a configuration frontend or use its private methods. The host model service still owns validation and persistence. No new environment variables or independent lifecycle state.
