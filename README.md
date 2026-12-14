# shell

Model-agnostic persistent agent memory. Swap Claude, Codex or Gemini/Antigravity without re-explaining the project.

## Problem

Agent context lives in vendor-specific places: `CLAUDE.md`, `GEMINI.md`, `.cursorrules`, chat history, vendor memory. Switch model or provider and the new agent starts blind: no goal, no state, no next step.

## How it works

`shell` keeps all durable agent context in plain Markdown inside the repo, committed to git: goal, milestones, state, next step, decisions, knowledge and working preferences. Any agent that reads `AGENTS.md` picks up where the last one stopped. The plugin adds skills, an auto-briefing hook and a deterministic Python script. It is optional: `AGENTS.md` carries the full protocol in plain text.

Layout created in your repository:

```text
AGENTS.md                    canonical agent entry point (managed block + your rules)
CLAUDE.md                    shim: managed block containing only `@AGENTS.md`
.shell/
  shell.json                 config + schema version
  preferences.md             working preferences (rendered into AGENTS.md)
  memory/
    project.md               goal, scope, stack & commands, constraints, milestones
    state.md                 now / next steps / blockers (volatile)
    log.md                   session log, newest first (bounded)
    decisions.md             ADR log
    knowledge.md             conventions, gotchas, commands, glossary
  archive/                   verbatim copies of migrated files + old log entries
```

Host coverage:

| Host | Reads context from | Skills | Auto-briefing hook |
|---|---|---|---|
| Claude Code | `CLAUDE.md` -> `@AGENTS.md` | plugin `skills/` | `hooks/hooks.json` SessionStart |
| OpenAI Codex (CLI/app) | `AGENTS.md` | plugin `skills/` | `hooks/hooks.json` SessionStart |
| Antigravity CLI (`agy`) | `AGENTS.md` | plugin `skills/` | root `hooks.json` SessionStart |
| Cursor, Copilot, others | `AGENTS.md` | - | - |

## Install

**Claude Code**

```text
/plugin marketplace add rehhoff/shell
/plugin install shell@rehhoff-shell
```

**Codex**

```text
codex plugin marketplace add rehhoff/shell
```

Then open `/plugins` and install `shell`.

**Antigravity CLI**

```text
agy plugin install https://github.com/rehhoff/shell
```

Notes:
- Hooks and scripts need Python 3 on PATH (standard library only).
- Codex and Antigravity ask you to trust plugin hooks on first use.
- Without hooks, `AGENTS.md` still tells agents to read memory at session start. Without Python, the skills describe the same steps as direct file edits.

## Skills

| Skill | Purpose | Claude Code | Codex | Antigravity |
|---|---|---|---|---|
| `init` | New repo: scaffold, interview, fill memory | `/shell:init` | `$` then pick `init`, or "run shell init" | `/init`* |
| `analyze` | Read-only scan, recommendation | `/shell:analyze` | `$` then pick, or ask | `/analyze` |
| `restructure` | Lossless migration of existing agent context | `/shell:restructure` | `$` then pick, or ask | `/restructure` |
| `save` | Checkpoint state, log, knowledge, decisions | `/shell:save` | `$` then pick, or ask | `/save` |
| `resume` | Briefing, reconcile with git, confirm next step | `/shell:resume` | `$` then pick, or ask | `/resume` |
| `status` | Compact dashboard | `/shell:status` | `$` then pick, or ask | `/status` |
| `milestone` | List, add, start, complete milestones | `/shell:milestone` | `$` then pick, or ask | `/milestone` |
| `decide` | Record an ADR | `/shell:decide` | `$` then pick, or ask | `/decide` |
| `doctor` | Health check, safe fixes | `/shell:doctor` | `$` then pick, or ask | `/doctor` |
| `sync` | Re-render managed blocks, pull global preferences | `/shell:sync` | `$` then pick, or ask | `/sync` |

\* Antigravity may have a built-in `/init` that clashes with the skill. Asking "use the shell init skill" always works. The same applies to any other clashing name.

## Quick start

New repository:

1. Install the plugin.
2. Run the `init` skill. Confirm or correct the answers it proposes from your README and git log.
3. Work. The hook injects a briefing at session start (or run `resume`).
4. Run `save` before you end the session. Commit `.shell/`, `AGENTS.md` and `CLAUDE.md`.

Existing repository with `CLAUDE.md`, `.cursorrules`, `memory-bank/` and similar:

1. Run `analyze`. Read the plan.
2. Approve, then run `restructure`.

## Restructure safety

- Agent layer only. It never moves, renames or edits source code, build files or human docs. The only other files it may edit are references to agent files, listed explicitly.
- Lossless. Every migrated file is archived verbatim in `.shell/archive/`. `verify` proves every line of the old context is in active memory, and that no non-agent file changed.
- Explicit approval before any change. Clean git tree required.
- Runs on a branch `shell/restructure-<date>` with a tag `shell-pre-restructure-<date>`.
- Rollback: `git switch - && git branch -D shell/restructure-<date>`.

## Global preferences

Working preferences come from `~/.shell/preferences.md` if it exists, else from the plugin default `templates/preferences.md`. They are copied to `.shell/preferences.md` and rendered into the `AGENTS.md` managed block. Edit `.shell/preferences.md`, then run `sync`. Run `sync --pull-prefs` to overwrite it from the global file.

## Without the plugin

Cursor, Copilot and other tools that read `AGENTS.md` follow the same protocol with no plugin. They read and update `.shell/memory/` by hand. Memory is plain Markdown.

## FAQ

**Gemini CLI?** Gemini CLI stopped serving consumer accounts on 2026-06-18. Antigravity CLI is its successor and the supported Gemini host.

**Are secrets stored?** Never. The protocol forbids it and `doctor` flags secret-like strings. Rotate any secret that reached git history.

**Several agents at the same time?** `log.md` is append-only (newest entry on top), so entries merge cleanly. `state.md` is last-writer-wins. Save often and commit.

**Does it change my code?** No.

## License

MIT. See `LICENSE`.
