# Interactive Tests

[Up: Tests](../README.md)

Verify Application state/lifecycle, resource cleanup, events, menus, commands, and terminal I/O.

| Files | Protects |
|---|---|
| `test_terminal_startup.py` | Explicit launch choices, readiness feedback, shared offline editing, failed-save retry, startup cancellation and signal restoration |
| `test_viewport.py` | Optional fullscreen embedding reflow, source/cache preservation, scroll anchors, drafts and menu restoration |
| `test_authorization.py` | Single/directory/session approval, stale replies, serialization, timeout, and cancellation |
| `test_run_control.py / test_context_status.py` | Quiet cancellation, complete interrupted tool associations, queue/retirement bounds, live canonical-message counts across compaction/recovery, context usage bars, separate measurements, and restored committed-compaction counts |
| `test_extensions.py` | Independent service injection, async commands, explicit host bindings, menu capability composition, cleanup, and improvement completion/cancellation races |
| `test_active_inspection.py` | Single-snapshot runtime inspection, unknown metadata, capability availability, responsive cards, plain-output fallback and narrow-window wrapping |
| `test_environment_display.py` | Distinct host/execution locations, complete narrow-window and IPv6 addresses, plain output and unknown/custom backend metadata |
| `test_native_display.py` | Buffered assistant/tool output, retained unfinished previews and drafts while a menu borrows the main-screen terminal |
| `test_tool_presentation.py` | Tool-owned descriptions, fallback/isolation, serialized outcomes, parallel cancellation, legacy events, bounded output and rejection of the removed tool-inspection command |
| `test_terminal.py` | Commands, concurrent input, resume, and improvement dispatch |
| `test_conversation.py` | Immutable original history after reduction, safe content projection, and static display bounds |
| `test_terminal_configuration.py / test_menu.py` | Context phase headings, focused bottom help, single-implementation settings, inline radio choices, stable focus, disabled/required groups, NO_COLOR/light-dark fallback, small-terminal field input, drafts and confirmation |
| `test_terminal_renderer.py / test_markdown.py / test_welcome.py` | Event presentation, output bounds, ANSI handling, and layouts |
| `test_improvement.py / test_improvement_back.py` | Inline target-before-algorithm selection, field focus/current values, compatible budget retention, task revalidation, optional guidance, generic task sources, cost confirmation and cancellation |
| `test_input_emphasis.py` | Dark/light/unknown terminal palettes, NO_COLOR, editor-only fill, and readable submitted/restored input |
| `test_line_editor.py / test_inline_display.py` | Stream/readline fallback, bounded display, input and committed history |
| `test_editor_terminal.py` | Real PTY resize, drafts, paste, cursor/history and echo restoration |
| `test_terminal_resume.py` | Session switching, workspace-relative paths and active-work refusal |

Local PTYs and fake models. Assembly/CLI belong to Run; complete multi-module paths belong to Workflows.

Finite input and TTY streams come from [terminal support](../support/terminal.py). Configuration menus use the shared [controller substitutes](../support/configuration.py); their public entry points drive dropdown and confirmation checks.

```bash
.venv/bin/python -m unittest discover -s tests/interactive -t . -v
```

`test_composer.py` owns structured image draft selection, marker authenticity and atomic deletion; its PTY check injects clipboard bytes through the single input reader.

`test_subagents` owns read-only child status, list/detail rendering, unknown
measurements and terminal text sanitization.

`test_session_commands.py` owns idle/draft protection, model shortcut cancellation,
failure retention, fresh-session feedback and real-key menu lending. The Run
configuration-application tests prove model switching changes the next fake request
and fresh Sessions retain recoverable history. `test_context_command.py` owns
capacity/reserve arithmetic, unknown measurements, plain/color meters and bounds.
Shared menu tests cover detail paging, resize, short screens and complete facts.
