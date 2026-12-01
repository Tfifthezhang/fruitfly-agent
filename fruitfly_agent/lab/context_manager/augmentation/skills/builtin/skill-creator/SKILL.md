---
name: skill-creator
description: Use this skill when the user asks to create, distill, or save a reusable Skill from conversation experience, project workflows, explanations, or local documents.
---

# Skill creator

[Up: Built-in coding Skills](../README.md)

## Overview

Distill repeatable user workflows, domain heuristics, or conversation experience into a portable, self-contained Skill package and register it through `install_skill`. Never edit `state.json` or `.fruitfly/` internal files directly.

## Step 1: Identify scope and source material

1. Read the user's request and any referenced files (for example a workflow guide, explanation rubric, or recent session notes) to extract the repeatable procedure, constraints, and quality bar.
2. Choose a concise lowercase `name` matching `^[a-z0-9][a-z0-9_-]*$` and confirm the target scope (`project` for repo/domain workflows or `user` for personal cross-project workflows; default recommendation: `project`).

## Step 2: Author a clean, focused Skill

Create a temporary staging directory `<tmp>/staged/<skill-id>` (`python3 -c 'import tempfile; print(tempfile.mkdtemp(prefix="fruitfly-skill-"))'`) and write:

1. `SKILL.md` with valid YAML frontmatter:
   - `name`: exact `<skill-id>`
   - `description`: imperative trigger describing *when* and *why* to activate the Skill so model selection matches reliably.
2. Concise, actionable body sections:
   - **Overview**: core objective and boundaries.
   - **Execute the workflow**: ordered, concrete steps, decision rules, and verification checks.
   - **Example**: 1–2 concrete input/output or good/bad examples.
   - **Platform adaptation**: use ordinary host tools; do not require unavailable permissions or external services.
3. Move bulky templates, rubrics, or long reference materials into `references/` and link them with relative paths from `SKILL.md`.

## Example

Input: "Summarize our explanation rubric into a reusable skill."
Output: Stage a clean `<tmp>/staged/<skill-id>/SKILL.md` with frontmatter, workflow steps, and `references/`, then call `install_skill(source="<tmp>/staged/<skill-id>", scope="project")`.

## Step 3: Register and clean up

1. Call `install_skill(source="<tmp>/staged/<skill-id>", scope="<project|user>")` to preview and confirm installation.
2. Clean up `<tmp>` (`rm -rf <tmp>`) after installation completes, and remind the user that project/user Skills must be enabled in configuration (`enable_project` / `enable_user`) to become active on the next turn.
