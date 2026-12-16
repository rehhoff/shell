---
name: sync
description: Re-render the shell managed blocks in AGENTS.md and CLAUDE.md from the plugin template and .shell/preferences.md, optionally pulling global preferences from ~/.shell/preferences.md. Use after editing preferences or updating the plugin, or for "sync shell".
---

# shell sync

## Script
Run commands as `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/shell.py" <cmd>`. If `python3` is not found, use `python`.
If `${CLAUDE_PLUGIN_ROOT}` is not substituted on this host, the script is at `../../scripts/shell.py` relative to this SKILL.md.
If Python 3 is not available, do the same steps by editing files directly, as described below.
In this skill, `shell.py` means that command.

## Steps
1. Ask the user which they want, if it is not clear:
   - Re-render only (use after editing `.shell/preferences.md` or updating the plugin).
   - Pull global preferences first (copy `~/.shell/preferences.md` over `.shell/preferences.md`). Warn that this overwrites local preferences. Ask for a yes.
2. Run `shell.py sync`, or `shell.py sync --pull-prefs` for the second case.
   - No Python: for pull, copy `~/.shell/preferences.md` to `.shell/preferences.md`. Then open `templates/agents-block.md` in the plugin and replace `{{PREFERENCES}}` with the body of `.shell/preferences.md`. Put the result between `<!-- shell:begin ... -->` and `<!-- shell:end -->` at the top of `AGENTS.md`. In `CLAUDE.md`, the block holds only `@AGENTS.md`. Do not touch text outside the markers.
3. Run `git diff --stat`. Show the user what changed.
4. If nothing changed, say that the blocks were already current.
5. Ask before committing. Suggest the message `shell: sync`.

## Rules
- Content outside the managed block belongs to the user. Never change it.
- Do not edit the managed block by hand. Edit `.shell/preferences.md`, then sync.
