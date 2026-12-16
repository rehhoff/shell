#!/usr/bin/env python3
"""shell: deterministic core of the shell plugin (see docs/DESIGN.md).

Single file, Python >= 3.8, standard library only.
Exit codes: 0 ok, 1 check failed, 2 usage error, 3 refused.
"""
import argparse
import contextlib
import copy
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

VERSION = "0.2.1"
PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATES = os.path.join(PLUGIN_ROOT, "templates")
SHELL_DIR = ".shell"
MEMORY_NAMES = ("project", "state", "log", "decisions", "knowledge")
DEFAULT_CONFIG = {
    "schema": 1, "shell_version": VERSION, "project": "", "created": "",
    "log_keep": 15, "brief_max_chars": 6000, "brief_log_entries": 3, "stale_commits": 5,
    "autosave": {"enabled": True, "min_turns": 3, "max_minutes": 20},
    "auto_commit": True, "auto_milestones": True,
}
# Pathspec that leaves out shell's own files (memory + managed instruction files), see DESIGN.md 11.2.
NONMEM = ["--", ".", ":(exclude).shell", ":(exclude)AGENTS.md", ":(exclude)CLAUDE.md"]
MEMORY_PATHS = (".shell", "AGENTS.md", "CLAUDE.md")
AUTOSAVE_FILE = "shell-autosave.json"
OFFER_LIMIT = 8
BEGIN_PREFIX = "<!-- shell:begin"
BEGIN_LINE = BEGIN_PREFIX + " (managed by the shell plugin: edit .shell/ files, then run sync) -->"
END_LINE = "<!-- shell:end -->"
SHIM_BODY = "@AGENTS.md"
AGENTS_TAIL = "\n## Project rules\n\n<!-- Add project-specific rules for all agents here. -->\n"
ACTIVE = " (active)"
LARGE_FILE_CHARS = 12000
SECRET_PATTERNS = [
    ("private key", re.compile(r"-----BEGIN .*PRIVATE KEY-----")),
    ("AWS access key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("GitHub token", re.compile(r"ghp_[A-Za-z0-9]{36}")),
    ("GitHub token", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    # Covers sk-ant-... and sk-proj-...; the unbroken run of 20 keeps kebab-case words out.
    ("API key (sk-)", re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]*[A-Za-z0-9_]{20,}")),
    ("Slack token", re.compile(r"xox[bp]-")),
]


class ShellError(Exception):
    """Expected failure: message goes to stderr, `code` is the exit status."""

    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


# --------------------------------------------------------------------------- basics

def read_text(path):
    # surrogateescape + newline="" keeps unknown bytes and CRLF intact on round trip.
    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as fh:
        return fh.read()


def write_text(path, text):
    """Atomic write (temp file + rename): a killed process never leaves a truncated file."""
    path = os.path.realpath(path)  # write through a symlink instead of replacing it
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.tmp-%d" % (path, os.getpid())
    try:
        with open(tmp, "w", encoding="utf-8", errors="surrogateescape", newline="") as fh:
            fh.write(text)
        if os.path.exists(path):
            shutil.copymode(path, tmp)
        for attempt in range(5):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:  # Windows: another process has the file open for a moment
                if attempt == 4:
                    raise
                time.sleep(0.05)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def read_lf(path):
    return read_text(path).replace("\r\n", "\n")


def one_line(text):
    return " ".join(text.split())


@contextlib.contextmanager
def memory_lock(root, wait=15):
    """Serialize read-modify-write of memory files between processes; the OS drops the lock if we die."""
    path = os.path.join(root, SHELL_DIR, "shell.json")
    if not os.path.isfile(path):
        yield
        return
    with open(path, "rb") as fh:
        deadline = time.monotonic() + wait
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    fh.seek(1 << 30)  # Windows locks block readers, so lock a byte far past the end
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except (BlockingIOError, PermissionError):
                if time.monotonic() >= deadline:
                    raise ShellError("another shell process is writing memory: try again", 1)
                time.sleep(0.05)
            except OSError:  # filesystem without lock support
                break
        yield  # closing the file releases the lock


def now():
    return datetime.datetime.now().astimezone().replace(microsecond=0)


def emit(obj):
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def minutes_since(iso):
    try:
        then = datetime.datetime.fromisoformat(iso)
    except (ValueError, TypeError):
        return None
    current = datetime.datetime.now(then.tzinfo) if then.tzinfo else datetime.datetime.now()
    return (current - then).total_seconds() / 60.0


def age_text(iso):
    minutes = minutes_since(iso)
    if minutes is None:
        return "unknown age"
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return "%dm ago" % minutes
    if minutes < 1440:
        return "%dh ago" % (minutes // 60)
    return "%dd ago" % (minutes // 1440)


def git_run(root, args, timeout=10):
    """Run git in root; return (returncode, stdout, stderr). returncode is None on timeout or missing git."""
    try:
        proc = subprocess.Popen(["git"] + list(args), cwd=root, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as exc:
        return None, "", str(exc)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.terminate()  # SIGTERM first so git can remove its lock files
        try:
            proc.communicate(timeout=0.3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
        return None, "", "timeout"
    except (OSError, subprocess.SubprocessError) as exc:
        return None, "", str(exc)
    return proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


def git(root, *args, timeout=10):
    """Run git in root; return stdout text, or None on any failure (not a repo, no git, timeout)."""
    code, out, _ = git_run(root, args, timeout)
    return out if code == 0 else None


def short_head(root):
    out = git(root, "rev-parse", "--short", "HEAD")
    return out.strip() if out and out.strip() else "-"


def commits_since(root, head, timeout=10):
    """Non-memory commits after `head` on HEAD, or None when head is unusable (unknown, no git)."""
    if not head or head == "-":
        return None
    out = git(root, "rev-list", "--count", head + "..HEAD", *NONMEM, timeout=timeout)  # memory-only commits do not count
    return int(out.strip()) if out and out.strip().isdigit() else None


def find_root(start):
    start = os.path.abspath(start)
    top = git(start, "rev-parse", "--show-toplevel")
    return os.path.normpath(top.strip()) if top and top.strip() else start


SKIP_DIRS = {".git", SHELL_DIR, "node_modules", ".venv", "venv", "__pycache__"}


def list_files(root):
    """Project files (tracked + untracked-not-ignored via git, else a directory walk), minus .shell/."""
    out = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    if out is not None:
        names = [n for n in out.split("\0") if n]
    else:
        names = []
        for base, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            names += [os.path.relpath(os.path.join(base, f), root).replace(os.sep, "/") for f in files]
    return sorted(n for n in set(names)
                  if not n.startswith(SHELL_DIR + "/") and os.path.isfile(os.path.join(root, n)))


def shell_path(root, *parts):
    return os.path.join(root, SHELL_DIR, *parts)


def mem_path(root, name):
    return shell_path(root, "memory", name + ".md")


def read_mem(root, name):
    path = mem_path(root, name)
    return read_lf(path) if os.path.isfile(path) else ""


def merge_config(cfg, data):
    """Overlay user data on defaults; wrong-typed values fall back to the defaults."""
    cfg.update({k: v for k, v in data.items() if k not in ("autosave", "auto_commit", "auto_milestones")})
    for key, floor in (("log_keep", 1), ("brief_max_chars", 1), ("brief_log_entries", 0), ("stale_commits", 1)):
        if type(cfg[key]) is not int or cfg[key] < floor:
            cfg[key] = DEFAULT_CONFIG[key]
    cfg["project"] = str(cfg["project"])
    auto = dict(DEFAULT_CONFIG["autosave"])
    given = data.get("autosave")
    if isinstance(given, dict):
        if isinstance(given.get("enabled"), bool):
            auto["enabled"] = given["enabled"]
        for key, floor in (("min_turns", 1), ("max_minutes", 0)):
            val = given.get(key)
            if isinstance(val, (int, float)) and not isinstance(val, bool) and val >= floor:
                auto[key] = val
    cfg["autosave"] = auto
    for key in ("auto_commit", "auto_milestones"):
        cfg[key] = data[key] if isinstance(data.get(key), bool) else DEFAULT_CONFIG[key]
    return cfg


def load_config(root):
    """Return (config with defaults, error message or None)."""
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    path = shell_path(root, "shell.json")
    cfg["project"] = os.path.basename(root)
    if not os.path.isfile(path):
        return cfg, ".shell/shell.json is missing"
    try:
        data = json.loads(read_text(path))
        if not isinstance(data, dict):
            raise ValueError("not an object")
    except ValueError as exc:
        return cfg, ".shell/shell.json is invalid: %s" % exc
    return merge_config(cfg, data), None


def global_dir():
    """User-level shell directory: $SHELL_HOME, else ~/.shell."""
    return os.environ.get("SHELL_HOME") or os.path.join(os.path.expanduser("~"), ".shell")


def require_shell(root):
    if not os.path.isfile(shell_path(root, "shell.json")):
        raise ShellError("not initialized: run `init` first", 1)


# --------------------------------------------------------------------------- markdown helpers

def split_frontmatter(lines):
    """Return (meta dict, index of first body line). Frontmatter sits between the first two `---`."""
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                meta = {}
                for line in lines[1:i]:
                    key, sep, value = line.partition(":")
                    if sep:
                        meta[key.strip()] = value.strip()
                return meta, i + 1
    return {}, 0


def set_frontmatter(text, updates):
    lines = text.split("\n")
    _, body = split_frontmatter(lines)
    if body == 0:
        lines = ["---"] + ["%s: %s" % kv for kv in updates.items()] + ["---"] + lines
        return "\n".join(lines)
    end = body - 1
    for key, value in updates.items():
        entry = "%s: %s" % (key, value)
        for i in range(1, end):
            if lines[i].partition(":")[0].strip() == key:
                lines[i] = entry
                break
        else:
            lines.insert(end, entry)
            end += 1
    return "\n".join(lines)


def section_range(lines, name):
    """(start, end) line indexes of the body of `## name`, or None."""
    for i, line in enumerate(lines):
        if re.match(r"##\s+" + re.escape(name) + r"\s*$", line):
            end = next((j for j in range(i + 1, len(lines)) if lines[j].startswith("## ")), len(lines))
            return i + 1, end
    return None


def get_section(text, name):
    """Section body without HTML comments, stripped."""
    lines = text.split("\n")
    rng = section_range(lines, name)
    if not rng:
        return ""
    body = "\n".join(lines[rng[0]:rng[1]])
    return re.sub(r"<!--.*?-->", "", body, flags=re.S).strip()


def numbered_items(section):
    items = [ln.strip() for ln in section.split("\n") if re.match(r"\s*\d+[.)]\s", ln)]
    return items or [ln.strip() for ln in section.split("\n") if ln.strip()]


def split_log(text):
    """Return (header text, entries); each entry is the text of one `## ` block."""
    lines = text.split("\n")
    first = next((i for i, ln in enumerate(lines) if ln.startswith("## ")), None)
    if first is None:
        return text.rstrip("\n"), []
    entries, cur = [], []
    for line in lines[first:]:
        if line.startswith("## ") and cur:
            entries.append(cur)
            cur = []
        cur.append(line)
    entries.append(cur)
    return "\n".join(lines[:first]).rstrip("\n"), ["\n".join(e).strip("\n") for e in entries]


def join_log(header, entries):
    return header + "\n\n" + "\n\n".join(entries) + "\n" if entries else header + "\n"


# --------------------------------------------------------------------------- managed blocks

_BEGIN_RE = re.compile(r"^" + re.escape(BEGIN_PREFIX) + r".*$", re.M)
_END_RE = re.compile(r"^" + re.escape(END_LINE) + r"[ \t]*\r?$", re.M)


def find_block(text):
    """Return (start, end, body) of the managed block, None if absent; ShellError if unbalanced."""
    begins, ends = list(_BEGIN_RE.finditer(text)), list(_END_RE.finditer(text))
    if not begins and not ends:
        return None
    if len(begins) != 1 or len(ends) != 1 or ends[0].start() < begins[0].end():
        raise ShellError("unbalanced shell:begin/shell:end markers", 1)
    return begins[0].start(), ends[0].end(), text[begins[0].end():ends[0].start()].strip("\r\n")


def apply_block(text, body, new_file_tail=""):
    """Insert or replace the managed block; everything outside it is kept byte-for-byte."""
    block = "%s\n%s\n%s" % (BEGIN_LINE, body, END_LINE)
    found = find_block(text)
    if found:
        return text[:found[0]] + block + text[found[1]:]
    if not text.strip():
        return block + "\n" + new_file_tail
    return block + "\n\n" + text


def norm_body(text):
    return text.replace("\r\n", "\n").strip()


def render_preferences(text):
    """Frontmatter and first H1 dropped, remaining headings demoted one level."""
    lines = text.replace("\r\n", "\n").split("\n")
    lines = lines[split_frontmatter(lines)[1]:]
    for i, line in enumerate(lines):
        if re.match(r"# ", line):
            del lines[i]
            break
    out, in_fence = [], False
    for line in lines:
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        elif not in_fence and re.match(r"#{1,5}\s", line):
            line = "#" + line
        out.append(line)
    return "\n".join(out).strip("\n")


def render_agents_body(root):
    prefs = read_text(shell_path(root, "preferences.md"))
    template = read_text(os.path.join(TEMPLATES, "agents-block.md"))
    return template.replace("{{PREFERENCES}}", render_preferences(prefs)).rstrip("\n")


def sync_blocks(root):
    """Re-render the managed blocks of AGENTS.md and CLAUDE.md; return {file: status}."""
    targets = (("AGENTS.md", render_agents_body(root), AGENTS_TAIL), ("CLAUDE.md", SHIM_BODY, ""))
    results = {}
    for name, body, tail in targets:
        path = os.path.join(root, name)
        exists = os.path.isfile(path)
        old = read_text(path) if exists else ""
        try:
            new = apply_block(old, body, tail)
        except ShellError as exc:
            results[name] = "error: %s" % exc
            continue
        if not exists or new != old:
            write_text(path, new)
        results[name] = "unchanged" if exists and new == old else ("updated" if exists else "created")
    return results


# --------------------------------------------------------------------------- agent-context sources (§5)

_INSTRUCTION = re.compile("|".join([
    r"CLAUDE\.md", r"CLAUDE\.local\.md", r"\.claude/CLAUDE\.md", r"AGENTS\.md", r"GEMINI\.md",
    r"\.gemini/GEMINI\.md", r"\.cursorrules", r"\.cursor/rules/.+\.(mdc|md)", r"\.windsurfrules",
    r"\.windsurf/rules/.+\.md", r"\.github/copilot-instructions\.md",
    r"\.github/instructions/[^/]+\.instructions\.md", r"\.clinerules(/.+)?",
    r"\.agents/rules/[^/]+\.md", r"\.kiro/steering/[^/]+\.md", r"CONVENTIONS\.md"]))
_MEMORY = re.compile("|".join([
    r"memory-bank/.+\.md", r"\.ai/.+\.md", r"\.context/.+\.md", r"HANDOFF\.md", r"PROGRESS\.md",
    r"\.claude/memory/.+\.md"]))
# NOTES.md is reported only: whether it is agent notes is the agent's call.
_HUMAN = re.compile("|".join([
    r"README[^/]*", r"ROADMAP\.md", r"TODO\.md", r"CHANGELOG\.md", r"NOTES\.md",
    r"docs/adr/.+", r"docs/decisions/.+"]))
_NESTED = re.compile(r"(.+/)?(AGENTS|CLAUDE)\.md")
ROOT_MANAGED = ("AGENTS.md", "CLAUDE.md")


def classify(path):
    for kind, rx in (("instruction", _INSTRUCTION), ("memory", _MEMORY), ("human", _HUMAN), ("nested", _NESTED)):
        if rx.fullmatch(path):
            return kind
    return None


def find_sources(root):
    out = []
    for path in list_files(root):
        kind = classify(path)
        if kind:
            with open(os.path.join(root, path), "rb") as fh:
                data = fh.read()
            lines = data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
            out.append({"path": path, "kind": kind, "bytes": len(data), "lines": lines})
    return out


def leftover_sources(root, sources):
    """Instruction/memory sources that still need migrating (shell-managed root files excluded)."""
    out = []
    for src in sources:
        if src["kind"] not in ("instruction", "memory"):
            continue
        text = read_text(os.path.join(root, src["path"]))
        if src["path"] in ROOT_MANAGED and has_block(text):
            continue
        if text.strip():
            out.append(src)
    return out


def has_block(text):
    try:
        return find_block(text) is not None
    except ShellError:
        return False


# --------------------------------------------------------------------------- content units (§4)

_LEAD = re.compile(r"^(?:#{1,6}\s+|[-*+]\s+(?:\[[ xX]\]\s+)?|\d+[.)]\s+|>\s*)")


def normalize(line):
    s = line.strip()
    while True:
        stripped = _LEAD.sub("", s, count=1)
        if stripped == s:
            break
        s = stripped
    return re.sub(r"\s+", " ", s).lower().rstrip(".:;,").strip()


def content_units(text, strip_fm=False):
    """List of (normalized, raw line, line number) for every meaningful line."""
    lines = text.splitlines()
    first = split_frontmatter(lines)[1] if strip_fm else 0
    units = []
    for no, raw in enumerate(lines, 1):
        s = raw.strip()
        if no <= first or not s or s.startswith(BEGIN_PREFIX) or s == END_LINE:
            continue
        if re.fullmatch(r"[-*_]{3,}|#+", s):
            continue
        n = normalize(s)
        if len(n) >= 3:
            units.append((n, s, no))
    return units


def sha256_file(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


# --------------------------------------------------------------------------- autosave: fingerprint, state, auto-commit

def git_dir(root, timeout=10):
    out = git(root, "rev-parse", "--absolute-git-dir", timeout=timeout)
    return out.strip() if out and out.strip() else None


def has_head(root, timeout=10):
    code, _, _ = git_run(root, ["rev-parse", "--verify", "-q", "HEAD"], timeout)
    return code == 0


def fingerprint(root, timeout=10):
    """Change fingerprint of the project ignoring shell's own files (DESIGN.md 11.2).

    None when it cannot be computed (not a git repo, git missing, a git call timed out)."""
    if not git_dir(root, timeout):
        return None
    digest = hashlib.sha256()
    code, _, _ = git_run(root, ["rev-parse", "--verify", "-q", "HEAD"], timeout)
    if code is None:
        return None
    if code == 0:  # a repository without commits has neither a last commit nor a diff against HEAD
        last = git(root, "log", "-1", "--format=%H", *NONMEM, timeout=timeout)
        diff = git(root, "--no-optional-locks", "diff", "HEAD", "--no-ext-diff", "--full-index", *NONMEM,
                   timeout=timeout)
        if last is None or diff is None:
            return None
        digest.update(last.strip().encode() + b"\0" + diff.encode("utf-8", "surrogateescape") + b"\0")
    others = git(root, "ls-files", "--others", "--exclude-standard", "-z", *NONMEM, timeout=timeout)
    if others is None:
        return None
    for name in sorted(n for n in others.split("\0") if n):
        try:
            st = os.lstat(os.path.join(root, name))
        except OSError:
            continue
        digest.update(("%s\0%d\0%d\n" % (name, st.st_size, st.st_mtime_ns)).encode("utf-8", "surrogateescape"))
    return digest.hexdigest()


def change_summary(root, timeout=10, spec=NONMEM):
    """(changed tracked files, untracked files); by default shell's own files are excluded."""
    changed = git(root, "--no-optional-locks", "diff", "HEAD", "--name-only", "--relative", "-z", *spec,
                  timeout=timeout)
    others = git(root, "ls-files", "--others", "--exclude-standard", "-z", *spec, timeout=timeout)
    split = lambda out: sorted(n for n in (out or "").split("\0") if n)  # noqa: E731
    return split(changed), split(others)


AUTOSAVE_DEFAULT = {"saved_fp": None, "last_fp": None, "pending_turns": 0, "first_unsaved_at": None,
                    "force": False, "saved_at": None, "auto_logged_fp": None}


def autosave_path(root, timeout=10):
    gd = git_dir(root, timeout)
    return os.path.join(gd, AUTOSAVE_FILE) if gd else None


def read_autosave(path):
    """Autosave state dict, or None when the file is missing or unusable."""
    try:
        data = json.loads(read_text(path))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    state = dict(AUTOSAVE_DEFAULT)
    state.update({k: data[k] for k in AUTOSAVE_DEFAULT if k in data})
    try:
        state["pending_turns"] = int(state["pending_turns"])
    except (TypeError, ValueError):
        state["pending_turns"] = 0
    state["force"] = state["force"] is True
    return state


def memory_is_behind(root, timeout=10):
    """True when non-memory commits exist that state.md `head` does not cover."""
    newest = git(root, "log", "-1", "--format=%H", *NONMEM, timeout=timeout)
    if not newest or not newest.strip():
        return False
    head = split_frontmatter(read_mem(root, "state").split("\n"))[0].get("head", "-")
    count = commits_since(root, head, timeout)
    return count is None or count > 0


def fresh_autosave(root, cur, timeout=10):
    """State for a clone that has none: the current tree counts as saved, unless memory lags behind commits."""
    state = dict(AUTOSAVE_DEFAULT)
    state.update(saved_fp=cur, last_fp=cur, force=memory_is_behind(root, timeout))
    return state


def mark_saved(root):
    """`save` bookkeeping: the current fingerprint becomes the saved one. No-op outside git."""
    cur, path = fingerprint(root), autosave_path(root)
    if cur is None or path is None:
        return
    state = dict(AUTOSAVE_DEFAULT)
    state.update(saved_fp=cur, last_fp=cur, saved_at=now().isoformat())
    write_text(path, json.dumps(state))


def unsaved_info(root):
    """(files changed, commits) when the tree differs from the last save, else None."""
    cur, path = fingerprint(root), autosave_path(root)
    if cur is None or path is None:
        return None
    state = read_autosave(path)
    saved = state["saved_fp"] if state else None
    if not saved or cur == saved:
        return None
    changed, others = change_summary(root)
    head = split_frontmatter(read_mem(root, "state").split("\n"))[0].get("head", "-")
    return len(set(changed) | set(others)), commits_since(root, head) or 0


def auto_commit(root, cfg, summary, timeout=10, force_off=None):
    """Commit memory paths only (DESIGN.md 11.6). Returns {"status": committed|skipped|warning, ...}."""
    def skipped(reason):
        return {"status": "skipped", "reason": reason}

    if force_off:
        return skipped(force_off)
    if not cfg.get("auto_commit", True):
        return skipped("auto_commit is false")
    gd = git_dir(root, timeout)
    if not gd:
        return skipped("not a git repository")
    if not has_head(root, timeout):
        return skipped("no commits yet")
    for marker in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG", "rebase-merge", "rebase-apply"):
        if os.path.exists(os.path.join(gd, marker)):
            return skipped("merge/rebase/cherry-pick/revert/bisect in progress")
    changed, others = change_summary(root, timeout, ["--"] + list(MEMORY_PATHS))
    files = changed + others  # git-ignored files are not listed
    paths = [p for p in MEMORY_PATHS if os.path.exists(os.path.join(root, p))
             and any(f == p or f.startswith(p + "/") for f in files)]
    if not paths:
        return skipped("nothing to commit (no changes, or memory is git-ignored)")
    secrets = find_secrets(root, files)
    if secrets:
        return {"status": "warning", "reason": "possible secret in %s (%s): remove it, then save again" % secrets[0]}
    code, _, err = git_run(root, ["add", "--"] + paths, timeout)
    if code != 0:
        lines = [ln for ln in err.strip().splitlines() if not ln.startswith("warning:")]
        return {"status": "warning", "reason": "git add failed: " + (lines or ["?"])[-1]}
    message = "shell: save — " + (summary.strip().splitlines() or [""])[0][:200]
    code, out, err = git_run(root, ["commit", "-q", "-m", message, "--only", "--"] + paths, timeout)
    if code != 0:
        text = (err.strip() or out.strip()).splitlines()
        return {"status": "warning", "reason": "git commit failed: " + (text[-1] if text else "unknown error")}
    return {"status": "committed", "sha": short_head(root), "message": message}


def commit_text(result):
    if result["status"] == "committed":
        return "committed %s: %s" % (result["sha"], result["message"])
    if result["status"] == "skipped":
        return "commit skipped: %s" % result["reason"]
    return "warning: memory saved but not committed (%s)" % result["reason"]


# --------------------------------------------------------------------------- doctor

def find_secrets(root, rels):
    """[(path, secret kind)] for every listed file that holds a secret-like string."""
    out = []
    for rel in rels:
        path = os.path.join(root, rel)
        if os.path.isfile(path):
            text = read_text(path)
            out += [(rel, label) for label, rx in SECRET_PATTERNS if rx.search(text)]
    return out


def diagnose(root):
    findings = []

    def add(fid, level, message, path=None):
        item = {"id": fid, "level": level, "message": message}
        if path:
            item["path"] = path
        findings.append(item)

    cfg, cfg_err = load_config(root)
    if cfg_err:
        add("shell-json", "error", cfg_err, ".shell/shell.json")
    if not os.path.isdir(shell_path(root)):
        return findings
    prefs_ok = os.path.isfile(shell_path(root, "preferences.md"))
    if not prefs_ok:
        add("memory-files", "error", ".shell/preferences.md is missing", ".shell/preferences.md")
    for name in MEMORY_NAMES:
        if not os.path.isfile(mem_path(root, name)):
            add("memory-files", "error", ".shell/memory/%s.md is missing" % name, ".shell/memory/%s.md" % name)

    # Managed blocks.
    for name, shim in (("AGENTS.md", False), ("CLAUDE.md", True)):
        fid = "claude-block" if shim else "agents-block"
        path = os.path.join(root, name)
        if not os.path.isfile(path):
            add(fid, "error", "%s is missing" % name, name)
            continue
        try:
            found = find_block(read_text(path))
        except ShellError as exc:
            add("markers", "error", "%s: %s" % (name, exc), name)
            continue
        if not found:
            add(fid, "error", "%s has no managed block" % name, name)
        elif shim and not re.search(r"^@AGENTS\.md\s*$", found[2], re.M):
            add(fid, "error", "CLAUDE.md block does not import @AGENTS.md", name)
        elif (shim and norm_body(found[2]) != SHIM_BODY) or (
                not shim and prefs_ok and norm_body(found[2]) != norm_body(render_agents_body(root))):
            add("block-outdated", "warn", "%s managed block is outdated: run sync" % name, name)

    # Secrets and size.
    memory = ["%s/memory/%s.md" % (SHELL_DIR, n) for n in MEMORY_NAMES] + [SHELL_DIR + "/preferences.md"]
    for rel, label in find_secrets(root, memory + list(ROOT_MANAGED)):
        add("secret", "error", "%s looks like it contains a secret (%s)" % (rel, label), rel)
    for rel in memory:
        path = os.path.join(root, rel)
        size = len(read_text(path)) if os.path.isfile(path) else 0
        if size > LARGE_FILE_CHARS:
            add("large-file", "warn", "%s has %d chars (> %d)" % (rel, size, LARGE_FILE_CHARS), rel)

    # Memory content.
    project, state = read_mem(root, "project"), read_mem(root, "state")
    if "TODO(shell)" in get_section(project, "Goal"):
        add("todo-goal", "warn", "TODO(shell) left in project.md Goal", ".shell/memory/project.md")
    if "TODO(shell)" in get_section(state, "Next steps"):
        add("todo-next", "warn", "TODO(shell) left in state.md Next steps", ".shell/memory/state.md")
    miles = parse_milestones(project.split("\n"))
    active = [m for m in miles if m["active"] and not m["done"]]
    if len(active) > 1:
        add("multi-active", "warn", "more than one active milestone", ".shell/memory/project.md")
    elif not active and any(not m["done"] for m in miles):
        add("no-active", "warn", "open milestones exist but none is (active)", ".shell/memory/project.md")
    if cfg["auto_milestones"]:
        bare = [m["id"] for m in miles if not m["done"] and not m["done_when"]]
        if bare:
            add("milestone-done-when", "warn", "open milestone(s) without a 'done when' criterion: %s "
                "(autosave cannot close them): run milestone add --done-when, or edit project.md" % ", ".join(bare),
                ".shell/memory/project.md")
    if cfg["autosave"]["enabled"] or cfg["auto_commit"]:
        if not git_dir(root):
            add("autosave-no-git", "warn", "not a git repository: autosave and auto-commit are inactive")
        elif git_run(root, ["check-ignore", "-q", ".shell/shell.json"])[0] == 0 and cfg["auto_commit"]:
            add("memory-ignored", "warn", ".shell/ is git-ignored: auto-commit cannot commit memory",
                ".shell/shell.json")
    head = split_frontmatter(state.split("\n"))[0].get("head", "-")
    since = commits_since(root, head)
    if since is not None and since >= cfg["stale_commits"]:
        add("state-stale", "warn", "state.md is stale: %d commits since last save" % since,
            ".shell/memory/state.md")
    entries = split_log(read_mem(root, "log"))[1]
    if len(entries) > cfg["log_keep"]:
        add("log-long", "warn", "log.md has %d entries (log_keep=%d): run save to rotate"
            % (len(entries), cfg["log_keep"]), ".shell/memory/log.md")

    # Leftover sources.
    for src in leftover_sources(root, find_sources(root)):
        if src["kind"] == "memory":
            add("leftover-sources", "warn", "agent memory file not migrated: %s" % src["path"], src["path"])
        elif src["path"] not in ROOT_MANAGED:
            add("duplicate-instructions", "warn", "duplicate instruction file next to AGENTS.md: %s"
                % src["path"], src["path"])
    return findings


# --------------------------------------------------------------------------- scaffolding

def render_template(name, values, as_json=False):
    text = read_text(os.path.join(TEMPLATES, name))

    def sub(match):
        value = str(values.get(match.group(1), match.group(0)))
        return json.dumps(value)[1:-1] if as_json else value
    return re.sub(r"\{\{(\w+)\}\}", sub, text)


def preferences_source(explicit):
    if explicit:
        if not os.path.isfile(explicit):
            raise ShellError("--prefs file not found: %s" % explicit, 2)
        return explicit
    home = os.path.join(global_dir(), "preferences.md")
    return home if os.path.isfile(home) else os.path.join(TEMPLATES, "preferences.md")


def scaffold(root, name, goal, prefs):
    """Create every missing .shell file from templates; return (created, existing) relative paths."""
    stamp = now()
    values = {
        "PROJECT": name, "VERSION": VERSION, "DATE": stamp.strftime("%Y-%m-%d"), "NOW": stamp.isoformat(),
        "NOW_SHORT": stamp.strftime("%Y-%m-%d %H:%M"), "HEAD": short_head(root),
        "GOAL": goal or "TODO(shell): one or two sentences on what this project is for and what done looks like.",
    }
    plan = [(shell_path(root, "shell.json"), "shell.json")]
    plan += [(mem_path(root, n), n + ".md") for n in MEMORY_NAMES]
    created, existing = [], []
    for path, template in plan:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        if os.path.exists(path):
            existing.append(rel)
        else:
            write_text(path, render_template(template, values, template.endswith(".json")))
            created.append(rel)
    pref_path = shell_path(root, "preferences.md")
    if os.path.exists(pref_path):
        existing.append(".shell/preferences.md")
    else:
        write_text(pref_path, read_text(prefs))
        created.append(".shell/preferences.md")
    return created, existing


# --------------------------------------------------------------------------- commands: init, sync, doctor

def cmd_init(args, root):
    cfg_exists = os.path.isfile(shell_path(root, "shell.json"))
    leftovers = [] if cfg_exists else leftover_sources(root, find_sources(root))
    if leftovers and not args.adopt:
        paths = [s["path"] for s in leftovers]
        if args.json:
            emit({"refused": True, "sources": paths})
        else:
            sys.stderr.write("refused: existing agent context found (re-run with --adopt to keep it):\n"
                             + "".join("  %s\n" % p for p in paths))
        return 3
    prefs = preferences_source(args.prefs)
    for src in leftovers:
        if src["path"] in ROOT_MANAGED:  # about to gain a block: keep the original verbatim first
            archive_file(root, src["path"], now().strftime("%Y-%m-%d"))
    created, existing = scaffold(root, args.name or os.path.basename(root), args.goal, prefs)
    blocks = sync_blocks(root)
    if args.json:
        emit({"created": created, "existing": existing, "blocks": blocks})
    else:
        for rel in created:
            print("created  " + rel)
        for rel in existing:
            print("kept     " + rel)
        for name, status in blocks.items():
            print("%-8s %s" % (status, name))
    return 1 if any(s.startswith("error") for s in blocks.values()) else 0


def cmd_sync(args, root):
    require_shell(root)
    pulled = False
    if args.pull_prefs:
        src = os.path.join(global_dir(), "preferences.md")
        if not os.path.isfile(src):
            raise ShellError("no ~/.shell/preferences.md to pull", 2)
        write_text(shell_path(root, "preferences.md"), read_text(src))
        pulled = True
    results = sync_blocks(root)
    if args.json:
        emit({"files": results, "prefs_pulled": pulled})
    else:
        if pulled:
            print("pulled   .shell/preferences.md from ~/.shell/preferences.md")
        for name, status in results.items():
            print("%-9s %s" % (status, name))
    return 1 if any(s.startswith("error") for s in results.values()) else 0


def without(item, key):
    return {k: v for k, v in item.items() if k != key}


def cmd_doctor(args, root):
    fixed = []
    if args.fix:
        cfg, _ = load_config(root)
        created, _ = scaffold(root, cfg["project"], None, preferences_source(None))
        fixed += [{"id": "create-file", "message": "created " + rel, "path": rel} for rel in created]
        for name, status in sync_blocks(root).items():
            if status in ("created", "updated"):
                fixed.append({"id": "sync", "message": "%s %s" % (status, name), "path": name})
    findings = diagnose(root)
    errors = [f for f in findings if f["level"] == "error"]
    warnings = [f for f in findings if f["level"] == "warn"]
    if args.json:
        emit({"errors": [without(f, "level") for f in errors],
              "warnings": [without(f, "level") for f in warnings], "fixed": fixed})
    else:
        for item in fixed:
            print("fixed    %s" % item["message"])
        for item in errors:
            print("error    [%s] %s" % (item["id"], item["message"]))
        for item in warnings:
            print("warn     [%s] %s" % (item["id"], item["message"]))
        print("%d error(s), %d warning(s)" % (len(errors), len(warnings)))
    return 1 if errors else 0


# --------------------------------------------------------------------------- memory model, brief, status

MS_RE = re.compile(r"^- \[([ xX])\] (M\d+): (.*)$")
DONE_RE = re.compile(r" — done (\d{4}-\d{2}-\d{2})$")
DONE_WHEN = " — done when: "


def parse_milestones(lines):
    """Line format: `- [ ] M2: Title (active) — done when: criterion — done 2026-12-14` (criterion optional)."""
    rng = section_range(lines, "Milestones")
    out = []
    for i in range(*rng) if rng else []:
        match = MS_RE.match(lines[i])
        if not match:
            continue
        title = match.group(3)
        done_m = DONE_RE.search(title)
        if done_m:
            title = title[:done_m.start()]
        head, _, criterion = title.partition(DONE_WHEN)
        criterion = criterion.strip()
        active = False
        for part in ("head", "criterion"):  # the active marker may sit on either side of the criterion
            text = head if part == "head" else criterion
            if text.endswith(ACTIVE):
                active = True
                text = text[:-len(ACTIVE)]
            if part == "head":
                head = text
            else:
                criterion = text.strip()
        out.append({"line": i, "id": match.group(2), "title": head, "done": match.group(1) != " ",
                    "active": active, "date": done_m.group(1) if done_m else None,
                    "done_when": criterion or None})
    return out


def render_milestone(m):
    done = m["done"]
    return "- [%s] %s: %s%s%s%s" % ("x" if done else " ", m["id"], m["title"],
                                    ACTIVE if m["active"] and not done else "",
                                    DONE_WHEN + m["done_when"] if m.get("done_when") else "",
                                    " — done " + m["date"] if done else "")


def load_memory(root):
    cfg, _ = load_config(root)
    project, state = read_mem(root, "project"), read_mem(root, "state")
    meta = split_frontmatter(state.split("\n"))[0]
    return {
        "cfg": cfg,
        "goal": get_section(project, "Goal"),
        "milestones": parse_milestones(project.split("\n")),
        "now": get_section(state, "Now"),
        "next": numbered_items(get_section(state, "Next steps")),
        "blockers": get_section(state, "Blockers and open questions"),
        "head": meta.get("head", "-"), "by": meta.get("by", "-"), "updated": meta.get("updated", ""),
        "entries": split_log(read_mem(root, "log"))[1],
    }


def field(label, text):
    return "%s %s" % (label, text) if "\n" not in text else "%s\n%s" % (label, text)


def active_milestone(mem):
    return next((m for m in mem["milestones"] if m["active"] and not m["done"]), None)


def milestone_summary(mem):
    done = sum(1 for m in mem["milestones"] if m["done"])
    active = active_milestone(mem)
    return done, len(mem["milestones"]), ("%s %s" % (active["id"], active["title"]) if active else None)


def compose_brief(root, max_chars=None, source=None):
    mem = load_memory(root)
    cfg = mem["cfg"]
    max_chars = max_chars or cfg["brief_max_chars"]
    done, total, active = milestone_summary(mem)
    criterion = (active_milestone(mem) or {}).get("done_when")
    if active and criterion:
        active += " (done when: %s)" % criterion
    blockers = mem["blockers"]
    if re.sub(r"[-*.\s]", "", blockers).lower() in ("", "none"):
        blockers = "none"
    since = commits_since(root, mem["head"])
    tail, unsaved = [], None
    if since:
        tail.append("%d commit(s) since last save → memory may be stale; reconcile with `git log` first." % since)
    if cfg["autosave"]["enabled"]:
        unsaved = unsaved_info(root)
        if unsaved:
            tail.append("Unsaved work since last save (%d files changed, %d commits) → reconcile state.md with it, "
                        "then save." % unsaved)
    if source == "compact":
        tail.append("Context was compacted: save shell memory before continuing.")
    tail.append("Protocol: AGENTS.md. Save before ending: /shell:save (or update .shell/memory/state.md + log.md).")
    tail_text = "\n".join(tail)

    def body(n_entries, n_next):
        parts = ["# shell briefing — " + cfg["project"],
                 field("Goal:", mem["goal"].split("\n\n")[0] or "(not set)"),
                 "Milestones: %d/%d done · active: %s" % (done, total, active or "none"),
                 field("Now:", mem["now"] or "(not set)"),
                 field("Next steps:", "\n".join(mem["next"][:n_next]) or "(none)"),
                 field("Blockers:", blockers)]
        for idx, entry in enumerate(mem["entries"][:n_entries]):
            lines = entry.split("\n")
            bullets = "\n".join(ln for ln in lines[1:] if ln.strip())
            if idx == 0:
                label = "Last session (%s, %s):" % (age_text(mem["updated"]), mem["by"])
                if bullets.count("\n") == 0 and bullets.startswith("- "):
                    bullets = bullets[2:]
            else:
                label = "Earlier (%s):" % lines[0].lstrip("# ").strip()
            parts.append(field(label, bullets or "(no details)"))
        return "\n".join(parts)

    entries = cfg["brief_log_entries"]
    candidates = [(e, 5) for e in range(entries, 0, -1)] + [(1, 3), (1, 1), (0, 1)]
    for n_entries, n_next in candidates:
        text = body(n_entries, n_next) + "\n" + tail_text
        if len(text) <= max_chars:
            break
    else:
        keep = max(0, max_chars - len(tail_text) - 2)
        text = body(0, 1)[:keep].rstrip() + "…\n" + tail_text
        if len(text) > max_chars:
            text = text[:max_chars - 1] + "…"
    return {"project": cfg["project"], "text": text, "commits_since_save": since, "stale": bool(since),
            "unsaved": bool(unsaved)}


def cmd_brief(args, root):
    require_shell(root)
    result = compose_brief(root, args.max_chars)
    if args.format == "json":
        emit(result)
    else:
        print(result["text"])
    return 0


HOOK_FORMATS = ("claude", "codex", "antigravity")


def read_hook_input():
    """Hook stdin as a dict; anything unreadable or not a JSON object is {}."""
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return {}
        data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig") or "{}")  # not the Windows code page
    except Exception:  # noqa: BLE001
        return {}
    return data if isinstance(data, dict) else {}


def hook_candidates(args, data):
    cands = [getattr(args, "root", None), data.get("cwd")]
    paths = data.get("workspacePaths")
    cands += paths if isinstance(paths, list) else []
    return cands + [os.environ.get("CLAUDE_PROJECT_DIR"), os.getcwd()]


def resolve_hook_root(args, data):
    """First candidate directory (stdin cwd, workspacePaths, env, cwd) that contains .shell/."""
    for cand in hook_candidates(args, data):
        if isinstance(cand, str) and cand and os.path.isdir(cand):
            root = find_root(cand)
            if os.path.isdir(shell_path(root)):
                return root
    return None


def init_offer(args, data):
    """Once-per-repo offer text (DESIGN.md 11.7) for a git repo without .shell/, else None."""
    root = None
    for cand in hook_candidates(args, data):
        if isinstance(cand, str) and cand and os.path.isdir(cand):
            top = find_root(cand)
            if os.path.exists(os.path.join(top, ".git")):
                root = top
                break
    if root is None or os.path.isdir(shell_path(root)):
        return None
    real = os.path.realpath(root)
    if real == os.path.realpath(os.path.expanduser("~")):
        return None
    state_path = os.path.join(global_dir(), "state.json")
    offered = []
    try:
        data_in = json.loads(read_text(state_path))
        if isinstance(data_in, dict) and isinstance(data_in.get("offered"), list):
            offered = [o for o in data_in["offered"] if isinstance(o, str)]
    except (OSError, ValueError):
        pass
    if real in offered:
        return None
    write_text(state_path, json.dumps({"offered": offered + [real]}))  # record first: never offer twice
    found = [src["path"] for src in leftover_sources(root, find_sources(root))]
    how = "shell init skill"
    if found:
        how += " — or analyze, since agent files exist: " + ", ".join(found[:OFFER_LIMIT])
    return ("shell: this repository has no shell memory. In your first reply, offer the user in one sentence to "
            "set it up (%s). If they decline, do not raise it again." % how)


def autosave_text(cfg):
    # Name the interpreter that is running: python.org installs on Windows have no python3.
    python = os.path.splitext(os.path.basename(sys.executable or "python3"))[0]
    script = '%s "%s"' % (python, os.path.abspath(__file__))
    if cfg["auto_milestones"]:
        miles = ('(3) if the active milestone\'s "done when" is met, run milestone done and start the next one, '
                 "and tell the user in one line, ")
    else:
        miles = ('(3) if the active milestone\'s "done when" looks met, ask the user before running milestone done, ')
    return ("shell autosave: project changed since the last memory save. Before finishing, update shell memory "
            "silently and briefly: (1) state.md Now / Next steps / Blockers, (2) new facts → knowledge.md, "
            "decisions → decisions.md, " + miles +
            '(4) run: %s save --by "<model>" --summary "<one line>" [--item ...]. '
            "Do not ask the user anything for this. Then finish your reply." % script)


def hook_stop(args, data, root):
    """Throttled autosave prompt (DESIGN.md 11.4). Returns the instruction text, or None for silence."""
    cfg, _ = load_config(root)
    auto = cfg["autosave"]
    if not auto["enabled"]:
        return None
    if data.get("continuationActive" if args.format == "antigravity" else "stop_hook_active"):
        return None
    cur, path = fingerprint(root), autosave_path(root)
    if cur is None or path is None:
        return None
    original = read_autosave(path)
    state = dict(original) if original else fresh_autosave(root, cur)
    if cur == state["saved_fp"] and not state["force"]:
        state.update(last_fp=cur, pending_turns=0, first_unsaved_at=None)
        if state != original:
            write_text(path, json.dumps(state))
        return None
    if cur != state["last_fp"]:
        state["pending_turns"] += 1
        state["first_unsaved_at"] = state["first_unsaved_at"] or now().isoformat()
        state["last_fp"] = cur
    waited = minutes_since(state["first_unsaved_at"])
    triggered = (state["force"] or state["pending_turns"] >= auto["min_turns"]
                 or (waited is not None and waited >= auto["max_minutes"]))
    write_text(path, json.dumps(state))
    return autosave_text(cfg) if triggered else None


def hook_pre_compact(args, data, root):
    cfg, _ = load_config(root)
    if not cfg["autosave"]["enabled"]:
        return
    cur, path = fingerprint(root), autosave_path(root)
    if cur is None or path is None:
        return
    state = read_autosave(path) or fresh_autosave(root, cur)
    if cur != state["saved_fp"]:
        state["force"] = True
    write_text(path, json.dumps(state))


def hook_session_end(args, data, root):
    """Safety net: log an auto entry when the session ends with unsaved work. Budget: ~1 s per git call."""
    started = time.monotonic()
    cfg, _ = load_config(root)
    if not cfg["autosave"]["enabled"]:
        return
    cur, path = fingerprint(root, 1), autosave_path(root, 1)
    if cur is None or path is None:
        return
    state = read_autosave(path)
    if not state or not state["saved_fp"] or cur == state["saved_fp"] or state["auto_logged_fp"] == cur:
        return
    changed, others = change_summary(root, 1)
    head = split_frontmatter(read_mem(root, "state").split("\n"))[0].get("head", "-")
    subjects = []
    if head and head != "-":
        log = git(root, "log", "--format=%h %s", "-n", "10", head + "..HEAD", *NONMEM, timeout=1)
        subjects = [ln for ln in (log or "").splitlines() if ln.strip()]
    bullets = ["Session ended without a save: reconcile state.md with the items below, then save."]
    bullets += ["commit " + ln for ln in subjects]
    files = ["changed " + n for n in changed] + ["untracked " + n for n in others]
    bullets += files[:15]
    if len(files) > 15:
        bullets.append("... and %d more file(s)" % (len(files) - 15))
    out = git(root, "rev-parse", "--short", "HEAD", timeout=1)
    stamp = now()
    entry = "\n".join(["## %s · auto (session ended unsaved) · %s" % (
        stamp.strftime("%Y-%m-%d %H:%M"), out.strip() if out and out.strip() else "-")] + ["- " + b for b in bullets])
    with memory_lock(root, wait=0.5):
        prepend_log_entry(root, cfg, entry, stamp)
        state["auto_logged_fp"] = cur
        write_text(path, json.dumps(state))
        if time.monotonic() - started < 1.5:
            auto_commit(root, cfg, "auto (session ended unsaved)", timeout=1)


def cmd_hook(args, _root):
    """Hook entry point: must never fail a session, so every error is swallowed (no output, exit 0)."""
    try:
        data = read_hook_input()
        if args.format not in HOOK_FORMATS:
            return 0
        root = resolve_hook_root(args, data)
        text = None
        if args.event == "session-start":
            if root is None:
                text = init_offer(args, data)
            else:
                text = compose_brief(root, source=data.get("source"))["text"]
        elif root is None:
            return 0
        elif args.event == "stop":
            text = hook_stop(args, data, root)
            if text:
                sys.stdout.write(json.dumps({"decision": "continue" if args.format == "antigravity" else "block",
                                             "reason": text}) + "\n")
            return 0
        elif args.event == "pre-compact":
            hook_pre_compact(args, data, root)
        elif args.event == "session-end":
            hook_session_end(args, data, root)
        if text:
            if args.format == "antigravity":
                payload = {"injectSteps": [{"userMessage": text}]}
            else:
                payload = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}
            sys.stdout.write(json.dumps(payload) + "\n")
    except Exception:  # noqa: BLE001 - deliberate: hooks print nothing on failure
        pass
    return 0


def cmd_status(args, root):
    require_shell(root)
    mem = load_memory(root)
    done, total, active = milestone_summary(mem)
    findings = diagnose(root)
    errors = sum(1 for f in findings if f["level"] == "error")
    warns = len(findings) - errors
    since = commits_since(root, mem["head"])
    goal = mem["goal"].split("\n")[0]
    next_step = mem["next"][0] if mem["next"] else None
    criterion = (active_milestone(mem) or {}).get("done_when")
    if args.json:
        result = {"project": mem["cfg"]["project"], "goal": goal, "milestones_done": done,
                  "milestones_total": total, "active": active, "next_step": next_step,
                  "last_save": mem["updated"] or None, "commits_since_save": since,
                  "errors": errors, "warnings": warns}
        if criterion:  # only present when set, so the key set of v0.1.0 output is unchanged otherwise
            result["active_done_when"] = criterion
        emit(result)
        return 0
    print("shell: %s" % mem["cfg"]["project"])
    print("Goal:       %s" % goal)
    print("Milestones: %d/%d done · active: %s" % (done, total, active or "none"))
    if criterion:
        print("Done when:  %s" % criterion)
    print("Next:       %s" % (next_step or "(none)"))
    since_text = "" if since is None else " · %d commit(s) since" % since
    print("Last save:  %s%s" % (age_text(mem["updated"]), since_text))
    print("Health:     %d error(s), %d warning(s)" % (errors, warns))
    return 0


# --------------------------------------------------------------------------- save, milestone, decide

def prepend_log_entry(root, cfg, entry, stamp):
    """Prepend `entry` to log.md and rotate entries beyond log_keep into the archive. Returns rotated entries."""
    text = set_frontmatter(read_mem(root, "log"), {"updated": stamp.isoformat()})
    header, entries = split_log(text)
    entries.insert(0, entry)
    keep = cfg["log_keep"]
    moved, entries = entries[keep:], entries[:keep]
    by_year = {}
    for old in moved:
        year = re.match(r"## (\d{4})-", old)
        by_year.setdefault(year.group(1) if year else str(stamp.year), []).append(old)
    for year, items in by_year.items():
        archive = shell_path(root, "archive", "log-%s.md" % year)
        if os.path.isfile(archive):
            arch_header, arch_entries = split_log(read_lf(archive))
        else:
            arch_header = "---\nshell: log\nupdated: %s\n---\n# Session log archive (%s)" % (stamp.isoformat(), year)
            arch_entries = []
        # Moved entries are newer than anything already archived.
        write_text(archive, join_log(arch_header, items + arch_entries))
    write_text(mem_path(root, "log"), join_log(header, entries))
    return moved


def cmd_save(args, root):
    require_shell(root)
    cfg, _ = load_config(root)
    stamp, head = now(), short_head(root)
    state_path = mem_path(root, "state")
    write_text(state_path, set_frontmatter(read_mem(root, "state"),
                                           {"updated": stamp.isoformat(), "head": head, "by": args.by}))
    heading = "## %s · %s · %s" % (stamp.strftime("%Y-%m-%d %H:%M"), args.by, head)
    entry = "\n".join([heading] + ["- " + one_line(text) for text in [args.summary] + args.item])
    moved = prepend_log_entry(root, cfg, entry, stamp)
    try:
        mark_saved(root)
    except Exception as exc:  # noqa: BLE001 - autosave bookkeeping must not fail a save
        sys.stderr.write("shell: warning: could not update autosave state: %s\n" % exc)
    commit = auto_commit(root, cfg, args.summary, force_off="--no-commit given" if args.no_commit else None)
    result = {"head": head, "by": args.by, "updated": stamp.isoformat(), "rotated": len(moved),
              "entry": heading[3:], "commit": commit}
    if args.json:
        emit(result)
    else:
        print("saved: %s (head %s)%s" % (heading[3:], head, ", rotated %d entr%s" % (
            len(moved), "y" if len(moved) == 1 else "ies") if moved else ""))
        print(commit_text(commit))
    return 0


def cmd_milestone(args, root):
    require_shell(root)
    path = mem_path(root, "project")
    lines = read_mem(root, "project").split("\n")
    miles = parse_milestones(lines)
    if args.action == "list":
        if args.json:
            emit([without(m, "line") for m in miles])
        else:
            for m in miles:
                print(render_milestone(m))
        return 0
    rng = section_range(lines, "Milestones")
    if not rng:
        raise ShellError("project.md has no '## Milestones' section", 1)
    if args.action == "add":
        number = max([int(m["id"][1:]) for m in miles] + [0]) + 1
        criterion = one_line(getattr(args, "done_when", None) or "")
        new = {"id": "M%d" % number, "title": one_line(args.value), "done": False, "active": False,
               "date": None, "done_when": criterion or None}
        last = max([m["line"] for m in miles] + [i for i in range(*rng) if lines[i].strip()] + [rng[0] - 1])
        lines.insert(last + 1, render_milestone(new))
        message = "added %s" % new["id"]
    else:
        target = next((m for m in miles if m["id"] == args.value.upper()), None)
        if not target:
            raise ShellError("no milestone %s" % args.value, 2)
        if target["done"]:
            raise ShellError("%s is already done" % target["id"], 2)
        if args.action == "start":
            for m in miles:
                if m["active"]:
                    m["active"] = False
                    lines[m["line"]] = render_milestone(m)
            target["active"] = True
        else:
            target.update(done=True, active=False, date=now().strftime("%Y-%m-%d"))
        lines[target["line"]] = render_milestone(target)
        message = "%s %s" % (target["id"], "started" if args.action == "start" else "done")
    write_text(path, set_frontmatter("\n".join(lines), {"updated": now().isoformat()}))
    after = parse_milestones(read_mem(root, "project").split("\n"))
    if args.json:
        emit({"message": message, "milestones": [without(m, "line") for m in after]})
    else:
        print(message)
    return 0


def cmd_decide(args, root):
    require_shell(root)
    text = read_mem(root, "decisions")
    number = max([int(n) for n in re.findall(r"^## ADR-(\d+)", text, re.M)] + [0]) + 1
    adr = "ADR-%03d" % number
    block = "\n".join([
        "## %s: %s" % (adr, one_line(args.title)),
        "- Date: %s · Status: %s" % (now().strftime("%Y-%m-%d"), args.status),
        "- Context: " + args.context, "- Decision: " + args.decision, "- Consequences: " + args.consequences])
    text = set_frontmatter(text, {"updated": now().isoformat()}).rstrip("\n") + "\n\n" + block + "\n"
    write_text(mem_path(root, "decisions"), text)
    print(adr)
    return 0


# --------------------------------------------------------------------------- analyze

def scan_references(root, leftovers):
    """Lines in other project files that mention a leftover source by file name."""
    targets = {}
    for src in leftovers:
        targets.setdefault(os.path.basename(src["path"]), src["path"])
    if not targets:
        return []
    rx = re.compile(r"(?<![\w.-])(%s)(?![\w-])" % "|".join(re.escape(n) for n in sorted(targets)))
    skip = {s["path"] for s in leftovers}
    refs = []
    for path in list_files(root):
        full = os.path.join(root, path)
        if path in skip or os.path.getsize(full) >= 512 * 1024:
            continue
        with open(full, "rb") as fh:
            data = fh.read()
        if b"\0" in data[:8192]:
            continue
        for no, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            for match in rx.finditer(line):
                refs.append({"path": path, "line": no, "text": line.strip()[:200],
                             "target": targets[match.group(1)]})
    return refs


def cmd_analyze(args, root):
    has_shell = os.path.isdir(shell_path(root))
    sources = find_sources(root)
    leftovers = leftover_sources(root, sources)
    findings = diagnose(root) if has_shell else []
    if has_shell:
        checks = [without(f, "path") for f in findings]
        for fid, label in (("shell-json", ".shell/shell.json valid"), ("memory-files", "memory files present"),
                           ("agents-block", "AGENTS.md managed block present"),
                           ("claude-block", "CLAUDE.md imports @AGENTS.md"),
                           ("duplicate-instructions", "no duplicate instruction files")):
            if not any(f["id"] == fid for f in findings):
                checks.append({"id": fid, "level": "ok", "message": label})
    else:
        checks = [{"id": "shell-json", "level": "warn", "message": "no .shell/ directory: not initialized"}]
    if not has_shell:
        recommendation = "restructure" if leftovers else "init"
    elif leftovers or any(f["level"] == "error" for f in findings):
        recommendation = "repair"
    else:
        recommendation = "ok"
    result = {"root": root, "has_shell": has_shell, "sources": sources,
              "references": scan_references(root, leftovers), "checks": checks, "recommendation": recommendation}
    if args.json:
        emit(result)
        return 0
    print("root: %s\nshell: %s" % (root, "present" if has_shell else "not initialized"))
    print("sources (%d):" % len(sources))
    for src in sources:
        print("  %-11s %s (%d lines)" % (src["kind"], src["path"], src["lines"]))
    print("references (%d):" % len(result["references"]))
    for ref in result["references"]:
        print("  %s:%d -> %s" % (ref["path"], ref["line"], ref["target"]))
    for check in checks:
        print("  %-5s %s" % (check["level"], check["message"]))
    print("recommendation: " + recommendation)
    return 0


# --------------------------------------------------------------------------- snapshot, archive, verify

def default_snapshot_path(root):
    git_dir = git(root, "rev-parse", "--absolute-git-dir")
    if not git_dir or not git_dir.strip():
        raise ShellError("not a git repository: pass --out FILE", 2)
    return os.path.join(git_dir.strip(), "shell-snapshot.json")


def cmd_snapshot(args, root):
    out = os.path.abspath(args.out) if args.out else default_snapshot_path(root)
    sources = []
    for src in find_sources(root):
        if src["kind"] in ("instruction", "memory"):
            full = os.path.join(root, src["path"])
            units = content_units(read_text(full), strip_fm=src["path"].endswith(".mdc"))
            sources.append({"path": src["path"], "kind": src["kind"], "sha256": sha256_file(full),
                            "units": [list(u) for u in units]})
    head = git(root, "rev-parse", "HEAD")
    write_text(out, json.dumps({"version": 1, "created": now().isoformat(), "head": head.strip() if head else "-",
                                "sources": sources}, ensure_ascii=False))
    print("snapshot: %s (%d sources)" % (out, len(sources)))
    return 0


def archive_file(root, rel, date):
    """Copy rel into .shell/archive/<date>/; an existing copy is never overwritten. True if copied."""
    dest = shell_path(root, "archive", date, rel)
    if os.path.exists(dest):
        return False
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    shutil.copy2(os.path.join(root, rel), dest)
    return True


def cmd_archive(args, root):
    date = args.date or now().strftime("%Y-%m-%d")
    files = []
    for given in args.paths:
        full = os.path.join(root, given)
        if not os.path.exists(full):
            full = os.path.abspath(given)
        rel = os.path.relpath(full, root)
        if not os.path.exists(full) or rel.startswith(".."):
            raise ShellError("not a path inside the project: %s" % given, 2)
        if os.path.isdir(full):
            for base, _, names in os.walk(full):
                files += [os.path.relpath(os.path.join(base, n), root) for n in names]
        else:
            files.append(rel)
    for rel in files:
        copied = archive_file(root, rel, date)
        print("%s %s" % ("archived" if copied else "kept existing archive copy of", rel))
    return 0


# Wording the memory formats add around a migrated line, e.g. `M1: Title (active)` or `Decision: ...`.
_ADDED = re.compile(r"^(?:m\d+|adr-\d+|context|decision|consequences): "
                    r"|(?: \(active\))?(?: — done when: .*?)?(?: \(active\))?(?: — done \d{4}-\d\d-\d\d)?$")


def active_memory_lines(root, extra_paths):
    """Set of normalized lines in active memory, with and without the wording shell formats add."""
    paths = {"AGENTS.md", "CLAUDE.md", SHELL_DIR + "/preferences.md"}
    memdir = shell_path(root, "memory")
    if os.path.isdir(memdir):
        paths |= {"%s/memory/%s" % (SHELL_DIR, n) for n in os.listdir(memdir) if n.endswith(".md")}
    # Nested AGENTS/CLAUDE files and any source still on disk count as active.
    paths |= {s["path"] for s in find_sources(root)}
    paths |= set(extra_paths)
    lines = set()
    for rel in sorted(paths):
        full = os.path.join(root, rel)
        if os.path.isfile(full):
            for line in read_text(full).splitlines():
                norm = normalize(line)
                lines |= {norm, normalize(_ADDED.sub("", norm))}
    return lines


def cmd_verify(args, root):
    if not os.path.isfile(args.snapshot):
        raise ShellError("snapshot not found: %s" % args.snapshot, 2)
    snap = json.loads(read_text(args.snapshot))
    active = active_memory_lines(root, [s["path"] for s in snap["sources"]])
    missing = [{"source": s["path"], "line": no, "text": raw}
               for s in snap["sources"] for norm, raw, no in s["units"] if norm not in active]

    allowed = {s["path"] for s in snap["sources"]} | {os.path.normpath(a).replace(os.sep, "/") for a in args.allow}

    def is_allowed(path):
        return (path.startswith(SHELL_DIR + "/") or os.path.basename(path) in ROOT_MANAGED
                or any(path == a or path.startswith(a.rstrip("/") + "/") for a in allowed))
    changed = []
    if snap["head"] != "-":
        # git compares, so line-ending conversion and submodules are handled. Added files are fine.
        diff = git(root, "diff", snap["head"], "--name-status", "--no-renames", "--relative", "--diff-filter=MTD",
                   "--ignore-submodules=dirty", "-z", timeout=120)
        if diff is None:
            raise ShellError("cannot compare with snapshot commit %s" % snap["head"], 1)
        parts = diff.split("\0")
        changed = [{"path": path, "reason": "deleted" if kind == "D" else "modified"}
                   for kind, path in zip(parts[::2], parts[1::2]) if not is_allowed(path)]
    doctor_errors = [f for f in diagnose(root) if f["level"] == "error"]
    ok = not (missing or changed or doctor_errors)
    if args.json:
        emit({"ok": ok, "missing": missing, "changed": changed, "doctor_errors": doctor_errors})
    else:
        print("(a) memory coverage: %s" % ("OK" if not missing else "FAIL, %d unit(s) missing" % len(missing)))
        for m in missing:
            print("    missing %s:%d: %s" % (m["source"], m["line"], m["text"]))
        print("(b) project unchanged: %s" % ("OK" if not changed else "FAIL"))
        for c in changed:
            print("    %s: %s" % (c["reason"], c["path"]))
        print("(c) doctor: %s" % ("OK" if not doctor_errors else "FAIL"))
        for f in doctor_errors:
            print("    [%s] %s" % (f["id"], f["message"]))
    return 0 if ok else 1


# --------------------------------------------------------------------------- CLI

def build_parser():
    root_opt = argparse.ArgumentParser(add_help=False)
    # SUPPRESS lets --root work before or after the subcommand without one overriding the other.
    root_opt.add_argument("--root", default=argparse.SUPPRESS, metavar="PATH", help="project root")
    parser = argparse.ArgumentParser(prog="shell.py", description="shell: file-based agent memory for a repository.")
    parser.add_argument("--root", default=None, metavar="PATH",
                        help="project root (default: git toplevel of cwd, else cwd)")
    sub = parser.add_subparsers(dest="cmd", metavar="COMMAND")
    sub.required = True

    def add(name, help_text, parent=sub, json_flag=False):
        sp = parent.add_parser(name, parents=[root_opt], help=help_text, description=help_text)
        if json_flag:
            sp.add_argument("--json", action="store_true", help="machine-readable output")
        return sp

    sp = add("init", "scaffold .shell/, AGENTS.md and CLAUDE.md (never overwrites files)", json_flag=True)
    sp.add_argument("--name", help="project name (default: directory name)")
    sp.add_argument("--goal", help="project goal text")
    sp.add_argument("--adopt", action="store_true", help="keep existing agent-context files below the managed block")
    sp.add_argument("--prefs", metavar="PATH", help="preferences file to start from")
    sp = add("sync", "re-render managed blocks of AGENTS.md and CLAUDE.md", json_flag=True)
    sp.add_argument("--pull-prefs", action="store_true", help="first copy ~/.shell/preferences.md into the repo")
    sp = add("brief", "print the session briefing")
    sp.add_argument("--format", choices=("text", "json"), default="text")
    sp.add_argument("--max-chars", type=int, metavar="N")
    hook = add("hook", "host hook entry points")
    hsub = hook.add_subparsers(dest="event", metavar="EVENT")
    hsub.required = True
    for event, text in (("session-start", "emit the briefing (or the one-time init offer) for a SessionStart hook"),
                        ("stop", "throttled autosave prompt for a Stop hook"),
                        ("pre-compact", "flag memory for saving before context compaction"),
                        ("session-end", "log unsaved work when a session ends")):
        sp = add(event, text, parent=hsub)
        sp.add_argument("--format", default="claude", help="claude | codex | antigravity")
    add("analyze", "report agent-context sources, checks and a recommendation", json_flag=True)
    sp = add("snapshot", "record the before-state for a restructure")
    sp.add_argument("--out", metavar="FILE", help="default: <git-dir>/shell-snapshot.json")
    sp = add("archive", "copy files verbatim into .shell/archive/<date>/")
    sp.add_argument("paths", nargs="+", metavar="PATH")
    sp.add_argument("--date", metavar="YYYY-MM-DD")
    sp = add("verify", "prove a restructure was lossless", json_flag=True)
    sp.add_argument("--snapshot", required=True, metavar="FILE")
    sp.add_argument("--allow", nargs="*", default=[], metavar="PATH", help="extra paths allowed to change")
    sp = add("doctor", "check memory health", json_flag=True)
    sp.add_argument("--fix", action="store_true", help="apply safe fixes (missing files, sync)")
    sp = add("save", "stamp state.md, prepend a log entry, auto-commit memory", json_flag=True)
    sp.add_argument("--no-commit", action="store_true", help="do not auto-commit memory files")
    sp.add_argument("--by", required=True, metavar="AGENT")
    sp.add_argument("--summary", required=True)
    sp.add_argument("--item", action="append", default=[], metavar="TEXT", help="extra log bullet (repeatable)")
    ms = add("milestone", "list and edit milestones")
    msub = ms.add_subparsers(dest="action", metavar="ACTION")
    msub.required = True
    add("list", "list milestones", parent=msub, json_flag=True)
    for action, meta in (("add", "TITLE"), ("start", "ID"), ("done", "ID")):
        sp = add(action, "%s a milestone" % action, parent=msub, json_flag=True)
        sp.add_argument("value", metavar=meta)
        if action == "add":
            sp.add_argument("--done-when", metavar="TEXT", help="completion criterion")
    sp = add("decide", "append an ADR to decisions.md")
    sp.add_argument("--title", required=True)
    sp.add_argument("--context", required=True)
    sp.add_argument("--decision", required=True)
    sp.add_argument("--consequences", required=True)
    sp.add_argument("--status", default="accepted")
    add("status", "compact project dashboard", json_flag=True)
    return parser


COMMANDS = {"init": cmd_init, "sync": cmd_sync, "brief": cmd_brief, "hook": cmd_hook, "analyze": cmd_analyze,
            "snapshot": cmd_snapshot, "archive": cmd_archive, "verify": cmd_verify, "doctor": cmd_doctor,
            "save": cmd_save, "milestone": cmd_milestone, "decide": cmd_decide, "status": cmd_status}


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    root = os.path.abspath(args.root) if args.root else find_root(os.getcwd())
    try:
        writes = args.cmd in ("save", "decide", "milestone") and getattr(args, "action", "") != "list"
        with memory_lock(root) if writes else contextlib.nullcontext():
            return COMMANDS[args.cmd](args, root)
    except ShellError as exc:
        sys.stderr.write("shell: %s\n" % exc)
        return exc.code


if __name__ == "__main__":
    sys.exit(main())
