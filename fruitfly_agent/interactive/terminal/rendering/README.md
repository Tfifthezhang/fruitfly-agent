# Terminal Rendering

[Up: Terminal](../README.md)

Present frontend events, canonical history, Markdown, and status. Rendering observes public views and does not submit work or activate runtimes.

| File / entry | Responsibility |
|---|---|
| [renderer.py](renderer.py): TerminalRenderer | Event display, stream output, history, and display cleanup |
| [tools.py](tools.py) | Shared bounded argument/result summaries and sensitive argument-name redaction |
| [history.py](history.py) | Static canonical conversation rendering |
| [panels.py](panels.py) | Generic read-only command sections, fine section headings and responsive text rows |
| [markdown.py](markdown.py) | Markdown formatting and streamed presentation |
| [welcome.py](welcome.py), [branding.py](branding.py) | Bounded welcome card, semantic multicolor fly assets and compact marks |
| [status_bar.py](status_bar.py) | Passive last-request occupancy and installed environment summary |
| [authorization.py](authorization.py) | Complete permission facts for a generic transient choice frame |

Use [Contracts](../../contracts/README.md) for event/status/history inputs and [I/O](../io/README.md) for safe text, terminal capabilities, and inline display primitives. This layer never imports features or TerminalFrontend.

`TerminalRenderer.write_command_result` renders an optional structured panel or
the existing text fallback. `panels.panel_result` builds both representations
from one panel, so snapshot commands retain identical sections in plain output. Panel rendering knows no command names or algorithm
implementations. ANSI section headings use fine rules and semantic accents; body text retains the
terminal's ordinary foreground. No full background title blocks are used. `NO_COLOR`, dumb terminals and redirected
output retain the same sections without ANSI styling. Narrow terminals stack and wrap
label/value rows, including wide characters; metadata control characters are
escaped. Panels do not create another input reader or change runtime state.

Submitted input is echoed once with an accented bold `❯` prefix, `│` continuation lines, and blank lines before and after it. Bodies keep their ordinary text weight. Resumed user messages have a bold **You** label. No full-row fill or width-dependent border is committed to scrollback; color-disabled output retains the prefixes and spacing. History display preserves full user/assistant text while omitting private reasoning, image bytes, and tool arguments. Tool output has explicit display bounds. TERM/NO_COLOR affect ANSI and color through the I/O layer. These presentation rules do not change canonical messages or model context. No model calls, tools, or persistence effects.

Live reasoning text, including Provider reasoning summaries, is hidden from the transcript. Existing activity events show reasoning status and elapsed time in the inline display; non-interactive output prints activity milestones without animation. Hidden reasoning deltas do not flush Markdown, add blank lines, or reset activity timing. Completion, failure, cancellation, and renderer cleanup clear the activity display. Hiding text does not reduce model reasoning usage or add model requests.

```bash
.venv/bin/python -m unittest tests.interactive.test_active_inspection tests.interactive.test_input_emphasis tests.interactive.test_terminal_renderer tests.interactive.test_markdown tests.interactive.test_welcome tests.interactive.test_conversation -v
```

Tool rows display the tool-owned action description with an explicit running,
completed, failed, cancelled or unknown-outcome marker. Arguments and elapsed time
use reduced emphasis. Tool names remain secondary metadata; rendering has no
branches for concrete tools. Unknown legacy outcomes display Finished rather than
Completed. Descriptions and tool text escape terminal control characters.

Default live tool output shares an 800-character display allowance per run because
the existing partial-output callback does not identify individual calls. Concurrent
starts do not reset that allowance. Final output has a bounded summary; failed and
cancelled results retain a bounded reason preview. Truncated live output has an
explicit omission marker. Display limits do not change stored tool messages or
model context; tool-side truncation still applies.

The built-in ANSI frontend commits completed assistant Markdown, history, welcome
and structured panels to native terminal scrollback. Its streaming presenter
replaces the unfinished tail and appends completed blocks once. Resize redraws
input and the live tail without rewriting committed history or replaying events.
Optional fullscreen sinks advertise `formatted_output`: rendering supplies a
width-dependent formatting callback and I/O owns caching and repainting without
importing Markdown. Those display records are process-local and are not model
context or a substitute for Session storage.

Tables wrap every cell into multiple lines and retain long paths/descriptions.
Very narrow windows use wrapped labeled records. The available width reserves the
terminal's final cell, preventing the right border from wrapping separately.
Paragraph soft breaks reflow as spaces; explicit Markdown hard breaks remain.
Code blocks retain literal lines and receive visual wrapping from I/O. Cell widths
use the shared Unicode approximation; complex emoji sequences may vary by terminal.
Append-only embeddings use the same streaming presenter; redirected streams keep
source Markdown.

Welcome layout measures glyph cell widths. At 80 columns and above, a rounded
card pairs a seven-row semantic fruit-fly mark with runtime details and command
hints. The card stops at 108 cells. At 56–79 columns, the full fly and command
hints share the top of the card so runtime details can span its full width.
Narrower layouts center the fly above the details and use compact marks only
when the full drawing cannot fit. Full paths wrap without ellipsis.
Brand assets contain no terminal logic; callers supply color capabilities and
theme. Narrow/short terminals may need native scrollback. Unicode cell widths
remain approximate across terminal fonts.

Welcome shows the activated model, prompt label, execution locations and session
state, with `/config`, `/resume` and `/help` hints. It omits Prompt hashes, component
counts and configuration drafts. Detailed runtime identity stays in `/status` and
`/context`. Long model labels and hints wrap to the supplied width. Welcome never
opens setup or reads configuration files.

Tool-owned `ToolPresentation` supplies deterministic operation, target and result
summaries. The renderer retains category/status colors and output bounds; it adds
no classifier model. Managed starts display Running. `ManagedOperationChanged`
reports terminal background state with a handle and elapsed time, without changing
Agent control flow or generating a conclusion.

Image draft markers use the ordinary input surface and cursor offsets. They are
transient editor state, not additional Session messages. See
[Composer](../features/composer/README.md) for selection and deletion behavior.

## Read elapsed time and usage

Visible response boundaries retain an elapsed-time marker before the answer.
Completed, cancelled and failed submissions show total elapsed time when supplied.
`formatting.py` formats duration and compact token units without changing events.
Parallel child durations are not added to the parent wall time.

## Render colors and permission facts

Rendering consumes [Theme](../io/theme.py); it does not detect terminal state in
pure formatting functions. Markdown selects the existing Pygments basic,
256-color or true-color formatter from injected capabilities. Code keeps literal
body lines without per-line border characters. Tables retain multiline wrapping
and record fallback, with rounded outer corners.

The built-in inline frontend keeps authorization facts and choices in one
transient frame. Numbered/redirected rendering retains complete text. Resolution
clears the frame and commits one decision receipt. Formatting never grants a
permission or changes request identity.

Command summaries use `Theme.box_card` on wide output and stacked open rows below
54 cells. Plain text fallbacks keep complete rows without card borders. A neutral
`CommandMeter` supplies recorded input, window and reserve; rendering never parses
command names or requests measurements. Long command output and document bodies
remain unframed.
