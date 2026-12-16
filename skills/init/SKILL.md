---
name: init
description: Set up shell memory in a repository that has no agent context yet (creates .shell/, AGENTS.md, CLAUDE.md and fills in goal, milestones and next step). Use for "set up shell memory" or "init shell"; do not use when the repo already has CLAUDE.md, AGENTS.md or other agent notes - use analyze instead.
---

# shell init

## Script
Run commands as `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/shell.py" <cmd>`. If `python3` is not found, use `python`.
If `${CLAUDE_PLUGIN_ROOT}` is not substituted on this host, the script is at `../../scripts/shell.py` relative to this SKILL.md.
If Python 3 is not available, do the same steps by editing files directly, as described below.
In this skill, `shell.py` means that command.

## Steps
1. Run `shell.py init`.
   - Exit 3: the repo already has agent context. Tell the user which sources were found. Stop. Run the `analyze` skill instead.
   - No Python: create `.shell/shell.json`, `.shell/preferences.md`, `.shell/memory/{project,state,log,decisions,knowledge}.md`, `AGENTS.md` and `CLAUDE.md` as described in `docs/DESIGN.md` section 1 of the plugin. `CLAUDE.md` holds only `@AGENTS.md` inside the managed block.
2. Collect facts before you ask. Read `README*`, package manifests (`package.json`, `pyproject.toml`, `Cargo.toml`, `go.mod`, etc.), and run `git log --oneline -20`.
3. Propose answers inferred from step 2. Do not ask the user to write from nothing. Fields:
   - Goal: one paragraph.
   - Scope: what is in, what is out.
   - Stack and key commands: language, framework, build, test, run, lint.
   - Constraints: deadlines, compatibility, rules, things never to do.
   - Milestones: checklist, 3 to 6 items. Mark the first open one `(active)`. Give each a `done when` criterion: one observable condition (for example "two devices sync offline edits"). Propose one per milestone.
   - Now: what is happening at this moment.
   - Next steps: ordered list. Item 1 is the very next action.
4. Ask the user to confirm or correct each proposal. Offer choices if your host supports multiple-choice questions. If an answer is unclear or missing, ask a follow-up. Do not guess.
5. Write the confirmed answers:
   - `.shell/memory/project.md`: sections `## Goal`, `## Scope`, `## Stack and commands`, `## Constraints`, `## Milestones`, `## Related docs`. Link README and other human docs under Related docs.
   - `.shell/memory/state.md`: sections `## Now`, `## Next steps`, `## Blockers and open questions`, `## Notes for the next session`.
   - Milestone format: `- [ ] M1: Title (active) — done when: <criterion>`. Only one `(active)`. Confirm every `done when` with the user. Or add them with `shell.py milestone add "<title>" --done-when "<criterion>"`.
   - Remove every `TODO(shell)` marker you filled in.
6. Tell the user that saving is automatic where the host runs hooks: the Stop hook prompts a silent save after enough changes, and memory is committed automatically by `save` (memory files only, never project code). Hosts without hooks rely on the protocol in `AGENTS.md`.
   Tell the user about preferences. They come from `~/.shell/preferences.md` if that file exists, else from the plugin default. The user can edit `.shell/preferences.md`, then run the `sync` skill.
7. Run `shell.py doctor`. Fix every error. Report warnings.
8. Run `shell.py save --by "<your agent/model name>" --summary "Initialized shell memory"`.
9. Step 8 commits `.shell/`, `AGENTS.md` and `CLAUDE.md` automatically (memory only; not in a repo without commits, or when `auto_commit` is false). Do not ask. Report the commit line it prints.

## Rules
- Never write secrets, tokens or credentials into memory files.
- Never edit source code, build files or human docs.
- Keep wording factual and short.
