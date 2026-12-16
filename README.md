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
- Hooks and scripts need Python 3 on PATH (standard library only), as `python3` or `python`. Antigravity hooks need `python3`.
- Codex and Antigravity ask you to trust plugin hooks on first use (Codex: `/hooks`).
- Without hooks, `AGENTS.md` still tells agents to read memory at session start. Without Python, the skills describe the same steps as direct file edits.

## Skills

| Skill | Purpose | Claude Code | Codex | Antigravity |
|---|---|---|---|---|
| `init` | New repo: scaffold, interview, fill memory | `/shell:init` | `$` then pick `init`, or "run shell init" | `/init`* |
| `analyze` | Read-only scan, recommendation | `/shell:analyze` | `$` then pick, or ask | `/analyze` |
| `restructure` | Lossless migration of existing agent context | `/shell:restructure` | `$` then pick, or ask | `/restructure` |
| `save` | Checkpoint state, log, knowledge, decisions; auto-commits memory | `/shell:save` | `$` then pick, or ask | `/save` |
| `resume` | Briefing, reconcile with git, confirm next step | `/shell:resume` | `$` then pick, or ask | `/resume` |
| `status` | Compact dashboard | `/shell:status` | `$` then pick, or ask | `/status` |
| `milestone` | List, add (with `--done-when`), start, complete milestones | `/shell:milestone` | `$` then pick, or ask | `/milestone` |
| `decide` | Record an ADR | `/shell:decide` | `$` then pick, or ask | `/decide` |
| `doctor` | Health check, safe fixes | `/shell:doctor` | `$` then pick, or ask | `/doctor` |
| `sync` | Re-render managed blocks, pull global preferences | `/shell:sync` | `$` then pick, or ask | `/sync` |

\* Antigravity may have a built-in `/init` that clashes with the skill. Asking "use the shell init skill" always works. The same applies to any other clashing name.

## Quick start

New repository:

1. Install the plugin.
2. Run the `init` skill. Confirm or correct the answers it proposes from your README and git log.
3. Work. The hook injects a briefing at session start (or run `resume`).
4. Nothing else: saving and committing memory are automatic (see "Hands-off by default"). Run `save` yourself any time to checkpoint now.

Existing repository with `CLAUDE.md`, `.cursorrules`, `memory-bank/` and similar:

1. Run `analyze`. Read the plan.
2. Approve, then run `restructure`.

## Hands-off by default

Once installed, shell keeps memory current without being asked.

| What | Claude Code | Codex | Antigravity |
|---|---|---|---|
| Briefing at session start (or a one-time offer to set up shell in a repo that has none) | SessionStart | SessionStart | SessionStart |
| Throttled autosave prompt after you change the project | Stop | Stop | Stop |
| Save before context compaction | PreCompact | PreCompact | - |
| Safety-net log entry when a session ends unsaved | SessionEnd | SessionEnd (3 s limit) | - |

How it works:
- A fingerprint of the project (last non-memory commit, `git diff HEAD`, untracked files; shell's own files excluded) is compared with the one stored at the last `save`. It lives in `<git-dir>/shell-autosave.json`, per clone, never committed.
- The Stop hook counts turns that changed the project. Default: after 3 such turns, or 20 minutes after the first unsaved change, it asks the agent to update memory silently and run `save`. Unchanged turns cost nothing. A loop guard prevents repeat prompts in the same turn.
- Before a compaction the next Stop saves immediately. If a session ends unsaved, SessionEnd writes an `auto (session ended unsaved)` log entry (script only, no model), and the next briefing says `Unsaved work since last save` so the next agent reconciles and saves.
- Milestones carry a `done when` criterion. When it is met the agent marks the milestone done, starts the next one and tells you in one line.
- `save` commits memory automatically: only `.shell/`, `AGENTS.md` and `CLAUDE.md`, message `shell: save — <summary>`, never your other staged files, never pushed. It skips during a merge/rebase/cherry-pick/revert/bisect and in a repo without commits. It also refuses to commit a memory file that holds a secret-like string. If the commit fails (for example a pre-commit hook) the files stay saved and a warning is printed. Use `save --no-commit` to skip once.
- Outside git, autosave and auto-commit are off. The briefing still works.

Change the defaults in `.shell/shell.json`:

```json
"autosave": { "enabled": true, "min_turns": 3, "max_minutes": 20 },
"auto_commit": true,
"auto_milestones": true
```

- `autosave.enabled`: false turns off the Stop, PreCompact and SessionEnd behaviour.
- `autosave.min_turns` / `autosave.max_minutes`: the throttle. Lower `min_turns` to 1 to save after every changed turn.
- `auto_commit`: false leaves memory changes uncommitted.
- `auto_milestones`: false makes agents ask before marking a milestone done, and silences the `done when` doctor warning.

Repositories initialized with v0.1.0 keep working: missing keys use these defaults. In a git repository without shell memory, the first session offers once to set it up; declining ends it for good (`~/.shell/state.json`; override the directory with `SHELL_HOME`).

Host notes:
- Codex requires you to trust the plugin hooks: open `/hooks` and approve them, or they will not run.
- Antigravity has no compaction or session-end hooks. It relies on the Stop throttle plus the next-session reconcile (the briefing flags unsaved work).
- Hosts without hooks (Cursor, Copilot, others) follow the same rules from `AGENTS.md`: save at the triggers it lists.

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

**Are secrets stored?** The protocol forbids it, `doctor` flags secret-like strings and auto-commit refuses them. Pattern checks cannot catch every secret. Rotate any secret that reached git history.

**Several agents at the same time?** `log.md` is append-only (newest entry on top), so entries merge cleanly. `state.md` is last-writer-wins. Autosave and auto-commit keep saves frequent.

**Does it change my code?** No. Auto-commit touches memory files only.

## License

MIT. See `LICENSE`.
