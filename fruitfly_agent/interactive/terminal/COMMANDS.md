# Terminal commands

[Up: Terminal](README.md) · [First session](../../../GETTING_STARTED.md)

Use `/` for the available commands. Some commands require an enabled host
service. Use the links below for common tasks.

[Daily commands](#daily-use) · [Model switching](#switch-models-and-start-fresh) · [History](#restore-a-conversation) · [Images](#attach-local-images) · [Approvals](#respond-to-permission-requests) · [Memory and Skills](#inspect-retained-content) · [Plan](#follow-an-objective) · [Tasks](#inspect-subagents)

## Daily use

| Need | Action |
|---|---|
| Start | Run `python -m fruitfly_agent`; complete configuration connects once in a real terminal. Incomplete configuration, `--configure` or recoverable failure opens the offline startup panel. |
| Configure | `/config`; apply the draft to this conversation, continue configuring, or discard changes. |
| Select a prompt | **/config → Base prompt** or `/config`; preview and confirm. |
| Complete a command | Type `/` or a prefix, use ↑↓ to select and Tab to fill it; Enter submits the current text, Esc hides suggestions. |
| Copy text | Use native terminal selection and its copy shortcut. |
| Browse earlier chat | Scroll with the terminal's mouse wheel, touchpad or scrollback controls. |
| Inspect activity | `/status`: active model, prompt, workspace, environment, tools, services, approvals and session counts. |
| Inspect context | `/context`: recorded input, output reserve, remaining capacity and active context pipeline. |
| Switch model | `/model [ALIAS]`: save and apply a configured model while retaining the conversation. |
| Start fresh | `/new`: start an empty Session in this workspace using saved configuration. |
| Follow work | `/plan` shows the active objective, items and blockers. See [controls](#follow-an-objective). |
| Share a local resource | `/resource PATH` retains a file and submits its Session reference. |
| Inspect tasks | `/tasks`: one snapshot of subagents and background operations. |
| Cancel active work | `/cancel` or the first Ctrl+C; clear pending Application input. |
| Exit | `/exit` or a second Ctrl+C within three seconds; drain cancelled work before resource cleanup. |
| Clear a draft | First Ctrl+C while idle; normal submitted input resets the double-press interval. |
| Restore a conversation | `/resume` to choose a session; `/resume PATH` to switch directly. |
| Switch a local workspace | Choose **Working directory** before starting, or use `/cd PATH` to open a fresh session in another workspace. Use `/cd` to display the current execution directory. |
| Review live details | `/trace` |

Paste the entire directory after `/cd`. For example, `/cd ~/technical write`,
`/cd "~/technical write"` and `/cd ~/technical\ write` select the same path.
The command preserves spaces inside the path. Use `/cd` alone to check the result.

## Complete a command

The built-in ANSI chat editor suggests registered commands as you type the first
slash token. Candidates show descriptions and argument usage. Up/Down selects a
candidate; Tab replaces only the command token and keeps surrounding text. Enter
submits the existing draft without accepting a suggestion. Esc hides the list until
the text or cursor changes and restores normal input-history navigation. Candidate
rows scroll within a bounded area and are never added to conversation history.

Ordinary text, command arguments, multiline input and multi-segment paths do not
trigger suggestions. Bracketed paste retains literal tabs and newlines. Permission
input, copy mode and configuration/secret fields take priority. Redirected and
non-ANSI input keep their existing line behavior. Completion makes no model,
filesystem or command-handler requests.

## Read the live status strip

The input area uses fine separators and a low-contrast surface. Its status strip
shows the active model, last-request context occupancy, queued inputs and committed
compactions when available. `~` marks an estimate; same-model reported input is the
fallback. Missing measurements remain unknown. Percentages above 100% remain
visible; the visual bar stops at full. The environment label uses the installed
execution description and existing health observations, without extra probes.
Resizing updates this transient area without rewriting native scrollback.

Colors use [one semantic theme](io/theme.py), with true color, 256-color, basic-color
and plain fallbacks. `NO_COLOR` disables styling while retaining cursor controls
needed for editing. Menus batch frames instead of clearing the entire screen on
each key; synchronized rendering depends on terminal support. Unicode widths are
approximations. Code has a language header and no per-line border, so selecting
its body adds no decorative guide characters.

## Switch models and start fresh

`/model` opens a configured-alias picker. The active marker comes from the running
manifest, independently of the saved selection. Focus previews authentication,
credential availability, connection and configured limits. Enter saves and applies
the alias; `/model ALIAS` selects directly. Add or manage models opens existing
setup and leaves any staged edits for explicit `/config` review.

Both `/model` and `/new` require idle work and no unsaved configuration draft.
Use `/config` to apply or discard a draft first. Missing model credentials borrow
the existing secret/account forms. Failed application retains the incumbent,
conversation and draft for `/config` retry. Model replacement recreates temporary
approvals and component state. It does not make a model request.

`/new` reloads saved configuration through Application and opens a new Session.
Old Session files remain available through `/resume`. Input text and pending image
attachments clear after a successful Session change. Failure retains the old
conversation and input. External changes to saved settings take effect on reload.

## Read context capacity

`/context` reports the last prepared-input estimate for the current model, or a
matching Provider input receipt. Estimates carry `~`; neither value includes unsent
input or recomputes the next request. Missing measurements and capacity are unknown.
The meter separates input, output reserve and remaining window space. Its input
percentage uses the full window; input-capacity pressure uses window minus reserve.
Colors warn at 70% and become an error at 90% of input capacity. Bars stop at full;
percentages above 100% remain visible. Remaining capacity clamps at zero. Unknown
reserve remains unknown rather than becoming zero. No tokenizer, disk read, model
request or context preparation runs during inspection.

Default `/help` groups ordinary commands. `/help all` additionally shows
`/permissions`, `/trace`, `/history` and `/cancel`; detailed help and completion
keep them discoverable. `/history older` can read messages not yet in terminal
scrollback. Command counts follow the host's available capabilities.

## Restore a conversation

After successful `/resume` or interactive startup with `--resume`, the terminal appends the original conversation in chronological order, followed by an end marker and the normal input prompt. User and assistant text is complete; ANSI terminals format assistant Markdown. Use native terminal scrollback to review earlier turns. Menus restore the main screen without replaying runtime events. Linear fallback remains available for other streams.

Tool calls show names without arguments. Tool results show at most 800 characters per message and explicitly mark omitted output. Images show attachment/media-type markers; reasoning shows an omission marker. Internal context summaries and transient activity events are not replayed. History display makes no model requests, executes no tools, and writes no messages. Context reduction may still affect the context sent to the model.

Cancelled or failed restoration keeps the current session and does not display the target history. Embedding hosts can optionally expose `conversation()` using the [Interactive views](../README.md#state-and-events); existing terminal hosts without it continue to work. A single-task CLI run with `--resume` continues saved context without printing the historical conversation.

## Attach local images

Paste a clipboard image with Ctrl+V in the live editor, or drag image files
into the prompt. Quoted and shell-escaped dropped paths are supported. In plain
input and redirected streams, use `@"local/image.png"`; a complete standalone
image path is also accepted. Ordinary prose mentioning `file.png` and fenced code
are not image selections.

The input shows numbered attachment markers. Left/Right treats each selected marker as
one item; Backspace/Delete removes it. Markers are backed by frozen file content;
manually typing a marker does not attach a file. Enter submits text and media, including attachment-only messages. Rejected input stays editable for retry. Successful
submission clears the draft; switching sessions or Ctrl+C clears pending input.

Paths resolve in the local workspace even when tools execute over SSH. Clipboard
reads occur on the machine running the CLI: a CLI launched on a remote SSH host
cannot read the client computer's clipboard. macOS uses osascript; Linux uses an
available wl-paste or xclip. Missing clipboard support retains path input; no
system tools are installed automatically. Plain/readline input uses paths.

The host validates declared modalities and accepts up to eight images,
10 MiB per image and 32 MiB total media. Use `@"meeting recording.m4a"` or
`@demo.mp4` for local audio or video. Long recordings can use
[timed reads](../../lab/tools/media/README.md). See [Composer](features/composer/README.md) and
[Run image input](../../run/README.md#submit-images). The CLI `--image` option
remains available for one-shot tasks.

## Configure

Use Configure in the [startup panel](features/startup/README.md), `/config` in chat,
or `--configure` to open the shared editor first. Missing required inputs use the
host-supplied setup forms. Startup edits offer **Save and return**, Continue or
Discard; saving makes no connections. Start session connects resources, and startup
failure or cancellation returns to the panel after cleanup. **Restore default
configuration** appears immediately before Done in configuration. It
stages the default prompt, mechanisms and bindings while preserving the current
model and credentials. Review and apply the draft to this conversation,
continue configuring, or discard the changes.
Default files are edited manually. No permission configuration page is supplied.

| Menu | Behavior |
|---|---|
| Model / Base prompt | Stage the model and prompt for review and explicit application. |
| Add model… | Choose API or Subscription access. Review model settings and stage them. Account authorization can contact a service independently. |
| Set API key… | Stage a missing credential for the selected model; the menu shows only set/missing status. |
| Tools → Set up… | Select a web service and optional key variable, enter a hidden API key, and stage until configuration save. Direct fetch skips key input. |
| Context, Tools, Environment | One row per mechanism; focused descriptions appear in a focused detail pane. Enter opens settings or algorithm choices; Space on a mechanism row enables/disables. |
| Context sections | Augmentation groups Skills, Memory, Knowledge and HTTP; externalization and reduction remain separate sections on the same page. |
| Algorithm selector | Multiple implementations use inline radio choices. A sole implementation opens settings directly when declared; no redundant selector or Details row. |
| User inputs | Edit declared paths, initial text and endpoints with visible input; tune internal parameters in YAML; see the [configuration guide](../../../CONFIGURATION.md). |
| Prompt results | Current configuration/profile's latest task-scoped prompt candidates, plus built-ins and current selection |

Expanding a prompt group does not change configuration. Choosing a prompt opens a
full preview and confirmation. **Save and apply to this conversation** submits the
draft to the host, which starts a replacement before committing files and
switching. It retains the Session file and messages. Failure retains the incumbent
and draft, restoring files written by a failed commit. Success prints a short
confirmation and keeps the chat display. Approval grants and transient component
state are recreated. See
[Configuration](../../../CONFIGURATION.md#apply-settings-to-the-current-conversation).

For service selection, model limits, capabilities and hidden key input, see
[model setup](../../run/configuration/MODELS.md). Press Space or Enter to
toggle a capability. Choose Continue to confirm. Use `/cancel` or EOF to
leave a form without staging changes.

Enumerated fields use registered choices with arrow-key selection and Enter confirmation; line-based menus use numbered choices. The same chooser serves editable mechanism parameters and setup forms. Unknown choices remain invalid in host validation.

Mechanism forms refresh credential requirements from pending non-secret field
values before hidden input. Switching a service or key variable changes the
binding within that form. Type **/clear** inside an ordinary field to empty it. Required fields still need a value. Hidden input and review reuse the model form's echo,
history, cancellation and staging behavior. The host owns secret-file writes.

## Inspect the active harness

The welcome block and `/status` distinguish the local workspace from the
active file/Bash execution environment. Local execution shows its directory;
SSH execution also shows the server and port. Long locations wrap completely.
Sessions, configuration and context resources remain local. These views describe
the activated runtime, not a configuration draft or a continuous connection-health
check. Failed replacement retains the previous target. Hosts without execution
metadata show Unavailable rather than assuming local execution.

`/status` reads one supplied snapshot. Its runtime, environment, tools and service
sections describe the activated configuration. Unknown component categories remain
visible. `/context` shows the active augmentation, externalization and reduction
phases, including explicit Not enabled states and extension phases. Inspection
starts no work and never queries model or tool services.

Wide query summaries use bounded rounded cards. Narrow output stacks and wraps
complete values. Long task output and document bodies retain open text for copying.
Color is optional; labels and state symbols retain their meaning without it.

## Respond to permission requests

The real interactive terminal presents the tool, operation, canonical targets, command/code when applicable, and the scope of session approval. The ANSI permission frame shows English options with a moving `❯` and a highlighted current row; NO_COLOR keeps the marker. Up/Down moves the selection and Enter confirms the selected option. The initial selection is Allow once. Numeric shortcuts **1**, **2**, and **3** choose Allow once, the displayed scope for this runtime session, and Deny respectively; Esc also denies. The menu clears after resolution and leaves a one-line decision receipt.
PgUp/PgDn reviews long targets and commands in the live frame; details and choices
share one input owner. Ctrl+C cancels the run.

The existing input reader routes approval keys; no second stdin reader is started. Ordinary non-ANSI TTY input uses numbered choices followed by Enter. Redirected input does not enable confirmations and therefore cannot silently approve local execution or external file operations. `/permissions clear` revokes remembered approvals while normal command input is available; use Esc to deny an active prompt.

Local execution approval is not a sandbox. Approved Bash or Python retains current-user filesystem/network access. The terminal shows this boundary beside execution confirmation. File directory approval is separate from local execution approval.

Optional [MCP services](../../lab/mcp/README.md) require a separate local-process
startup review before ordinary input starts or while configuration input is lent.
The review shows command, arguments, directory and injected variable names, never
resolved secret values. Redirected startup is denied. External tool calls use the
normal approval frame with grants scoped to one tool and frozen runtime identity.
`/status` shows tool services separately from the file/Bash execution backend.

## Inspect tool execution

Tool calls show a readable action and operation arguments, then an explicit result
status and elapsed time when available. Labels and call descriptions come from the
tool declarations; the terminal does not interpret individual tools. Errors and
cancelled calls have distinct markers, including when no success hook ran.

Live tool output and final summaries have display bounds. Omitted live output has
an explicit marker. These bounds do not alter stored messages or model context.

Structured tool summaries come from owner-declared deterministic callbacks, with
bounded fallback output. They add no model requests and keep the existing colors.
Live fragments include their tool-call identity. Background starts remain Running;
`/tasks` lists retained handles and elapsed time, and
`/tasks cancel HANDLE` requests scoped cancellation. Completion notifications
report observed state and do not generate assistant conclusions or restart a turn.
Assistant intent and progress wording belongs to the configured base prompt.

## Inspect retained content

| Command | Effect |
|---|---|
| `/memory` | Show the active memory location and status. In Markdown mode this is the only memory command. Edit the files at the displayed path. |
| `/skills` | List available procedures. |
| `/skills read ID` | Display one procedure. |
| `/skills create INSTRUCTION` | Submit a creation request using the installed creator procedure. Model charges may apply. |

Hosts with managed memory operations also support `/memory details` for
counters and batches, `/memory run` for maintenance, and `/memory retry OPERATION`
for explicit retry. Maintenance may contact a model. The
[retained-state feature](features/retained_state/README.md) lists and reads
content without model requests. Research proposals use the separate experiment CLI.

## Inspect subagents

`/tasks` reads the latest child execution snapshot, including while the main
task runs. `/tasks agent AGENT_ID [RUN_ID]` shows execution state, cleanup, actual
model, activity, known usage and bounded results. Disabled and empty states are
explicit. Each invocation takes one snapshot without automatic refresh. Counts
separate unique agents, retained executions, displayed executions and configured
concurrency. State totals cover all retained executions; task blocks keep the
snapshot order and show at most the latest 50 records. Task previews are limited
to 160 characters with an omission marker; full IDs wrap without truncation.
Exact IDs can inspect older records. Details separate task, status, recorded usage
and results, retaining both errors and summaries. Running usage may be incomplete;
unknown values stay unknown. Resource retirement warnings remain visible even
when the snapshot is empty. [The handler](features/tasks.py) uses a public monitor only,
starts no model work and does not create another stdin reader. `/help` and command
completion discover it through the ordinary command registry.

For background work, use `/tasks operation HANDLE [OFFSET]` with a nonnegative
offset. Use `/tasks cancel HANDLE` to request cancellation. The handle in an
inspection command is always interpreted as an operation identifier.

## Find commands and observe background output

`/help` uses effective command declarations and compact grouped panels. Use
`/help COMMAND` for arguments or `/help all` to include diagnostic commands such
as `/trace`. Custom and overridden help handlers retain dispatch priority.
`/tasks` takes one snapshot per invocation and displays count, state totals
and individual task blocks with full handles, descriptions, elapsed time and up to
three recent output lines. Empty descriptions are explicit. Both inspection
commands use responsive sections with the same plain-text fallback; neither
starts work or refreshes automatically.
`/tasks operation HANDLE [OFFSET]` reads at most 12000 characters of retained output
without consuming model polling state. Offsets refer to the current bounded
output snapshot, which can change while running. Cancellation remains explicit.

Menu interaction owns Ctrl+C while input is lent: it cancels the interaction and returns to chat without counting toward the chat double-interrupt exit. Esc cancels a field or returns from a menu. Input EOF ends interaction without saving or applying staged changes; unsaved in-memory drafts do not survive process exit. Explicit account authorization remains independent of configuration drafts.

## Follow an objective

Use `/plan` to list work and `/plan ID` or `/plan NUMBER` to inspect an item. Use the stable ID for changes. Use `/plan history`, `/plan checks` and `/plan blockers` for focused views. Progress lines show the saved revision and completed count. A clarification appears beside the waiting item. Reply normally.

`/plan pause` records a pause and requests cooperative cancellation. `/plan continue` submits a continuation for review. While idle, `/plan accept ID` records your acceptance of completed work. Use `/plan checks` to inspect acceptance, verification receipts and unsupported explicit claims in the last report. The command `/plan cancel ID` cancels an item and `/plan reopen ID` invalidates dependent work. These controls do not undo external effects. Enable [task-management](../../lab/agents/task_management/README.md) to track objectives.

`/resource PATH` copies one explicitly selected local file into Session storage and submits a scoped reference. Only share files the model may inspect. File size uses the attachment limit. Supported views depend on the enabled tools.
