# shell — design spec (v0.2.1)

`shell` makes the AI agent an interchangeable shell around a repository. All durable
agent context (goal, milestones, state, next step, decisions, knowledge, working
preferences) lives in plain Markdown inside the repo, committed to git. Any agent
(Claude Code, OpenAI Codex, Google Antigravity CLI, plus anything that reads
`AGENTS.md`) picks up exactly where the previous one stopped.

Principles

1. **Files are the memory.** No database, no vendor memory. Plain Markdown, committed.
2. **Works without the plugin.** `AGENTS.md` carries the full protocol in plain text, so a
   teammate or an agent without the plugin still follows it. The plugin adds convenience
   (skills, auto-briefing hook, deterministic scripts).
3. **One source of truth.** `AGENTS.md` is canonical. `CLAUDE.md` only imports it.
   No duplicated instruction files.
4. **Agent layer only.** `shell` never moves, renames or edits source code, build files or
   human docs. Restructure touches agent-context files only. That is what guarantees the
   project behaves identically afterwards.
5. **Lossless.** Every migrated file is archived verbatim; `verify` proves every line of the
   old context is still present in active memory and that no non-agent file changed.
6. **Token-lean.** Briefing is capped (`brief_max_chars`). Log keeps the newest N entries;
   older ones move verbatim to an archive file.
7. **Python ≥ 3.8 stdlib only** for `scripts/shell.py`. Hooks never fail a session: on any
   error they print nothing and exit 0.

---

## 1. Target repository layout (created by `init`)

```
AGENTS.md                    canonical agent entry point (managed block + user rules)
CLAUDE.md                    shim: managed block containing only `@AGENTS.md`
.shell/
  shell.json                 config + schema version
  preferences.md             working preferences (rendered into AGENTS.md)
  memory/
    project.md               goal, scope, stack & commands, constraints, milestones
    state.md                 now / next steps / blockers  (volatile; frontmatter stamp)
    log.md                   session log, newest first (bounded)
    decisions.md             ADR log
    knowledge.md             conventions, gotchas, commands, glossary
  archive/                   verbatim copies of migrated files + old log entries
    YYYY-MM-DD/<original path>
    log-YYYY.md
```

Host coverage

| Host | Reads context from | Skills | Auto-briefing hook |
|---|---|---|---|
| Claude Code | `CLAUDE.md` → `@AGENTS.md` | plugin `skills/` → `/shell:<name>` | `hooks/hooks.json` SessionStart |
| OpenAI Codex (CLI/app) | `AGENTS.md` | plugin `skills/` | `hooks/hooks.json` SessionStart (same file, same format) |
| Antigravity CLI (`agy`, Gemini) | `AGENTS.md` | plugin `skills/` → `/<name>` | root `hooks.json` SessionStart (`injectSteps`) |
| Cursor, Copilot, others | `AGENTS.md` | – | – |

Gemini CLI stopped serving consumer accounts on 2026-06-18; Antigravity CLI is its
successor and is the supported Gemini host.

## 2. Managed blocks

Generated regions are fenced so `sync` can rewrite them without touching user content:

```
<!-- shell:begin (managed by the shell plugin: edit .shell/ files, then run sync) -->
...
<!-- shell:end -->
```

Exactly one block per file. Content outside the block belongs to the user and is never
modified by scripts. In `AGENTS.md` the block is at the top; user/project rules follow
under `## Project rules`. In `CLAUDE.md` the block contains only `@AGENTS.md`; anything
Claude-specific may follow below it.

## 3. File formats

### `.shell/shell.json`
```json
{
  "schema": 1,
  "shell_version": "0.2.1",
  "project": "<name>",
  "created": "2026-12-14",
  "log_keep": 15,
  "brief_max_chars": 6000,
  "brief_log_entries": 3,
  "stale_commits": 5,
  "autosave": { "enabled": true, "min_turns": 3, "max_minutes": 20 },
  "auto_commit": true,
  "auto_milestones": true
}
```

### Frontmatter (all memory files)
```
---
shell: state            # one of: project | state | log | decisions | knowledge | preferences
updated: 2026-12-14T09:30:00+01:00
---
```
`state.md` also carries `head: <git short sha or ->` and `by: <agent/model>`.
Parsing: simple `key: value` lines between the first two `---` lines. No YAML library.

### `project.md` sections (H2, exact names)
`## Goal`, `## Scope`, `## Stack and commands`, `## Constraints`, `## Milestones`,
`## Related docs`.

Milestones are a checklist, one per line, IDs stable:
```
- [x] M1: Scaffold app — done 2026-12-10
- [ ] M2: Sync engine (active)
- [ ] M3: Release 1.0
```
Exactly one open milestone may carry ` (active)`.

### `state.md` sections
`## Now`, `## Next steps` (numbered list; item 1 = the very next action),
`## Blockers and open questions`, `## Notes for the next session`.

### `log.md`
Header `# Session log` then entries, newest first:
```
## 2026-12-14 09:30 · claude-opus-5-5 · a1b2c3d
- Summary line(s)
```

### `decisions.md`
```
## ADR-001: Use SQLite for local cache
- Date: 2026-12-14 · Status: accepted
- Context: ...
- Decision: ...
- Consequences: ...
```
Statuses: proposed | accepted | superseded by ADR-NNN.

### `knowledge.md` sections
`## Conventions`, `## Gotchas`, `## Useful commands`, `## Glossary`.

Placeholder marker in templates: `TODO(shell)`. `doctor` warns while any remain in
project.md Goal or state.md Next steps.

## 4. `scripts/shell.py` CLI

Global: `--root PATH` (default: `git rev-parse --show-toplevel` of cwd, else cwd).
`--json` where noted prints machine-readable output. Exit codes: 0 ok, 1 check failed,
2 usage error, 3 refused (would overwrite / existing context found).
Plugin root = parent of `scripts/`. Templates in `<plugin>/templates/`.

| Command | Purpose |
|---|---|
| `init [--name N] [--goal TEXT] [--adopt] [--prefs PATH] [--json]` | Scaffold §1 from templates. Never overwrites an existing file. If agent-context sources (§5) with content exist and `--adopt` not given → exit 3 listing them. With `--adopt`: create missing files, insert managed block at top of existing AGENTS.md / CLAUDE.md (keeping their content below). Preferences source order: `--prefs`, `~/.shell/preferences.md`, `<plugin>/templates/preferences.md`. Finishes with a `sync`. |
| `sync [--pull-prefs] [--json]` | Re-render managed blocks of AGENTS.md and CLAUDE.md from `templates/agents-block.md` + `.shell/preferences.md`. `--pull-prefs` first copies `~/.shell/preferences.md` over `.shell/preferences.md`. Idempotent. |
| `brief [--format text\|json] [--max-chars N]` | Compose the session briefing (§6). |
| `hook session-start --format claude\|codex\|antigravity` | Read stdin JSON (tolerant), resolve repo root from stdin `cwd` / `workspacePaths[0]` / env `CLAUDE_PROJECT_DIR` / cwd. No `.shell/` → print nothing, exit 0. Else emit briefing in host format (§7). Any exception → print nothing, exit 0. |
| `analyze [--json]` | Report (§5): sources found, conformance checks, references to agent files from other files, recommendation `init` / `restructure` / `repair` / `ok`. |
| `snapshot --out FILE` | Before-state for restructure: each agent-context source (path, sha256, content units), plus HEAD sha. Default out: `<git-dir>/shell-snapshot.json` (untracked). |
| `archive PATH... [--date D]` | Copy each file verbatim to `.shell/archive/<date>/<path>`. Never moves or deletes. |
| `verify --snapshot FILE [--allow PATH...] [--json]` | (a) **Memory coverage**: every content unit from the snapshot is found in active memory (AGENTS.md, CLAUDE.md, `.shell/preferences.md`, `.shell/memory/*.md`, nested AGENTS.md/CLAUDE.md, any source still present) → list missing units; units found only in `.shell/archive/` count as missing. (b) **Project unchanged**: `git diff <snapshot head>` lists no modified or deleted file outside the agent allowlist. (c) `doctor` has no errors. Exit 0 only if (a), (b), (c) pass. `--allow` adds extra paths to the allowlist (e.g. a script whose reference to CLAUDE.md was updated). |
| `doctor [--fix] [--json]` | Checks (§8). `--fix` applies only safe fixes: create missing files from templates, `sync`. |
| `save --by AGENT --summary TEXT [--item TEXT]... [--json]` | Stamp state.md frontmatter (`updated`, `head`, `by`); prepend a log entry (summary + `- item` bullets); rotate log beyond `log_keep` entries verbatim into `.shell/archive/log-YYYY.md` (by entry year). Does not write Now/Next — the agent edits those first. |
| `milestone list\|add TITLE\|start ID\|done ID [--json]` | Edit the checklist in project.md. `add` assigns next `M<n>`. `start` moves ` (active)` marker. `done` checks it, appends ` — done <date>`, removes active marker. |
| `decide --title T --context C --decision D --consequences X [--status S]` | Append next ADR-NNN to decisions.md. |
| `status [--json]` | Compact dashboard: project, goal (first line), milestone progress `2/5`, active milestone, first next step, last save age + commits since, doctor error/warn counts. |

### Content units (snapshot/verify)
From a Markdown/text file: split into lines; drop empty lines, lines that are only
headings markers/rules (`---`, `***`), frontmatter delimiters, managed-block markers.
Normalize: strip leading list markers (`-`, `*`, `+`, `1.`, `- [ ]`, `- [x]`, `>`),
strip heading `#`s, lowercase, collapse whitespace, strip trailing punctuation `.:;,`.
Keep units ≥ 3 chars. Code fence lines are units too (commands matter).
Match: normalized unit equals a whole line of active memory, normalized the same way. Wording that
shell formats add (`M1: `, `ADR-001: `, `Decision: `, ` (active)`, ` — done …`) is ignored.
`.mdc`/rules files: strip their frontmatter before unitizing.

## 5. Agent-context sources (analyze / snapshot)

Instruction files (migrate into shell):
`CLAUDE.md`, `CLAUDE.local.md`, `.claude/CLAUDE.md`, `AGENTS.md` (root), `GEMINI.md`,
`.gemini/GEMINI.md`, `.cursorrules`, `.cursor/rules/**/*.mdc|*.md`, `.windsurfrules`,
`.windsurf/rules/**/*.md`, `.github/copilot-instructions.md`,
`.github/instructions/*.instructions.md`, `.clinerules` (file or dir), `.agents/rules/*.md`,
`.kiro/steering/*.md`, `CONVENTIONS.md`.

AI memory files (migrate): `memory-bank/**/*.md`, `.ai/**/*.md`, `.context/**/*.md`,
`HANDOFF.md`, `PROGRESS.md`, `NOTES.md` when it reads as agent notes (report only — the
agent decides), `.claude/memory/**/*.md`.

Human planning docs (never moved; linked from project.md `## Related docs`):
`README*`, `ROADMAP.md`, `TODO.md`, `CHANGELOG.md`, `docs/adr/**`, `docs/decisions/**`.

Nested `AGENTS.md` / `CLAUDE.md` below the root are scoped rules: listed, left in place.

Reference scan: search git-tracked text files (< 512 KB, skip binaries and `.shell/`) for
the basenames of instruction/memory sources found; report `path:line`.

Conformance checks for the report: `.shell/shell.json` valid; each §1 file present;
AGENTS.md managed block present and current; CLAUDE.md block imports `@AGENTS.md`;
no duplicate instruction files (GEMINI.md, .cursorrules … next to AGENTS.md).

Recommendation: no `.shell/` and no sources → `init`; no `.shell/` and sources → `restructure`;
`.shell/` present with errors or leftover sources → `repair`; else `ok`.

## 6. Briefing content (`brief`)

```
# shell briefing — <project>
Goal: <first paragraph of ## Goal>
Milestones: 2/5 done · active: M3 Sync engine
Now: <## Now>
Next steps: <## Next steps, max 5>
Blockers: <## Blockers..., or none>
Last session (<age>, <by>): <newest log entry bullets>
<N> commit(s) since last save → memory may be stale; reconcile with `git log` first.
Protocol: AGENTS.md. Save before ending: /shell:save (or update .shell/memory/state.md + log.md).
```
Trim to `brief_max_chars`, cutting older log entries first, then lists. Staleness line only
if commits since `state.md head` ≥ 1 (warn) — computed with `git rev-list --count <head>..HEAD`
when head is a valid commit.

## 7. Hook output formats

- claude / codex: `{"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "<brief>"}}`
- antigravity: `{"injectSteps": [{"userMessage": "<brief>"}]}`

Hook definitions in the plugin:
- `hooks/hooks.json` (Claude Code + Codex, `"hooks"` wrapper, SessionStart matcher `startup|resume|clear|compact`),
  command `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/shell.py" hook session-start --format claude || python <same>`;
  `commandWindows` (Codex only) uses plain `python`.
  Codex exports `CLAUDE_PLUGIN_ROOT` for compatibility, and the output shape is identical.
- `hooks.json` at plugin root (Antigravity; cwd = plugin root):
  `python3 ./scripts/shell.py hook session-start --format antigravity`.

## 8. Doctor checks

Errors: missing `.shell/shell.json` or invalid JSON; missing memory file; AGENTS.md
missing or without managed block; CLAUDE.md block missing `@AGENTS.md`; unbalanced
managed markers; secrets-looking strings in memory (`-----BEGIN .*PRIVATE KEY-----`,
`AKIA[0-9A-Z]{16}`, `ghp_[A-Za-z0-9]{36}`, `github_pat_…`, `sk-…` including `sk-ant-…` and `sk-proj-…`, `xox[bp]-`).
Warnings: managed block outdated (needs `sync`); `TODO(shell)` left in Goal or Next steps;
no `(active)` milestone while open milestones exist; more than one active; state.md
stale (commits since head ≥ `stale_commits`); log over `log_keep` entries; duplicate
instruction files next to AGENTS.md; any memory file > 12 000 chars; leftover
migratable sources (§5).

## 9. Skills (plugin `skills/<name>/SKILL.md`)

| Skill | Role |
|---|---|
| `init` | New repo: run `init`, interview the user (goal, scope, milestones, very next step), fill project.md + state.md, run doctor. Refuses on existing context → hands over to `analyze`. |
| `analyze` | Run `analyze`, explain findings, recommend; on approval hand over to `restructure`. |
| `restructure` | Lossless migration of existing agent context (§10). |
| `save` | End of session/milestone checkpoint: update Now/Next/Blockers, knowledge, decisions, milestones; run `save`. |
| `resume` | Start of session: briefing + reconcile with git commits since last save; state the next step and confirm. |
| `status` | Dashboard. |
| `milestone` | Add/start/complete/list milestones. |
| `decide` | Record an ADR. |
| `doctor` | Health check + safe fixes; suggests `/shell:save` or `restructure` where needed. |
| `sync` | Re-render managed blocks; pull global preferences. |

Each skill locates the script as `${CLAUDE_PLUGIN_ROOT}/scripts/shell.py` on Claude Code
(substituted inline), otherwise `scripts/shell.py` relative to the skill's own directory
(`../../scripts/shell.py`). If Python is unavailable, the skill performs the same steps by
editing the files directly — every step is described in plain terms.

## 10. Restructure procedure

0. Preconditions: git repo (else stop; offer `git init` + initial commit); clean tree
   (else ask to commit/stash). Never proceed on uncommitted user work.
1. `analyze --json`; present plan (sources → destinations, references to update). Explicit
   user approval required.
2. `git switch -c shell/restructure-<date>`; `git tag shell-pre-restructure-<date>`.
3. `snapshot` (default path inside .git).
4. `init --adopt`.
5. `archive` every source to be migrated.
6. Migrate content unit by unit (agent judgment):
   - instructions/rules → AGENTS.md `## Project rules` (outside block)
   - goal/scope/stack/commands/constraints/milestones → project.md
   - current status/next/blockers → state.md; history → log.md (one entry "imported")
   - decisions → decisions.md; conventions/gotchas/glossary → knowledge.md
   - user working preferences → `.shell/preferences.md` (then `sync`)
   - genuinely host-specific content (Claude-only tool notes) → below the block in CLAUDE.md
   Preserve wording; dedupe exact duplicates only.
7. Replace sources: CLAUDE.md → block + host-specific remainder; other root instruction
   files (GEMINI.md, .cursorrules, …) removed with `git rm` (archived + in history).
   Human docs stay; link them in project.md `## Related docs`.
8. Update references found by analyze; list those paths in `verify --allow`.
9. `verify --snapshot …` until exit 0. A missing unit is either migrated or shown to the
   user, who explicitly marks it obsolete (then record it in log entry "dropped:").
10. Commit on the branch: `shell: restructure agent context (lossless)`. Show `git diff --stat`
    vs tag. Rollback: `git switch - && git branch -D shell/restructure-<date>`.

## 11. Autonomy (v0.2.0)

Goal: hands-off. The user works on the project; shell keeps memory current without being asked.
Every automatic behaviour is driven by hooks + `scripts/shell.py`; `AGENTS.md` carries the same
rules in plain text for hosts or setups without hooks.

### 11.1 Config additions (`.shell/shell.json`, defaults written by init, read with fallbacks)
```json
"autosave": { "enabled": true, "min_turns": 3, "max_minutes": 20 },
"auto_commit": true,
"auto_milestones": true
```
Missing keys → these defaults (repos initialized with v0.1.0 keep working).

### 11.2 Change fingerprint
Detects "project changed since last save", ignoring shell's own files.
`fingerprint = sha256(` last commit touching non-memory paths
(`git log -1 --format=%H -- . ':(exclude).shell' ':(exclude)AGENTS.md' ':(exclude)CLAUDE.md'`)
`+` `git diff HEAD --no-ext-diff --full-index` with the same excludes `+` sorted untracked files
(`git ls-files --others --exclude-standard`, same excludes) each with size and mtime `)`.
Memory-only commits (auto-commit) therefore never change the fingerprint. Non-git dir → no
fingerprint → all autosave features off (brief still works).

### 11.3 Local autosave state
`<git-dir>/shell-autosave.json` (per clone, never committed):
```json
{"saved_fp": "...", "last_fp": "...", "pending_turns": 0, "first_unsaved_at": null,
 "force": false, "saved_at": "ISO"}
```
`save` sets `saved_fp = last_fp = current`, resets `pending_turns`, `first_unsaved_at`, `force`.
Missing file → treat current fingerprint as saved at first Stop (no save prompt on a clean start),
except when state.md `head` differs from the newest non-memory commit (then `force`).
All writes are atomic (temp file + rename). `save`, `decide`, `milestone` and the session-end entry hold
an OS file lock on `.shell/shell.json`, so parallel agents do not lose each other's entries. All hook paths swallow errors.

### 11.4 Hooks

| Event | Claude Code | Codex | Antigravity | Script | Effect |
|---|---|---|---|---|---|
| SessionStart | ✓ | ✓ | ✓ | `hook session-start` | Briefing (§6) or init offer (§11.7) |
| Stop | ✓ | ✓ | ✓ | `hook stop` | Throttled autosave prompt |
| PreCompact | ✓ | ✓ | – | `hook pre-compact` | Set `force` so the next Stop saves |
| SessionEnd | ✓ | ✓ (≤3 s) | – | `hook session-end` | Script-only safety-net log entry |

`hook stop` logic:
1. No `.shell/`, autosave disabled, or loop guard set (`stop_hook_active` true for Claude/Codex,
   `continuationActive` true for Antigravity) → print nothing, exit 0.
2. `cur` = fingerprint. If `cur == saved_fp` and not `force` → reset counters, print nothing.
3. If `cur != last_fp` → `pending_turns += 1`; set `first_unsaved_at` if null; `last_fp = cur`.
4. Trigger if `force` or `pending_turns >= min_turns` or minutes since `first_unsaved_at >= max_minutes`.
   Not triggered → persist state, print nothing.
5. Triggered → emit continue-instruction (text in 11.5):
   - claude/codex: `{"decision": "block", "reason": TEXT}`
   - antigravity: `{"decision": "continue", "reason": TEXT}`

`hook pre-compact`: set `force = true` (if fingerprint differs from saved). No output.
`hook session-end`: if fingerprint differs from `saved_fp`: prepend a log entry
`## <date time> · auto (session ended unsaved) · <head>` with bullets: commits since state.md
head (subjects, max 10) and changed/untracked non-memory files (max 15); then auto-commit (§11.6).
Do not touch state.md and do not update `saved_fp`, so the next briefing still flags unsaved work.
Must finish < 2 s: use subprocess timeouts of 1 s per git call, skip steps on timeout.

Briefing (§6) adds, when `cur != saved_fp`: `Unsaved work since last save (<n> files changed,
<m> commits) → reconcile state.md with it, then save.` After a compaction start (`source` =
`compact`) it adds: `Context was compacted: save shell memory before continuing.`

### 11.5 Autosave instruction text (Stop reason)
```
shell autosave: project changed since the last memory save. Before finishing, update shell memory
silently and briefly: (1) state.md Now / Next steps / Blockers, (2) new facts → knowledge.md,
decisions → decisions.md, (3) if the active milestone's "done when" is met, run milestone done
and start the next one, and tell the user in one line, (4) run: <SCRIPT> save --by "<model>"
--summary "<one line>" [--item ...]. Do not ask the user anything for this. Then finish your reply.
```
`<SCRIPT>` = absolute path of the running shell.py, after the name of the running interpreter (`python3 "<path>"`).

### 11.6 Auto-commit
After `save` (and the session-end entry), when `auto_commit` is true and the dir is a git repo:
skip if a merge/rebase/cherry-pick/revert/bisect is in progress or HEAD is unborn;
skip with a warning if a changed memory file holds a secret-like string (§8);
`git add -- .shell AGENTS.md CLAUDE.md` (only paths that exist, changed and are not git-ignored), then
`git commit -m "shell: save — <summary>" --only -- <same paths>` (no `--no-verify`).
`--only` guarantees the user's other staged changes are not included. Nothing to commit → skip.
Commit failure (e.g. pre-commit hook) → leave files, print a warning, exit 0 (memory is still
saved on disk). Never push. `save --no-commit` disables per call.

### 11.7 Init offer (once per repo)
`hook session-start` in a git repo (has `.git`) with no `.shell/`, not under the user's home
directory root itself, and whose repo root is not in `~/.shell/state.json` `offered` list:
add the root to `offered` and emit: `shell: this repository has no shell memory. In your first
reply, offer the user in one sentence to set it up (shell init skill — or analyze, if agent files
like CLAUDE.md exist: <list>). If they decline, do not raise it again.` Otherwise print nothing.
`~/.shell/` honours `SHELL_HOME` env override (tests).

### 11.8 Milestones with completion criteria
Line format: `- [ ] M2: Sync engine (active) — done when: two devices sync offline edits`.
`milestone add TITLE [--done-when TEXT]`; parsing keeps working when the criterion is absent.
`done` keeps the criterion and appends ` — done <date>`. `list`/`status`/`brief` show the
active milestone's criterion. doctor warns when an open milestone lacks `done when` (only if
`auto_milestones`). When `auto_milestones` is false, the agent asks before `milestone done`.

### 11.9 Protocol text changes (AGENTS.md block)
- Saving is automatic when hooks run; on a `shell autosave` instruction, save immediately and
  silently. Without hooks, save at the triggers already listed.
- Save immediately after completing a milestone.
- Milestones: mark done yourself when "done when" is met, start the next, tell the user in one
  line (or ask first if `auto_milestones` is false).
- Record decisions/facts as they happen without asking.
- Memory commits are automatic (`shell: save — …`); never commit project code on shell's behalf.
