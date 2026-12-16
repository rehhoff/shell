---
name: decide
description: Record an architecture decision (ADR) in shell memory with context, decision and consequences. Use when a design or technology choice has been made, or for "record this decision"; do not use for small implementation details.
---

# shell decide

## Script
Run commands as `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/shell.py" <cmd>`. If `python3` is not found, use `python`.
If `${CLAUDE_PLUGIN_ROOT}` is not substituted on this host, the script is at `../../scripts/shell.py` relative to this SKILL.md.
If Python 3 is not available, do the same steps by editing `.shell/memory/decisions.md` directly, as described below.
In this skill, `shell.py` means that command.

## Steps
1. Collect four items from the conversation: title, context, decision, consequences.
2. Ask the user for each item that is missing or unclear. Ask short, specific questions.
3. Read `.shell/memory/decisions.md`. Look for an ADR on the same topic.
   - Existing ADR still valid and the same: do not add a duplicate. Tell the user.
   - Existing ADR replaced by the new decision: record the new ADR, then change the old one to `Status: superseded by ADR-<new>`. Mention the old ID in the new Context.
4. Run:
   `shell.py decide --title "<title>" --context "<context>" --decision "<decision>" --consequences "<consequences>"`
   Add `--status proposed` if the decision is not final. Default status is `accepted`.
   - No Python: append this block with the next ADR number (three digits):
     ```
     ## ADR-NNN: <title>
     - Date: <YYYY-MM-DD> · Status: accepted
     - Context: <context>
     - Decision: <decision>
     - Consequences: <consequences>
     ```
5. Show the user the new ADR ID and title.

## Rules
- One decision per ADR. Keep each field to one to three sentences.
- State facts and reasons. No opinions, no filler.
- Never write secrets into ADRs.
- Never delete an ADR. Supersede it.
