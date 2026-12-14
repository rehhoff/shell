---
name: milestone
description: List, add, start or complete milestones in shell project memory. Use for "add a milestone", "start M3", "mark M2 done" or "list milestones" in a repo that uses shell.
---

# shell milestone

## Script
Run commands as `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/shell.py" <cmd>`.
If `${CLAUDE_PLUGIN_ROOT}` is not substituted on this host, the script is at `../../scripts/shell.py` relative to this SKILL.md.
If Python 3 is not available, do the same steps by editing `.shell/memory/project.md` directly, as described below.
In this skill, `shell.py` means that command.

## Format
Milestones are a checklist under `## Milestones` in `project.md`. IDs are stable.
```
- [x] M1: Scaffold app — done 2026-12-10
- [ ] M2: Sync engine (active)
- [ ] M3: Release 1.0
```
Only one open milestone may have ` (active)`.

## Steps
1. Find out what the user wants: list, add, start or done. Ask if unclear.
2. List: run `shell.py milestone list`. Show it. No Python: read the section.
3. Add: ask for the title if missing. Run `shell.py milestone add "<title>"`. No Python: add `- [ ] M<n>: <title>` with the next number.
4. Start: run `shell.py milestone start <ID>`. No Python: move ` (active)` to that line.
5. Done:
   - Ask the user to confirm that the milestone is finished. Name the ID and title. Do not mark done without a yes.
   - Run `shell.py milestone done <ID>`. No Python: change `[ ]` to `[x]`, add ` — done <YYYY-MM-DD>`, remove ` (active)`.
   - Ask whether to start the next open milestone. If yes, run `shell.py milestone start <ID>`.
6. When the active milestone changes, offer to update `## Now` and `## Next steps` in `.shell/memory/state.md`. Next steps must match the new active milestone. Item 1 is the very next action.
7. Run `shell.py doctor` if you changed anything. Report errors.

## Rules
- Never renumber or delete milestones. Mark them done.
- Do not edit other sections of `project.md` in this skill.
