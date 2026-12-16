---
name: doctor
description: Check shell memory health (files, managed blocks, stale state, secrets, leftover agent files) and apply safe fixes. Use for "shell doctor", "check shell memory" or when something in .shell/ looks wrong.
---

# shell doctor

## Script
Run commands as `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/shell.py" <cmd>`. If `python3` is not found, use `python`.
If `${CLAUDE_PLUGIN_ROOT}` is not substituted on this host, the script is at `../../scripts/shell.py` relative to this SKILL.md.
If Python 3 is not available, do the same checks by hand, as described below.
In this skill, `shell.py` means that command.

## Steps
1. Run `shell.py doctor`.
   - No Python: check these by hand. Errors: `.shell/shell.json` missing or invalid; a memory file missing; `AGENTS.md` missing or without the managed block; `CLAUDE.md` block without `@AGENTS.md`; unbalanced `shell:begin`/`shell:end` markers; secret-like strings in memory (private keys, `AKIA...`, `ghp_...`, `github_pat_...`, `sk-...`, `xox...`). Warnings: open milestone without `done when` (only if `auto_milestones` is not false); autosave or auto-commit enabled but the directory is not a git repository; `.shell/` git-ignored while `auto_commit` is on; outdated block; `TODO(shell)` in Goal or Next steps; no active milestone; more than one active; state older than 5 commits; log over 15 entries; duplicate instruction files; memory file over 12000 characters; leftover migratable sources.
2. Explain each finding in plain words. Group by errors, then warnings.
3. Offer `shell.py doctor --fix`. It applies only safe fixes: it creates missing files from templates and runs `sync`. Ask before you run it. Then run `doctor` again.
4. For findings that `--fix` does not cover, point to the right skill:
   - Stale state, `TODO(shell)`, log too long: `save` (or `resume` to reconcile first).
   - Active milestone problems, or a missing `done when`: `milestone` (add the criterion to the line in `project.md`).
   - Not a git repository: autosave and auto-commit are inactive. Suggest `git init`.
   - `.shell/` git-ignored: remove it from `.gitignore`, or set `auto_commit` to false in `.shell/shell.json`.
   - Leftover sources or duplicate instruction files: `analyze`, then `restructure`.
   - Outdated block: `sync`.
   - Secret found: tell the user. Remove the string from the file. Warn the user that it may be in git history and must be rotated.
5. Report the final state: error and warning counts.

## Rules
- Do not edit files other than through `--fix`, unless the user asks.
- Never print a found secret in full. Show the file and line only.
