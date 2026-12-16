---
name: restructure
description: Losslessly migrate existing agent context (CLAUDE.md, GEMINI.md, .cursorrules, memory-bank, HANDOFF.md and similar) into shell memory on a safe git branch, with archive and verification. Use only after the analyze skill recommended restructure or repair and the user approved; never for projects without existing agent context.
---

# shell restructure

## Script
Run commands as `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/shell.py" <cmd>`. If `python3` is not found, use `python`.
If `${CLAUDE_PLUGIN_ROOT}` is not substituted on this host, the script is at `../../scripts/shell.py` relative to this SKILL.md.
If Python 3 is not available, do the same steps by hand. Copy files for the archive, compare content line by line for verify, and use git for the rest. Each step below says what to do.
In this skill, `shell.py` means that command. `<date>` means today, `YYYY-MM-DD`.

## Hard rules
- Touch agent-context files only. Never move, rename or edit source code, build files or human docs (README, ROADMAP, TODO, CHANGELOG, docs/adr). The project must behave the same afterwards.
- Never delete a file without an archived copy and a git history that holds it.
- Never proceed without the explicit approval of step 1.
- Preserve wording. Remove only exact duplicates.
- If a step fails, stop and tell the user. Do not improvise around a hard stop.

## Steps
0. Preconditions. Stop if one fails.
   - Run `git rev-parse --show-toplevel`. Not a git repo: stop. Offer `git init` and an initial commit. Continue only if the user agrees and it is done.
   - Run `git status --porcelain`. Not empty: stop. Ask the user to commit or stash. Never continue with uncommitted user work.
1. Plan and approval.
   - Run `shell.py analyze --json`. If the user already saw the plan from the `analyze` skill and nothing changed, reuse it.
   - Show the plan: each source and its destination (table below), and each reference to update as `path:line`.
   - Ask: "Approve this restructure?" Wait for an explicit yes. Anything else means stop.
2. Branch and tag.
   - `git switch -c shell/restructure-<date>`
   - `git tag shell-pre-restructure-<date>`
3. Snapshot. Run `shell.py snapshot`. The default file is `<git-dir>/shell-snapshot.json`, inside `.git`, so it is untracked. Call this file `<snapshot>` below. No Python: list the source files and keep the tag as the reference.
4. Run `shell.py init --adopt`. It creates missing `.shell/` files and inserts the managed block at the top of an existing `AGENTS.md` and `CLAUDE.md`. Existing content stays below the block. No Python: create the files from section 1 of `docs/DESIGN.md` in the plugin, and add the block by hand.
5. Archive. Run `shell.py archive <every source to migrate> --date <date>`. Copies go to `.shell/archive/<date>/<original path>`. No Python: copy each file verbatim to that path. Check that each copy exists before you continue.
6. Migrate content, unit by unit. Read each source in full. Use the mapping below. Preserve wording: verify compares whole lines, so keep each source line as its own line.
7. Replace sources.
   - `CLAUDE.md`: keep the managed block. Keep only genuinely host-specific content below it.
   - Other root instruction files (`GEMINI.md`, `.cursorrules`, `.windsurfrules`, `.github/copilot-instructions.md`, ...): remove with `git rm`. They are archived and in history.
   - AI memory files (`memory-bank/`, `HANDOFF.md`, ...): remove with `git rm` after migration.
   - Human docs stay. Link them under `## Related docs` in `project.md`.
   - Nested `AGENTS.md` / `CLAUDE.md` below the root: leave in place.
8. Update references. For each `path:line` from analyze (files that mention a removed or changed agent file), edit the reference to point to `AGENTS.md` or the right `.shell/` file. These files are the only non-agent files you may edit. Note their paths for `--allow`.
9. Verify loop.
   - Run `shell.py sync`.
   - Run `shell.py verify --snapshot <snapshot> --allow <each file edited in step 8>`.
   - Exit 0: continue to step 10.
   - Part (a) fails (missing units): for each missing unit, either migrate it to the right place, or show it to the user. Only if the user explicitly says it is obsolete, drop it and record it in the migration log entry under `dropped:` (quote the unit). Units found only in `.shell/archive/` count as missing. Run verify again.
   - Part (b) fails (a non-agent file changed): revert that file with `git checkout shell-pre-restructure-<date> -- <path>`. Run verify again. If the change was a needed reference update, add the path to `--allow`.
   - Part (c) fails: run `shell.py doctor`, fix the errors, run verify again.
   - Repeat until exit 0. Never skip verify.
   - No Python: check that each non-empty line of each source (ignoring list markers, heading marks, case and trailing punctuation) appears as a whole line in active memory (`AGENTS.md`, `CLAUDE.md`, `.shell/preferences.md`, `.shell/memory/*.md`), not only in the archive. Run `git diff --stat shell-pre-restructure-<date>` and check that no non-agent file is listed.
10. Add one entry to `.shell/memory/log.md`: "imported agent context", with the list of migrated sources, the archive path, and the `dropped:` list if any. Then run `shell.py save --by "<your agent/model name>" --summary "Restructured agent context into shell (lossless)"`.
11. Commit on the branch: `git add -A`, then `git commit -m "shell: restructure agent context (lossless)"`. Check `git status` first. Do not add unrelated files.
12. Report to the user.
    - Show `git diff --stat shell-pre-restructure-<date>`.
    - Give the rollback command: `git switch - && git branch -D shell/restructure-<date>` (and `git tag -d shell-pre-restructure-<date>` to drop the tag).
    - Say that merging the branch is the user's decision.

## Migration mapping
| Content found in source | Destination |
|---|---|
| Instructions, rules, style, do/don't lists | `AGENTS.md`, `## Project rules` (outside the managed block) |
| Goal, purpose, scope | `project.md` `## Goal`, `## Scope` |
| Stack, build/test/run commands | `project.md` `## Stack and commands` |
| Constraints, limits, never-do rules about the project | `project.md` `## Constraints` |
| Roadmap, milestones, phases | `project.md` `## Milestones` (checklist; one `(active)`) |
| Links to human docs | `project.md` `## Related docs` |
| Current status, what is in progress | `state.md` `## Now` |
| Todo, next actions | `state.md` `## Next steps` (item 1 = very next action) |
| Blockers, open questions | `state.md` `## Blockers and open questions` |
| History, progress notes, past sessions | `log.md`, one entry "imported" |
| Decisions and their reasons | `decisions.md` (one ADR each) |
| Conventions, patterns | `knowledge.md` `## Conventions` |
| Gotchas, warnings, known bugs | `knowledge.md` `## Gotchas` |
| Useful commands | `knowledge.md` `## Useful commands` |
| Terms, definitions | `knowledge.md` `## Glossary` |
| How the user wants the agent to work | `.shell/preferences.md`, then `sync` |
| Host-specific content (Claude-only tool notes, etc.) | `CLAUDE.md`, below the managed block |
| Content you cannot place | `knowledge.md` `## Conventions`; never drop it silently |

## Rules
- Ask the user when a unit is unclear. Do not guess.
- Never write secrets into memory. If a source holds one, tell the user. Do not copy it to active memory. Then the verify unit is missing; the user must mark it obsolete (and rotate the secret).
- Keep `.shell/archive/` committed. It is the lossless record.
