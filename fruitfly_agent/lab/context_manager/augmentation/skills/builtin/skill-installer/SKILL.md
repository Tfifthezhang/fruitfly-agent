---
name: skill-installer
description: Use this skill when the user asks to install a Skill from a URL, GitHub repository, owner/repo shorthand, or local directory into the current project or global user skills.
---

# Skill installer

[Up: Built-in coding Skills](../README.md)

## Overview

Fetch, inspect, normalize, and register external Skills into the host library using standard local tools and the `install_skill` tool. Never edit `state.json` or internal `.fruitfly/state/` files directly.

## Step 1: Fetch and inspect the source

1. Create a temporary directory using a resolved path (`python3 -c 'import tempfile; print(tempfile.mkdtemp(prefix="fruitfly-skill-"))'`).
2. If the user gave a remote URL or `owner/repo` shorthand (for example `https://github.com/owner/repo` or `owner/repo`), shallow-clone it into `<tmp>/repo`:
   ```bash
   git clone --depth 1 <https_url> <tmp>/repo
   ```
   If GitHub is slow or times out, retry with a reachable GitHub mirror or proxy configured in the environment. If the user gave a local directory path, inspect that path directly without modifying it.
3. Find all `SKILL.md` files (excluding `.git/`, `node_modules/`, and `tests/`). If the repository mirrors the same Skill across multiple tool folders (such as `.claude/skills/`, `.cursor/skills/`, `plugin/skills/`), deduplicate by Skill name and prefer `skills/<name>/` or `plugin/skills/<name>/`. Also inspect top-level `README.md`, `package.json`, `pyproject.toml`, or `requirements.txt`.

## Step 2: Resolve selection and scope

1. If multiple `SKILL.md` files are found and the user did not specify which Skill(s) to install, list their names and short descriptions and ask the user which one(s) to install (or whether to install all).
2. Determine the target scope:
   - Use `scope="user"` if the user asked for global / user-level installation.
   - Use `scope="project"` if the user asked for project / workspace installation.
   - If the scope is unspecified, ask the user whether to install into `project` or `user` (default recommendation: `project`).

## Step 3: Stage a clean Skill directory

For each selected Skill, prepare a clean staging directory `<tmp>/staged/<skill-id>` (never pass a `.git` directory or symlinks to `install_skill`):

1. Copy the Skill directory contents (`SKILL.md`, `references/`, `scripts/`, `assets/`, `templates/`, etc.) into `<tmp>/staged/<skill-id>`, excluding `.git/`, `node_modules/`, `__pycache__/`, `.env`, `secrets.env`, and any symlinks.
2. Verify `<tmp>/staged/<skill-id>/SKILL.md`:
   - Must start with YAML frontmatter containing lowercase `name` matching `^[a-z0-9][a-z0-9_-]*$` and a non-empty `description`.
   - When migrating from another Harness (such as `.agents/`, `.claude/skills/`, `.cursor/skills/`, or `AGENTS.md`), strip unsupported harness-specific frontmatter fields, map tool references to standard FruitFlyAgent tools (`read`, `write`, `edit`, `bash`), and synthesize valid `name`/`description` frontmatter while preserving the core instructions and `references/`.
   - If the repository uses a non-standard `SKILL.md` (or only `README.md` with no `SKILL.md`), synthesize valid frontmatter in `<tmp>/staged/<skill-id>/SKILL.md` while preserving the original instructions.
3. Keep `scripts/`, `assets/`, `templates/`, and `references/` intact inside the staged directory (up to 16,384 files, 10 MiB per file, 100 MiB total).

## Step 4: Register and clean up

1. Call `install_skill(source="<tmp>/staged/<skill-id>", scope="<project|user>")` for each staged Skill.
2. Note any external runtime dependencies mentioned in `README.md` / `pyproject.toml` / `package.json` (for example `manim`, `ffmpeg`, `node`) and report them to the user instead of installing system packages automatically.
3. Remove `<tmp>` (`rm -rf <tmp>`) after registration finishes, and confirm to the user that the installed Skill will be active on the next turn.

## Example

Input: "Install https://github.com/alchaincyf/huashu-design into this project."
Output: Clone into a temporary directory, stage `huashu-design` without `.git` or symlinks, call `install_skill(source="<tmp>/staged/huashu-design", scope="project")`, clean up `<tmp>`, and report any optional dependencies.
