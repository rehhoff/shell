---
name: milestone
description: List, add, start or complete milestones in shell project memory. Use for "add a milestone", "start M3", "mark M2 done" or "list milestones" in a repo that uses shell.
---

# shell milestone

## Script
Run commands as `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/shell.py" <cmd>`. If `python3` is not found, use `python`.
If `${CLAUDE_PLUGIN_ROOT}` is not substituted on this host, the script is at `../../scripts/shell.py` relative to this SKILL.md.
If Python 3 is not available, do the same steps by editing `.shell/memory/project.md` directly, as described below.
In this skill, `shell.py` means that command.

## Format
Milestones are a checklist under `## Milestones` in `project.md`. IDs are stable.
```
- [x] M1: Scaffold app — done when: app builds and starts — done 2026-12-10
- [ ] M2: Sync engine (active) — done when: two devices sync offline edits
- [ ] M3: Release 1.0
```
Only one open milestone may have ` (active)`. The ` — done when: <criterion>` part is optional but expected: it says when the milestone is finished.

## Steps
1. Find out what the user wants: list, add, start or done. Ask if unclear.
2. List: run `shell.py milestone list`. Show it. No Python: read the section.
3. Add: ask for the title if missing. Propose a `done when` criterion (one observable condition) and confirm it. Run `shell.py milestone add "<title>" --done-when "<criterion>"`. No Python: add `- [ ] M<n>: <title> — done when: <criterion>` with the next number.
4. Start: run `shell.py milestone start <ID>`. No Python: move ` (active)` to that line.
5. Done:
   - Automatic (default, `auto_milestones` true in `.shell/shell.json`): when the active milestone's `done when` is met, mark it done yourself, start the next open milestone, and tell the user in one line. No question. This is also what the `save` skill does in autosave mode.
   - `auto_milestones` false, or the criterion is missing or unclear: name the ID and title and ask the user to confirm. Do not mark done without a yes.
   - Run `shell.py milestone done <ID>`. It keeps the criterion. No Python: change `[ ]` to `[x]`, append ` — done <YYYY-MM-DD>`, remove ` (active)`.
   - Then run `shell.py milestone start <next ID>` (ask first only when `auto_milestones` is false).
6. When the active milestone changes, offer to update `## Now` and `## Next steps` in `.shell/memory/state.md`. Next steps must match the new active milestone. Item 1 is the very next action.
7. Run `shell.py doctor` if you changed anything. Report errors.

## Rules
- Every open milestone should have a `done when`. `doctor` warns when one is missing. Add it by editing the line in `project.md`.
- Never renumber or delete milestones. Mark them done.
- Do not edit other sections of `project.md` in this skill.
