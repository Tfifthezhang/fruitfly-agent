# Terminal I/O

[Up: Terminal](../README.md)

Provide replaceable input readers and terminal control primitives. This layer has no knowledge of Application state, feature commands, or model operations.

| File | Responsibility |
|---|---|
| [input.py](input.py) | LineEditor, redirected/readline/canonical readers, and field input |
| [live.py](live.py) | Stable public entry points and composition of display and editor |
| [display.py](display.py) | Transcript viewport, input surface, fixed copy view and repainting |
| [editor.py](editor.py) | Single-owner POSIX editing, paste, history and permission input through EditorDisplay |
| [completion.py](completion.py) | Immutable completion queries/results/views and candidate selection/dismissal state |
| [controls.py](controls.py) | Terminal-local view actions, shortcut decoding and InputInterrupted |
| [secret.py](secret.py) | Echo-suppressed credential input outside line history |
| [transcript.py](transcript.py) | Source-backed display records, injected formatting, cached layout and scroll anchors |
| [menu.py](menu.py) | MenuInput, key decoding, navigation, generic rows, and menu display |
| [screen.py](screen.py) | TerminalScreen mode ownership and transient_screen lending/restoration |
| [text.py](text.py) | TTY/color checks, safe terminal text, SGR-aware cell width and truncation, and plain wrapping |
| [theme.py](theme.py) | Single semantic palette, color-depth detection, rules, progress and input styles |

TerminalFrontend owns the active input loop. Features borrow the supplied reader/menu scope; they must not start a second background stdin reader. TTY mode and screen restoration run on every exit. Raw menu input additionally offers bounded `poll_event(timeout)` reads through the same owner, preserving queued keys and restoring blocking/terminal modes. Polling restores modes without waiting for output to drain. Rendering consumes these primitives; I/O never imports rendering or feature modules.

`MenuRow` carries section titles, indentation, state markers, draft-change flags and labeled path `references`. References wrap without ellipsis, use reduced emphasis, consume no selection indices and count toward viewport scrolling. Large reference blocks use `reference_page`; the renderer reports its clamped `reference_page` so owners can route PageUp/PageDown through their existing input loop. Numbered fallback shows complete references. Section titles consume no input indices. Raw-key ANSI menus use a `❯` focus without row numbers; line-based input retains numbered actions, including on ANSI output. Long menus scroll to the focused row and repeat the current section title. `TerminalMenuRenderer.begin_input` retains the menu and focuses the edited field while showing input rules.

`MenuRow.help` carries a `MenuHelp(title, text, status, facts, note)` explanation.
Pages opt in with `help_panel=True`. ANSI menus use a rounded frame and breadcrumb;
`status_badge` describes the owner's draft state. At 92 columns and 18 rows the
list and focused details share two columns. Smaller screens stack the details
below the list. Width is capped at 112 cells with the terminal's last cell free.

The owner routes PageUp/PageDown to `scroll_details(event)` through the same input
reader. Up/Down retains list navigation. Details are paginated, including full
explanations, facts, notes and references; a focus change resets the detail page.
Resize clamps the page without changing the focused row. Field input retains the
page, notice and focus. Numbered fallback prints complete focused explanations.
No selection indices are consumed by headings or decorations.

Theme supplies semantic dots, badges, cumulative segmented meters and cards.
Helpers take explicit theme capabilities, count visible cells and wrap complete
body text. Plain meters distinguish input and reserve using different glyphs.
Frames use synchronized writes and line erasure without clearing the whole screen
on every key. Terminal support determines actual repaint smoothness.

Focus uses a warm accent on a soft surface. Enabled/selected markers use success
color; Modified and warnings use warning color. Section headings use the secondary
accent. Text and symbols retain meaning without color. The shared palette handles
light/dark hints, true color, 256 colors, basic colors and `NO_COLOR`.

`field_prompt` and `parse_field_value` interpret generic field metadata; host validation remains authoritative. `read_field_line(editor, label)` borrows the existing reader with a visible display and separate field history while chat is suspended. Submission, EOF, Esc and interruption restore display, history and terminal mode. Typing/cursor edits remain visible with terminal echo disabled. `q`, spaces and digits are literal text during input. Readline/stream readers retain labeled fallback; `/cancel` belongs to the form. Secret fields retain their separate echo-suppressed reader.

The live editor uses a background-filled input area with a bold `❯` prefix and fine separators above and below. It keeps full-width borders out of the transcript and creates a text/cursor/history-navigation buffer for each submission. Its existing reader polls terminal size while idle; `InlineTerminalDisplay.refresh()` redraws on dimension changes. The built-in frontend and default embeddings use append-only main-screen output and redraw the live tail. Committed output belongs to native terminal scrollback, including after exit; the application cannot reformat it on resize. Drafts, cursor, previews and command candidates remain editable. Menus temporarily borrow an alternate screen. Plain readline prompts are the default; embeddings may explicitly request framed forms. Control keys and escape sequences edit that buffer; permission choices return a request reply without editing it. Submission history belongs to the editor, while an unsubmitted draft belongs to the current read. Generic `navigate_menu` handles wrapping and rejects numbered choices outside the displayed rows.

`InlineTerminalDisplay.set_choices(labels, selected)` replaces the input area with transient choice rows. A `❯` marks the current row; color-enabled terminals also highlight it. Arrow keys move the selection, Enter submits it, numeric shortcuts select directly, and Esc denies permission. The permission menu uses the host-provided session scope, respects terminal width/height and NO_COLOR, and clears on resolution. Choice redraws do not append menu rows to conversation history. Non-ANSI readers retain numbered line input.

`input_styles()` in [theme.py](theme.py) derives the input background and prompt
accent from the same palette as menus and rendering. `COLORFGBG` background 7 or 15
selects light mode; absent or other hints select dark mode. This is a hint, not an
actual background measurement. There is no transparency or terminal background
query. Body foreground remains the terminal default, and each row resets its
style. `NO_COLOR` disables fill and accents, retaining separators and the prompt.

`set_status_bar(left, right)` accepts opaque display strings and aligns them in a
single transient row; I/O knows no model, environment or command names.
`set_choices` also accepts generic `title`, `header` and `footer` text. Omitted
metadata is retained when the same labels move focus, and clearing labels removes
it. Wrapped details have a separate page offset controlled through the existing
editor's PgUp/PgDn keys. The choices stay visible on short screens.

Frames collect erasure, committed output, repainting and cursor restoration into
one write under the display lock. ANSI streams wrap the write in synchronized
output controls; support and visual smoothness depend on the terminal. Leaving
an alternate screen ends the frame before returning ownership. Unchanged
activity, completion, status and size updates write nothing. RGB components and
palette indices of zero are not interpreted as SGR resets during wrapping.

TERM, COLORTERM, COLORFGBG, NO_COLOR, locale, and stream capabilities affect display/input behavior. POSIX terminal control is required for live/raw input. Redirected streams use a deterministic fallback. Cell widths are approximations and display limits do not alter model context or persisted data. No model calls or configuration writes.

```bash
.venv/bin/python -m unittest tests.interactive.test_input_emphasis tests.interactive.test_line_editor tests.interactive.test_menu tests.workflows.test_terminal_interrupt -v
```

Checks use local PTYs and isolated streams.

Embeddings can explicitly select `fullscreen=True` for an application-owned
viewport. Only this optional mode uses the following history and copy controls.
`DisplayTranscript` accepts plain fragments or `update(source, formatter,
complete=...)` records. Formatting callbacks and visual wrapping are injected;
the module knows no Markdown, message roles, Session files or lifecycle state.
Cached layouts are invalidated by changed source or width. PageUp/PageDown and optional
SGR mouse-wheel input move a display-only anchor; Ctrl+End resumes bottom-follow.
Anchors use a record and visible-character offset, so appended text does not pull
a reader to the bottom. Width-dependent decorations, including table borders,
can shift the exact anchored row on resize. Draft text and cursor stay independent.

Fullscreen suspension disables mouse reporting and bracketed paste and restores
the shell screen. Reactivation restores retained display records, including after
menus; output received while suspended is buffered. The cache lasts for the
frontend's lifetime and is not persisted. Exit does not copy the alternate-screen
transcript into shell scrollback; use Session recovery to review saved messages.

Mouse capture defaults to off. F3 toggles wheel capture; its notice explains how to
restore native selection. F2 freezes an immutable layout view and releases mouse
capture while the live transcript keeps receiving output. Only explicit navigation
repaints that snapshot. Esc/F2 returns to the latest live history; resize, required
choices and suspension end copy mode. Other input is ignored in copy mode, apart
from cancellation. New data is retained once in the existing transcript; the fixed
view retains layout strings, not a second event or message store.

Main-screen menu lending uses `suspend(preserve_output=True)` to retain the
unfinished preview and buffer new assistant/tool output while another screen owns
the terminal. Reactivation appends completed buffered output once, then redraws
the current preview and draft. Ordinary `suspend()` finalizes the visible tail on
exit. Menu output uses its own stream and is not included in chat history.

The editor dispatches `ViewAction` values through `EditorDisplay`; it knows no
concrete display constructor. Field editing asks the injected display for a field
surface. `live.py` keeps the established constructors and imports available while
implementations live in their owning modules. I/O implementations do not import
that composition entry. No additional reader or application task is created.

`IsolatedLineEditor.set_completion_provider()` opts into a synchronous, injected
completion query. `CompletionState` owns selection and dismissal; acceptance
returns a replacement range edit without execution. The editor publishes a
`CompletionView` through `EditorDisplay.set_completions()`; display never queries
providers or interprets command names. Queries use Python text offsets; visual
wrapping uses terminal cell widths. The built-in frontend wires the command
adapter for its main-screen chat editor. Candidate changes erase only the live
surface before redrawing; they never rewrite committed history.

Candidate lists preserve the draft, have at most five visible rows and scroll to
the selected item. Very short screens reduce input padding to retain the input
and history viewport. Esc hides candidates until text/cursor changes; Up/Down then
returns to input history. Tab accepts a candidate; Enter always submits the draft.
Permission choices and copy controls take priority and clear candidates. Field
and hidden input do not query completion. Paste payloads bypass shortcut handling.
Candidate rows are transient display state outside the transcript and Session.

## Adapt structured input

`IsolatedLineEditor.set_input_adapter()` accepts a generic adapter for atomic
ranges, text updates, paste and explicit clipboard actions. I/O interprets no
image formats or paths. Fields and authorization choices bypass the adapter.
The existing reader owns Ctrl+V and bracketed paste; no second stdin reader runs.
See [Composer](../features/composer/README.md) for image draft policy.

Field and menu readers raise `InputEnded` on EOF rather than treating it as a selection or an explicit Quit. Ordinary line readers retain `None` for EOF. `InputInterrupted` represents local cancellation. Hidden TTY input accepts Esc and Ctrl+C without echo or history and restores terminal attributes on every exit. Local form cancellation does not consume EOF.
