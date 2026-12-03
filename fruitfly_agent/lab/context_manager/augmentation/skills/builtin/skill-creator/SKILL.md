---
name: skill-creator
description: Use this skill when the user explicitly invokes /skill-creator to create, distill, or install a reusable Skill from conversation experience, local documents, a URL, a GitHub repository, or a local directory.
disable-model-invocation: true
---

# Skill creator

[Up: Built-in coding Skills](../README.md)

## Overview

Create or install a portable, self-contained Skill package and register it through `install_skill`. Never edit `state.json` or `.fruitfly/` internal files directly.

Determine which branch fits the user's request:
- **Install from an external source**: the user supplied a URL, GitHub `owner/repo`, or local directory path.
- **Create from experience or documents**: the user asked to distill conversation experience, a project workflow, an explanation rubric, or local documents into a new Skill.

## Branch A: Install from an external source

1. Create a temporary directory using a resolved path (`python3 -c 'import tempfile; print(tempfile.mkdtemp(prefix="fruitfly-skill-"))'`).
2. If the user gave a remote URL or `owner/repo` shorthand (for example `https://github.com/owner/repo` or `owner/repo`), shallow-clone it into `<tmp>/repo`:
   ```bash
   git clone --depth 1 <https_url> <tmp>/repo
   ```
   If GitHub is slow or times out, retry with a reachable GitHub mirror or proxy configured in the environment. If the user gave a local directory path, inspect that path directly without modifying it.
3. Find all `SKILL.md` files (excluding `.git/`, `node_modules/`, and `tests/`). If the repository mirrors the same Skill across multiple tool folders (such as `.claude/skills/`, `.cursor/skills/`, `plugin/skills/`), deduplicate by Skill name and prefer `skills/<name>/` or `plugin/skills/<name>/`. Also inspect top-level `README.md`, `package.json`, `pyproject.toml`, or `requirements.txt`.
4. If multiple `SKILL.md` files are found and the user did not specify which Skill(s) to install, list their names and short descriptions and ask the user which one(s) to install (or whether to install all).
5. For each selected Skill, copy its contents (`SKILL.md`, `references/`, `scripts/`, `assets/`, `templates/`, etc.) into `<tmp>/staged/<skill-id>`, excluding `.git/`, `node_modules/`, `__pycache__/`, `.env`, `secrets.env`, and any symlinks.
6. Normalize `<tmp>/staged/<skill-id>/SKILL.md`:
   - Must start with YAML frontmatter containing lowercase `name` matching `^[a-z0-9][a-z0-9_-]*$` and a non-empty `description`.
   - When migrating from another Harness (such as `.agents/`, `.claude/skills/`, `.cursor/skills/`, or `AGENTS.md`), strip unsupported harness-specific frontmatter fields, map tool references to standard FruitFlyAgent tools (`read`, `write`, `edit`, `bash`), and synthesize valid `name`/`description` frontmatter while preserving the core instructions and `references/`.
   - If the repository uses a non-standard `SKILL.md` (or only `README.md` with no `SKILL.md`), synthesize valid frontmatter while preserving the original instructions.
7. Keep `scripts/`, `assets/`, `templates/`, and `references/` intact inside `<tmp>/staged/<skill-id>` (up to 16,384 files, 10 MiB per file, 100 MiB total).

## Branch B: Create from experience or documents

1. Read the user's request and any referenced files (for example a workflow guide, explanation rubric, or recent session notes) to extract the repeatable procedure, constraints, and quality bar.
2. Choose a concise lowercase `name` matching `^[a-z0-9][a-z0-9_-]*$`.
3. Create `<tmp>/staged/<skill-id>` (`python3 -c 'import tempfile; print(tempfile.mkdtemp(prefix="fruitfly-skill-"))'`) and write:
   - `SKILL.md` with valid YAML frontmatter:
     - `name`: exact `<skill-id>`
     - `description`: imperative trigger describing *when* and *why* to activate the Skill so model selection matches reliably.
   - Concise, actionable body sections:
     - **Overview**: core objective and boundaries.
     - **Execute the workflow**: ordered, concrete steps, decision rules, and verification checks.
     - **Example**: 1–2 concrete input/output or good/bad examples.
     - **Platform adaptation**: use ordinary host tools; do not require unavailable permissions or external services.
4. Move bulky templates, rubrics, or long reference materials into `references/` and link them with relative paths from `SKILL.md`.

## Register and clean up

1. Determine the target `scope`:
   - Use `scope="user"` if the user asked for global / user-level installation.
   - Use `scope="project"` if the user asked for project / workspace installation.
   - If unspecified, confirm with the user whether to install into `project` or `user` (default recommendation: `project`).
2. Call `install_skill(source="<tmp>/staged/<skill-id>", scope="<project|user>")` for each staged Skill to preview and confirm installation.
3. Note any external runtime dependencies mentioned in `README.md` / `pyproject.toml` / `package.json` (for example `manim`, `ffmpeg`, `node`) and report them to the user instead of installing system packages automatically.
4. Clean up `<tmp>` (`rm -rf <tmp>`) after installation finishes, and remind the user that project/user Skills must be enabled in `/config` (`Skills -> Settings…`: `Enable project-level Skills` / `Enable user-level Skills`) to become active on the next turn.

## Example

Input: "Install https://github.com/alchaincyf/huashu-design into this project."
Output: Clone into `<tmp>/repo`, stage `huashu-design` without `.git` or symlinks, call `install_skill(source="<tmp>/staged/huashu-design", scope="project")`, clean up `<tmp>`, and report any optional dependencies.

Input: "Summarize our explanation rubric into a reusable project skill."
Output: Stage `<tmp>/staged/<skill-id>/SKILL.md` with frontmatter, workflow steps, and `references/`, call `install_skill(source="<tmp>/staged/<skill-id>", scope="project")`, and clean up `<tmp>`.
