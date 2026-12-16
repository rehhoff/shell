---
name: save
description: Checkpoint the session into shell memory (state, log, knowledge, decisions, milestones). Use automatically at the end of a work session, after a milestone, when context is running low, or when a `shell autosave` instruction appears; also for "save to shell memory".
---

# shell save

## Script
Run commands as `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/shell.py" <cmd>`. If `python3` is not found, use `python`.
If `${CLAUDE_PLUGIN_ROOT}` is not substituted on this host, the script is at `../../scripts/shell.py` relative to this SKILL.md.
If Python 3 is not available, do the same steps by editing files directly, as described below.
In this skill, `shell.py` means that command.

## Autosave mode
When a `shell autosave` instruction (from the Stop hook) triggered this skill:
- Act silently. Ask the user nothing. Do not ask about committing: memory is committed automatically.
- Run the steps below, keep the edits brief, and finish your reply normally.
- If a milestone's `done when` is met and `auto_milestones` is not false in `.shell/shell.json`, mark it done and start the next one without asking. Tell the user in one line.

## Steps
1. Review what happened this session: files changed, commands run, decisions made, problems found. Use `git status` and `git log` if needed.
2. Edit `.shell/memory/state.md`:
   - `## Now`: what is true at this moment. Replace the old text.
   - `## Next steps`: ordered list. Item 1 is the very next action. Remove finished items.
   - `## Blockers and open questions`: current ones only. Write "none" if empty.
   - `## Notes for the next session`: only what the next agent must know and cannot see in the code.
3. Add durable facts to `.shell/memory/knowledge.md`: conventions, gotchas, useful commands, glossary terms. Add each fact once. Do not duplicate.
4. For each real design decision made this session, run the `decide` skill.
5. Update milestones. If the active milestone's `done when` is met, run `shell.py milestone done <ID>`, then `shell.py milestone start <next ID>`, and tell the user in one line. If `auto_milestones` is false in `.shell/shell.json`, ask the user first.
6. Run `shell.py save --by "<your agent/model name>" --summary "<one line>" --item "<fact>" --item "<fact>"`.
   - Summary: one factual line. Each `--item`: one short factual bullet (what changed, what is open).
   - No Python: set `updated`, `head` (`git rev-parse --short HEAD`) and `by` in the `state.md` frontmatter. Add an entry at the top of `log.md`: `## YYYY-MM-DD HH:MM · <by> · <head>`, then the summary and `- item` bullets. If `log.md` has more than 15 entries, move the oldest verbatim to `.shell/archive/log-YYYY.md`.
   - The command also commits memory automatically (`shell: save — <summary>`, only `.shell/`, `AGENTS.md`, `CLAUDE.md`; never pushes) unless `auto_commit` is false in `.shell/shell.json` or you pass `--no-commit`. Report a commit warning or skip reason if it prints one. If it warns about a possible secret, remove the secret from that file and save again.
7. Run `shell.py doctor`. Fix errors.
8. Commits of memory are automatic: do not ask about them. If `auto_commit` is false, tell the user the memory files are saved but not committed. Never commit project code.

## Rules
- Keep entries factual and short. No opinions, no filler.
- Never write secrets, tokens or credentials into memory files.
- Do not delete old knowledge or decisions. Mark an old ADR as superseded instead.
- Save often. Other agents may work in parallel, and `state.md` is last-writer-wins.
