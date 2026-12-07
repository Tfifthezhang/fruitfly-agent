# Start an interactive session

[Up: Terminal Features](../README.md)

`TerminalStartupFrontend` in [menu.py](menu.py) displays an offline
[`StartupSnapshot`](../../../contracts/startup.py) and returns an explicit
startup action. Incomplete configuration focuses Configure. Run supplies
non-secret model, execution and session descriptions.
Configuration completeness does not establish network availability.

Run opens the [shared configuration editor](../configuration/README.md) on a
Configure choice. Saving returns to this panel without starting resources.
When a draft is pending, the panel identifies a Start that first saves it and
offers **Start with saved configuration** when the saved settings are ready.
Choosing the saved settings leaves the draft available in the editor.
Choose **Working directory** to select the local workspace for configuration
and startup. Only Start prepares and starts an Application. A recoverable startup failure
returns here with its reason; configuration remains available. There is no
automatic local fallback. Cleanup failures end the process instead of retrying.

`wait_for_start(task, environment=...)` displays progress and waits for a
host-created task. Ctrl+C cancels it and waits for owner cleanup. Raw terminal
input uses bounded polls; numbered input uses SIGINT without a concurrent line
reader. The previous signal handler is restored after every attempt.
Application retains lifecycle authority; the panel never constructs a runtime.
`lend_input()` suspends startup key polling while the host's external-service
confirmation owns input, so approval and cancellation cannot consume each other's keys.

The panel uses the existing menu renderer, numbered fallback and transient
screen. It owns no configuration, persistent state or environment variables.
An unreadable or malformed configuration source opens a recovery screen with
its diagnostic. Edit the file externally, then select Reload configuration or
Exit. The startup panel also offers Reload configuration when an already open
source changes and there is no pending draft. Extension loading happens after the system document has been read. See [Run startup](../../../../run/README.md#start-from-the-cli).

```bash
.venv/bin/python -m unittest tests.interactive.test_terminal_startup tests.workflows.test_startup_recovery tests.workflows.test_startup_terminal -v
```

These checks use fake Providers and SSH, plus local terminal processes. They
do not establish compatibility with a real remote server.

## Select and rename projects

Projects lists recorded local and SSH execution workspaces. Rename accepts Unicode
and Restore default name derives the label from the execution directory. Select
returns to startup; Start opens resources. SSH selection verifies the resolved
workspace identity against the selected record. Legacy entries request a directory.
Pending configuration drafts must be saved or discarded before switching.
