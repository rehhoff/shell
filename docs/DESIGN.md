# shell — design spec (v0.1.0)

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
  "shell_version": "0.1.0",
  "project": "<name>",
  "created": "2026-12-14",
  "log_keep": 15,
  "brief_max_chars": 6000,
  "brief_log_entries": 3,
  "stale_commits": 5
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
| `snapshot --out FILE` | Before-state for restructure: each agent-context source (path, sha256, content units), plus every git-tracked file path + blob hash (`git ls-files -s`), HEAD sha. Default out: `<git-dir>/shell-snapshot.json` (untracked). |
| `archive PATH... [--date D]` | Copy each file verbatim to `.shell/archive/<date>/<path>`. Never moves or deletes. |
| `verify --snapshot FILE [--allow PATH...] [--json]` | (a) **Memory coverage**: every content unit from the snapshot is found in active memory (AGENTS.md, CLAUDE.md, `.shell/preferences.md`, `.shell/memory/*.md`, nested AGENTS.md/CLAUDE.md, any source still present) → list missing units; units found only in `.shell/archive/` count as missing. (b) **Project unchanged**: every snapshot-tracked file not in the agent allowlist has the same blob hash and still exists. (c) `doctor` has no errors. Exit 0 only if (a), (b), (c) pass. `--allow` adds extra paths to the allowlist (e.g. a script whose reference to CLAUDE.md was updated). |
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
Match: normalized unit is a substring of the normalized concatenation of active memory
(with each line normalized the same way, joined by `\n`).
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
  command `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/shell.py" hook session-start --format claude`.
  Codex exports `CLAUDE_PLUGIN_ROOT` for compatibility, and the output shape is identical.
- `hooks.json` at plugin root (Antigravity; cwd = plugin root):
  `python3 ./scripts/shell.py hook session-start --format antigravity`.

## 8. Doctor checks

Errors: missing `.shell/shell.json` or invalid JSON; missing memory file; AGENTS.md
missing or without managed block; CLAUDE.md block missing `@AGENTS.md`; unbalanced
managed markers; secrets-looking strings in memory (`-----BEGIN .*PRIVATE KEY-----`,
`AKIA[0-9A-Z]{16}`, `ghp_[A-Za-z0-9]{36}`, `sk-[A-Za-z0-9]{20,}`, `xox[bp]-`).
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
