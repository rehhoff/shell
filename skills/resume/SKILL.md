---
name: resume
description: Start a session from shell memory - load the briefing, reconcile it with recent git commits, and confirm the next step with the user. Use at session start or when asked to "resume" or "continue where we left off"; skip if a shell briefing is already in context and fresh.
---

# shell resume

## Script
Run commands as `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/shell.py" <cmd>`.
If `${CLAUDE_PLUGIN_ROOT}` is not substituted on this host, the script is at `../../scripts/shell.py` relative to this SKILL.md.
If Python 3 is not available, do the same steps by reading files directly, as described below.
In this skill, `shell.py` means that command.

## Steps
1. Get the briefing.
   - If a "shell briefing" is already in your context, use it. Skip the command.
   - Else run `shell.py brief`.
   - No Python: read `.shell/memory/project.md` and `.shell/memory/state.md`, and the newest entry of `.shell/memory/log.md`.
2. Read the `head` value from the `state.md` frontmatter. Run `git log --oneline <head>..HEAD`.
   - No commits: memory is current.
   - Commits found: read them (and `git diff --stat <head>..HEAD`). Compare with `## Now` and `## Next steps`. Edit `state.md` where it is stale. Do not change `head` here. The next `save` does that.
   - `head` is `-` or not a valid commit: use `git log --oneline -10` and judge.
3. Read `.shell/memory/decisions.md` if the next step touches architecture.
4. Tell the user in 6 lines or fewer:
   - Goal (one line).
   - Active milestone.
   - Last session (when, by whom, what).
   - Next step (item 1 of Next steps).
   - Stale or reconciled items, if any.
5. Ask the user to confirm that you should proceed with the next step. Offer choices if your host supports multiple-choice questions: proceed, change the plan, or something else.
6. Do not start work before the user answers.

## Rules
- Do not repeat the whole briefing. Summarize.
- Do not write to the log in this skill.
