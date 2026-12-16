---
name: status
description: Show a compact shell dashboard - goal, milestone progress, active milestone, next step, last save, doctor counts. Use for "shell status" or "where are we"; read-only.
---

# shell status

## Script
Run commands as `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/shell.py" <cmd>`. If `python3` is not found, use `python`.
If `${CLAUDE_PLUGIN_ROOT}` is not substituted on this host, the script is at `../../scripts/shell.py` relative to this SKILL.md.
If Python 3 is not available, do the same steps by reading files directly, as described below.
In this skill, `shell.py` means that command.

## Steps
1. Run `shell.py status`.
   - No Python: read `.shell/memory/project.md` and `state.md`. Count milestones (`[x]` of total). Read `updated` and `head` from the `state.md` frontmatter. Run `git rev-list --count <head>..HEAD`.
2. Show the result compactly, about 6 lines:
   - Project and goal (first line).
   - Milestones: `done/total`, and the active one.
   - Next step (item 1).
   - Last save: age, and commits since.
   - Doctor: error and warning counts.
3. If commits since the last save are 1 or more, say that memory may be stale. Suggest the `resume` skill (to reconcile) or the `save` skill.
4. If doctor shows errors or warnings, suggest the `doctor` skill.
5. If there is no `.shell/` directory, say so. Suggest the `analyze` skill.

## Rules
- Read-only. Do not change any file.
- Do not add commentary beyond the facts above.
