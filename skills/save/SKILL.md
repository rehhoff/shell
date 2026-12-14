---
name: save
description: Checkpoint the session into shell memory (state, log, knowledge, decisions, milestones). Use at the end of a session, after finishing a milestone, or when context is running low; also for "save to shell memory".
---

# shell save

## Script
Run commands as `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/shell.py" <cmd>`.
If `${CLAUDE_PLUGIN_ROOT}` is not substituted on this host, the script is at `../../scripts/shell.py` relative to this SKILL.md.
If Python 3 is not available, do the same steps by editing files directly, as described below.
In this skill, `shell.py` means that command.

## Steps
1. Review what happened this session: files changed, commands run, decisions made, problems found. Use `git status` and `git log` if needed.
2. Edit `.shell/memory/state.md`:
   - `## Now`: what is true at this moment. Replace the old text.
   - `## Next steps`: ordered list. Item 1 is the very next action. Remove finished items.
   - `## Blockers and open questions`: current ones only. Write "none" if empty.
   - `## Notes for the next session`: only what the next agent must know and cannot see in the code.
3. Add durable facts to `.shell/memory/knowledge.md`: conventions, gotchas, useful commands, glossary terms. Add each fact once. Do not duplicate.
4. For each real design decision made this session, run the `decide` skill.
5. Update milestones. If a milestone is finished, confirm with the user, then run `shell.py milestone done <ID>`. If the next milestone should start, run `shell.py milestone start <ID>`.
6. Run `shell.py save --by "<your agent/model name>" --summary "<one line>" --item "<fact>" --item "<fact>"`.
   - Summary: one factual line. Each `--item`: one short factual bullet (what changed, what is open).
   - No Python: set `updated`, `head` (`git rev-parse --short HEAD`) and `by` in the `state.md` frontmatter. Add an entry at the top of `log.md`: `## YYYY-MM-DD HH:MM · <by> · <head>`, then the summary and `- item` bullets. If `log.md` has more than 15 entries, move the oldest verbatim to `.shell/archive/log-YYYY.md`.
7. Run `shell.py doctor`. Fix errors.
8. Ask the user whether to commit. If yes, commit `.shell/` (and `AGENTS.md`, `CLAUDE.md` if changed) with the message `shell: save — <summary>`. Do not commit without a yes.

## Rules
- Keep entries factual and short. No opinions, no filler.
- Never write secrets, tokens or credentials into memory files.
- Do not delete old knowledge or decisions. Mark an old ADR as superseded instead.
- Save often. Other agents may work in parallel, and `state.md` is last-writer-wins.
