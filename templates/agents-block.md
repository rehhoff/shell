# Agent instructions

This repository uses **shell**: model-agnostic persistent memory in `.shell/`.
Every agent and model working here follows this protocol, with or without the shell plugin.

## Session protocol

1. **Start.** If no "shell briefing" is already in your context, read
   `.shell/memory/state.md` and `.shell/memory/project.md` before doing anything else.
   If commits exist after the `head` recorded in state.md, check `git log` and reconcile.
   Read `.shell/memory/decisions.md` before changing architecture.
2. **Work.** Follow the next step in state.md unless the user says otherwise.
   Record durable facts as you learn them: conventions and gotchas in `knowledge.md`,
   decisions in `decisions.md`.
3. **Save.** Saving is automatic when hooks run: on a `shell autosave` instruction, save
   immediately and silently, without asking. Without hooks, save before ending a session,
   right after completing a milestone, and when context is running low: update `state.md`
   (Now, Next steps, Blockers) and add an entry at the top of `log.md`. With the plugin:
   `/shell:save`.
4. **Milestones.** Each has a `done when` criterion in `project.md`. When it is met, mark the
   milestone done yourself, start the next one and tell the user in one line. If
   `auto_milestones` is false in `.shell/shell.json`, ask first.
5. **Record as you go.** Write decisions and durable facts to memory when they happen, without asking.
6. **Commits.** Memory commits (`shell: save — …`) are automatic. Never commit project code on shell's behalf.
7. **Never** write secrets, tokens or credentials into memory files.

## Memory map

| File | Holds | Changes |
|---|---|---|
| `.shell/memory/project.md` | Goal, scope, stack and commands, constraints, milestones | Rarely |
| `.shell/memory/state.md` | What is happening now, ordered next steps, blockers | Every session |
| `.shell/memory/log.md` | Session history, newest first | Every session |
| `.shell/memory/decisions.md` | Architecture decision records (ADR) | When deciding |
| `.shell/memory/knowledge.md` | Conventions, gotchas, commands, glossary | When learning |
| `.shell/preferences.md` | How the user wants agents to work | Rarely |

## Working preferences

{{PREFERENCES}}
