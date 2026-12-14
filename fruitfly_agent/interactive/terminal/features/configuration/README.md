# Configuration Feature

[Up: Terminal Features](../README.md)

Use `TerminalConfigurationFrontend` as the menu entry and `configuration_handler` to bind the command flow. Public entries are exported by this feature package. Consume [interaction contracts](../../../contracts/README.md) through explicit capabilities.

| File | Responsibility |
|---|---|
| [menu.py](menu.py) | Menu events and injected configuration operations |
| [navigation.py](navigation.py) | Pair each displayed row with its action, including optional profile and network controls |
| [review.py](review.py) | Display the draft summary and collect the save, return or discard decision |
| [problems.py](problems.py) | Display configuration issues with a return path |
| [presentation.py](presentation.py) | Pure projection of configuration snapshots into generic menu rows and stable action identities |
| [command.py](command.py) | Busy feedback, menu lending, injected configuration application and saved/active feedback |
| [forms.py](forms.py) | FormIO and shared value/field selection with distinct cancellation |
| [model_setup.py](model_setup.py) | Model fields, capability forms and review |
| [mechanism_setup.py](mechanism_setup.py) | Registration-driven guided settings, hidden credentials, per-field retry and review |

`run_for_startup()` and `run_for_active_session()` share the same editor, forms,
draft handling and confirmation loop. Startup offers **Save and return**, saves
offline, and returns a `ConfigurationEditResult` to the host's
[startup panel](../startup/README.md). It never requests a session launch.
Save and return can persist valid settings with missing runtime credentials.
The startup panel identifies incomplete setup and disables Start until it is resolved.
Save failure retains the draft for retry. Model inspection and setup errors return
to configuration with a notice; malformed catalogs never become an empty saved
catalog. The host reports source paths and YAML locations without source excerpts. Active-session confirmation retains
**Save and apply to this conversation** and delegates persistence to Application.
Leaving the shared editor never starts a repair wizard or discards a draft
implicitly. Return with draft keeps confirmed edits available in the current
process. Review changes describes pending edits without showing credential values.
Switch profile selects which profile to edit when several are available.
Incomplete configuration remains visible on the startup panel, where
Start stays unavailable. Unsaved edits still require save, continue, discard or
close-with-draft confirmation.

The standalone embedding helper `run()` returns launch intent for complete configuration without reading
input or rendering a home menu. `run(configure=True)` opens the configuration
editor before startup. Missing model selection, credentials and enabled mechanism
inputs invoke injected setup services. Cancellation resets staged changes and
returns without starting a Session. Repairs and explicit edits offer Save and
start, Continue or Discard; ready synthesized defaults save without a chooser.
Read-only configuration supports review without saving. An optional
`DefaultConfiguration.restore_defaults()` capability adds **Restore default
configuration** immediately before Done in configuration. It stages a draft through
the host; apply, continue and discard choices apply. Read-only default
controllers expose review only. No permission settings page is supplied.

The host ConfigurationController owns choices and persistence. ModelSetupService owns validation and credential staging. Forms use explicitly supplied selection, rendering, reader, and staging operations; they do not access a menu owner's private methods. Credential values bypass readline/history and are absent from views and review text.

**Configuration issues** lists affected profiles, source locations and blocked
operations. Selecting a model or component issue opens its repair page. A missing
executor or credential can block Start while the valid draft remains savable.
**Review changes** shows affected components and write destinations. Credential
values stay in the private draft and are excluded from the review.

After capabilities, model setup edits host-supplied `parameters` as a complete
JSON object. New API entries start with `{}`. Blank accepts the displayed
mapping; an explicit `{}` clears optional overrides and requests service defaults. Invalid values retry before reading credentials. Back returns to
protocol selection; cancellation stages nothing. Model review displays the exact
edited parameters and transport defaults. ANSI review has Next/Previous pages so
long mappings remain readable; numbered output prints the complete review.
Confirmation stages the defaults through the host. Service metadata stays in Providers.

Model setup first selects API or Subscription access. API setup selects a
host-supplied service and opens a protocol menu before model fields. Subscription
setup uses account authorization and the cached directory, with possible network
authorization and refresh operations. Account writes are independent of draft
saving; discarding the model draft does not sign out the account. Back returns to services; `back` from text fields returns
to protocols. Per-service/protocol drafts retain edits, while new protocol choices
refresh addresses and defaults. SDK is a host-resolved constant, never a question,
and appears in review. Quit or field cancellation leaves no staged model.
The terminal does not classify vendors, map protocols to SDKs, or construct clients.

Subscription model review returns to the model directory on Back or cancellation,
including after a duplicate-label error. Only **Stage model** validates and stages
the model; a failed validation allows another label without changing the draft.
Staging a model from Connections returns to Configuration for review and saving.
Cancelling model selection keeps Connections open. Back from Connections returns
to its caller without changing the model draft.

`ModelSetupService.field` refreshes protocol-dependent field defaults. The host's
protocol description warns that some models may not support the chosen protocol.
There is no model-specific capability enforcement. Protocol IDs and choices come from the host;
unavailable choices never become free-text input. Ambiguous SDK resolution reports
a configuration error without staging.

Optional `MechanismSetupService` supplies backend-neutral forms declared in
Catalog. Enabling a mechanism opens its guided setup only when settings or
credentials are missing. Complete saved or staged settings are reused directly;
disabling a mechanism retains its parameters and credentials. Expansion
offers **Set up…** even when disabled. Staging enables the configured mechanism
and resolves conflicts; cancellation preserves the original selection. Starting
a new session first repairs enabled mechanisms with missing setup information.
Hidden fields use the shared [secret reader](../../io/secret.py), also used for model keys; blank reuses an
existing value, and invalid/missing fields retry without echoing secrets.

In an active conversation, the menu returns application intent without saving.
The confirmation offers **Save and apply to this conversation**, **Continue
configuring**, and **Discard changes**. It omits unchanged prompt labels.
The command restores the chat screen, then requests the injected
`apply_configuration` operation. Application and its host own assembly, recovery,
persistence, replacement and cleanup. A missing operation or application failure
retains the draft and conversation; `/config` opens them for editing or retry.
Success prints a short confirmation without repeating the welcome page or saved
history. The CLI saves offline before returning to its startup panel. Model form
inspection makes no Provider requests. No algorithm admission or lifecycle checks
are implemented in the menu.

Input and terminal control come from [I/O](../../io/README.md); display comes from [Rendering](../../rendering/README.md). This feature cannot import other features or Application/Session implementations. No new environment variables.

## Browse components

Component rows show a checkbox, a name, and the selected implementation when a
choice group has multiple options. Enabled/Disabled text is omitted. The focused details show registration-owned explanations, setup state, declared
input values, effects and dependencies. Wide terminals put details beside the list;
small screens stack them below it. PageUp/PageDown pages the details. Focus and selection remain independent.

| Structure | Enter | Space |
|---|---|---|
| One implementation with declared inputs or setup | Open its settings | Enable/disable through the host |
| One implementation without settings | Keep the current view | Enable/disable through the host |
| Multiple implementations | Expand/collapse inline radio choices | Enable/disable the group |
| Radio option | Select through the host | No change |
| Settings field | Edit the declared value | No change |

A settings arrow appears only when settings exist. Disabled single implementations
can be inspected without enabling them. Multiple implementations expose Settings
for the active option. A disabled group shows a selection hint rather than the
first implementation's description. Required groups cannot be disabled; reenabling
remembers the last selected algorithm. The initial toggle uses the group’s original installation priority independently of menu order. Missing setup still invokes the registered
wizard before activation. Only declared `input_parameters` are editable; internal
tuning remains in YAML. Browsing, expansion and cancellation do not stage changes.

Context uses nonselectable **Context augmentation**, **Context externalization**
and **Context reduction** headings from `display_section`/`context_phase`. Skills,
file memory, knowledge and HTTP remain peers under augmentation. Back returns from
settings, collapses an expanded group, or returns to configuration. Stable action
identities retain focus after selection, editing and snapshot refreshes. Draft
changes show Modified until applied or discarded.

Lab owns descriptions, groups and field declarations. Run projects them into
renderer-neutral configuration contracts. `presentation.py` consumes those values
without a controller, file access or mutations. `menu.py` owns browsing state and
routes confirmed operations to the injected controller. The shared
[I/O renderer](../../io/README.md) knows only generic rows and `MenuHelp`, not
component IDs or Catalog. No new registry, configuration fields or runtime state
are introduced. Registered source/guide paths remain metadata but are not shown
in daily menus; there is no Details row or configuration-path banner.

The focused explanation is separate from inline values, validation errors and
save feedback. It uses reduced emphasis, not a smaller terminal font. Small ANSI
screens scroll the list and reduce padding; numbered fallback prints complete
focused explanations. NO_COLOR preserves symbols and hierarchy. Declared-field
input retains its menu and focus; Enter submits, blank preserves the value and
Esc or `/cancel` cancels. The host remains authoritative. Prompt previews and
model/default reviews retain their complete text and pagination.

```bash
.venv/bin/python -m unittest tests.interactive.test_terminal_configuration tests.run.test_model_setup tests.interactive.test_extensions -v
```

Mechanism setup and ordinary parameter editing render enumerated fields through
`forms.py`. Options come from host field metadata, never a terminal-owned service
list. The selected original value remains separate from its display label;
`CANCELLED` differs from false, null and empty values. ANSI menus use arrows and
Enter; line menus use numbered options. Host validation and staging remain the
same. Model and mechanism flows depend on shared forms and I/O; neither imports
the other's helpers.

## Connect subscriptions and browse model directories

`model_connections.py` renders injected account, storage, browser authorization,
reauthorization and sign-out operations. `model_picker.py` searches and pages local
model metadata, supports favorites/recent models and stages only the selection.
Add model opens a separate access menu before listing API or subscription services.
Backing out of account authorization returns through credential storage to the
account menu. The subscription picker groups model rows, search, directory refresh,
pagination, and navigation. Focused model details include capabilities and
published rates when available. The same
configuration menu exposes Connections and Advanced model settings. No terminal
service list, HTTP client or credential file reader is introduced. Auth callbacks
use a single terminal input owner; manual callback URLs use hidden input.
Account authorization is independent of the draft. Model changes still require
save/apply, and cancellation retains the active model. See
[connection semantics](../../../../providers/connections/README.md).

Wide interactive terminals show the model list beside the focused model's
details. Page capacity follows terminal height. Resize keeps the focused model
when it is still present and switches to a single column when space is limited.
Page Up and Page Down scroll the detail column. Search, refresh, pagination,
and Back remain in separate groups. The numbered interface uses fixed-size
pages. Back from model review returns to the model directory without staging.

The picker uses the same page capacity when entering a page and rendering live
updates, so short terminals can traverse every model without repeating a page.

For a static subscription key, the account picker can select an existing
workspace secret variable by name. When a model directory declares supported
request values, **Advanced settings** shows those choices. **Service default**
leaves the option unset.

Model and account forms cancel on Esc or Ctrl+C without staging unfinished values. Previously staged configuration remains available. Quit on the save/apply confirmation retains the draft; only selecting Discard changes resets it. Command-level cancellation returns to chat; EOF ends input without saving or applying the draft. Authorization cancellation closes the pending attempt without reporting an authorization failure or signing out an existing account.

## Edit network routes

**Network and proxy** shows all services on one page under API key, Subscription
and Services. Space or Enter switches a service between Direct and Proxy. The
Add proxy… / Edit proxy… row edits the address used for newly selected Proxy routes. Direct
ignores terminal proxy variables. Existing environment routes are labelled as
Terminal environment, and differing connection routes show Mixed. It stages policy through the
host controller. Save and apply activates the staged settings through the
ordinary configuration transaction. See [Network routing](../../../../network/README.md).

## Read draft summaries

The main page shows Saved or Unsaved changes and the issue count. Rows expose
current draft values beside their labels; these are not necessarily the active
conversation's values. Save and apply retains the existing host transaction.
Model and component forms share a compact step-progress indicator. The common
menu theme also applies to account and network screens. Wide subscription model
screens batch redraws without clearing the entire screen per key.

## Use the configuration overview

Core groups Model and Base prompt. Runtime categories come from Catalog feature
metadata. System contains network routes, profile selection, configuration issues,
review, defaults and Done. Values describe the editable configuration; Saved
configuration does not assert that this conversation uses those values. The active
runtime is available through `/status` and `/context`.

Prompt browsing previews the focused instruction in the shared detail area.
PageUp/PageDown makes the full text accessible. Wide raw-key menus stage the
previewed prompt with Enter; narrow and numbered menus retain preview confirmation.
Browsing and paging do not stage edits.

[model_command.py](model_command.py) registers `/model [ALIAS]`. It reuses this
feature's model and credential forms and the host's ordinary save/apply transaction.
Existing drafts block quick switching; failed application retains its draft. The
active marker uses `InteractiveStatus.model_profile`, supplied from the active
manifest. Optional model descriptions expose configured limits and connection
identity without secrets. Management stages edits for later explicit review.

## Configure work and context

**Agent workflow** lists Task management, Task verification, Work products
and Subagent in menu order. Choose **Context** for Task context or expand
**Externalization** to choose Selective externalization or Programmatic Context
(RLM). Category help comes from the snapshot and falls back to generic guidance.
Actions use stable IDs even when labels or menu positions change.
