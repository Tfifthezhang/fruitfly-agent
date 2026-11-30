# Inspect retained state

[Up: Terminal Features](../README.md)

`/memory` lists the notes loaded by the daily CLI, their directories, and the
latest automatic maintenance result. Edit the final Markdown files in your
editor. The next turn refreshes the effective notes. Project notes live in
`.fruitfly/memory/`; personal notes live in `~/.fruitfly/memory/`. A plain
Markdown file uses its filename as the listing label. Generated files include
attribution metadata above the body. Inspection makes no model calls.

Automatic upkeep publishes project notes and retains an internal batch journal
for recovery. An unknown call is archived; future evidence can be processed
independently. A failed refresh leaves the currently loaded notes available.

`/skills` lists installed Skills. Use `/skills read ID` to read a procedure.
Install with `/skills install SOURCE --project` or `/skills install SOURCE --user`.
For HTTPS ZIP sources supply `--sha256 DIGEST`. Use `/skills prepare ID` to stage
verified files in the active execution environment.
