---
name: analyze
description: Read-only scan of a repository for existing agent context (CLAUDE.md, AGENTS.md, GEMINI.md, .cursorrules, memory-bank and similar) and shell conformance, with a recommendation. Use for "analyze this repo for shell" or before migrating; do not use to change files.
---

# shell analyze

## Script
Run commands as `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/shell.py" <cmd>`. If `python3` is not found, use `python`.
If `${CLAUDE_PLUGIN_ROOT}` is not substituted on this host, the script is at `../../scripts/shell.py` relative to this SKILL.md.
If Python 3 is not available, do the same steps by hand, as described below.
In this skill, `shell.py` means that command.

## Steps
1. Run `shell.py analyze` for the report. Run `shell.py analyze --json` for detail.
   - No Python: look for the files listed in `docs/DESIGN.md` section 5 of the plugin yourself (instruction files, AI memory files, human planning docs, nested AGENTS.md/CLAUDE.md). Check which git-tracked text files mention their names. Check the `.shell/` layout from section 1.
2. Explain the result to the user in plain words:
   - Sources found: instruction files and AI memory files (these migrate), human docs (these stay), nested AGENTS.md/CLAUDE.md (scoped rules, these stay).
   - Conformance issues: missing files, outdated block, CLAUDE.md without `@AGENTS.md`, duplicate instruction files.
   - References: other files that mention the agent files, as `path:line`.
3. Give the recommendation. It is one of:
   - `init`: no `.shell/` and no sources. Next skill: `init`.
   - `restructure`: no `.shell/`, sources found. Next skill: `restructure`.
   - `repair`: `.shell/` exists but has errors or leftover sources. Next skill: `restructure` (or `doctor --fix` if only safe fixes are needed).
   - `ok`: nothing to do.
4. For `restructure` or `repair`, show the concrete plan. List each source and its destination:
   - instructions and rules: `AGENTS.md`, `## Project rules`
   - goal, scope, stack, commands, constraints, milestones: `project.md`
   - status, next steps, blockers: `state.md`
   - history: `log.md` (one entry "imported")
   - decisions: `decisions.md`
   - conventions, gotchas, glossary: `knowledge.md`
   - working preferences: `.shell/preferences.md`
   - host-specific notes: below the block in `CLAUDE.md`
   - other root instruction files (GEMINI.md, .cursorrules, ...): archived, then removed with `git rm`
   - references to update, with `path:line`
5. Ask the user for explicit approval to run the `restructure` skill. Do not start it without a clear yes.

## Rules
- This skill is read-only. Do not create, edit, move or delete any file.
- Do not edit source code, build files or human docs, ever.
