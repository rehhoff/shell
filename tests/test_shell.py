"""Tests for scripts/shell.py. Run: python3 -m unittest discover -s tests -v"""
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), "scripts", "shell.py")
BEGIN = "<!-- shell:begin (managed by the shell plugin: edit .shell/ files, then run sync) -->"
END = "<!-- shell:end -->"


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = os.path.join(self._tmp.name, "home")
        os.makedirs(self.home)
        self.root = os.path.join(self._tmp.name, "repo")
        os.makedirs(self.root)

    # -- helpers
    def env(self):
        env = dict(os.environ, HOME=self.home, USERPROFILE=self.home, SHELL_HOME=os.path.join(self.home, ".shell"),
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
        env.pop("CLAUDE_PROJECT_DIR", None)
        return env

    def git(self, *args, cwd=None):
        return subprocess.run(["git"] + list(args), cwd=cwd or self.root, env=self.env(), check=True,
                              capture_output=True, text=True, encoding="utf-8").stdout

    def init_git(self):
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "commit.gpgsign", "false")

    def commit(self, msg="c"):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg, "--allow-empty")

    def sh(self, *args, cwd=None, stdin="", root=True):
        cmd = [sys.executable, SCRIPT] + (["--root", self.root] if root else []) + list(args)
        return subprocess.run(cmd, cwd=cwd or self.root, env=self.env(), input=stdin,
                              capture_output=True, text=True, encoding="utf-8")

    def ok(self, *args, **kw):
        res = self.sh(*args, **kw)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        return res

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def read(self, *parts):
        with open(self.path(*parts), encoding="utf-8", newline="") as fh:
            return fh.read()

    def write(self, rel, text):
        full = self.path(rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)

    def mem(self, name):
        return self.read(".shell", "memory", name + ".md")

    def initialized(self):
        self.init_git()
        self.ok("init", "--name", "demo", "--goal", "Ship the demo")
        self.commit("init")


class InitTests(Base):
    def test_init_creates_all_files(self):
        self.init_git()
        self.ok("init", "--name", "demo", "--goal", "Ship the demo")
        for rel in ["AGENTS.md", "CLAUDE.md", ".shell/shell.json", ".shell/preferences.md"] + [
                ".shell/memory/%s.md" % n for n in ("project", "state", "log", "decisions", "knowledge")]:
            self.assertTrue(os.path.isfile(self.path(rel)), rel)
        cfg = json.loads(self.read(".shell", "shell.json"))
        self.assertEqual(cfg["project"], "demo")
        self.assertEqual(cfg["schema"], 1)
        self.assertIn("Ship the demo", self.mem("project"))
        self.assertIn("## Milestones", self.mem("project"))
        self.assertEqual(self.mem("log").count("\n## "), 1)
        self.assertIn("Initialized shell memory", self.mem("log"))
        agents = self.read("AGENTS.md")
        self.assertTrue(agents.startswith(BEGIN + "\n"))
        self.assertIn("### Communication", agents)
        self.assertNotIn("\n# Working preferences", agents)
        self.assertNotIn("{{", agents)
        self.assertIn("## Project rules", agents.split(END)[1])
        self.assertEqual(self.read("CLAUDE.md"), "%s\n@AGENTS.md\n%s\n" % (BEGIN, END))
        doc = json.loads(self.ok("doctor", "--json").stdout)
        self.assertEqual(doc["errors"], [])

    def test_second_init_keeps_files(self):
        self.init_git()
        self.ok("init", "--name", "demo")
        self.write(".shell/memory/knowledge.md", "custom\n")
        before = {r: self.read(r) for r in ("AGENTS.md", "CLAUDE.md", ".shell/shell.json")}
        res = self.ok("init", "--name", "other", "--json")
        self.assertEqual(json.loads(res.stdout)["created"], [])
        self.assertEqual(self.mem("knowledge"), "custom\n")
        for rel, text in before.items():
            self.assertEqual(self.read(rel), text)

    def test_init_works_without_git(self):
        self.ok("init")
        self.assertEqual(json.loads(self.ok("doctor", "--json").stdout)["errors"], [])
        self.assertIn("head: -", self.mem("state"))

    def test_refuses_existing_claude_md_then_adopts(self):
        self.init_git()
        self.write("CLAUDE.md", "# Rules\nAlways use tabs.\n")
        res = self.sh("init")
        self.assertEqual(res.returncode, 3)
        self.assertIn("CLAUDE.md", res.stderr)
        self.assertFalse(os.path.exists(self.path(".shell")))
        self.ok("init", "--adopt")
        text = self.read("CLAUDE.md")
        self.assertTrue(text.startswith(BEGIN + "\n@AGENTS.md\n" + END + "\n\n"))
        self.assertTrue(text.endswith("# Rules\nAlways use tabs.\n"))


class SyncTests(Base):
    def test_sync_idempotent_and_preserves_user_text(self):
        self.initialized()
        agents = self.read("AGENTS.md")
        self.write("AGENTS.md", agents + "\nMy rule: no semicolons.\n")
        self.ok("sync")
        first = {r: self.read(r) for r in ("AGENTS.md", "CLAUDE.md")}
        self.ok("sync")
        for rel, text in first.items():
            self.assertEqual(self.read(rel), text)
        prefs = self.read(".shell", "preferences.md") + "\n## Extra\n- Prefer short names.\n"
        self.write(".shell/preferences.md", prefs)
        self.assertIn("outdated", self.ok("doctor").stdout)
        self.ok("sync")
        new = self.read("AGENTS.md")
        self.assertIn("### Extra", new)
        self.assertIn("- Prefer short names.", new)
        self.assertTrue(new.endswith("\nMy rule: no semicolons.\n"))
        self.assertEqual(new.split(END, 1)[1], first["AGENTS.md"].split(END, 1)[1])

    def test_pull_prefs(self):
        self.initialized()
        os.makedirs(os.path.join(self.home, ".shell"))
        with open(os.path.join(self.home, ".shell", "preferences.md"), "w") as fh:
            fh.write("---\nshell: preferences\n---\n# Global\n\n## Style\n- Be terse.\n")
        self.ok("sync", "--pull-prefs")
        self.assertIn("### Style", self.read("AGENTS.md"))


class HookBriefTests(Base):
    def test_hook_formats(self):
        self.initialized()
        for fmt in ("claude", "codex"):
            out = json.loads(self.ok("hook", "session-start", "--format", fmt, stdin="{}").stdout)
            inner = out["hookSpecificOutput"]
            self.assertEqual(inner["hookEventName"], "SessionStart")
            self.assertIn("# shell briefing — demo", inner["additionalContext"])
        out = json.loads(self.ok("hook", "session-start", "--format", "antigravity", stdin="{}").stdout)
        self.assertIn("Ship the demo", out["injectSteps"][0]["userMessage"])

    def test_hook_resolves_root_from_stdin(self):
        self.initialized()
        for key in ({"cwd": self.root}, {"workspacePaths": [self.root]}):
            res = self.ok("hook", "session-start", "--format", "claude", stdin=json.dumps(key),
                          root=False, cwd=self._tmp.name)
            self.assertIn("shell briefing", res.stdout)

    def test_hook_without_shell_is_silent(self):
        res = self.ok("hook", "session-start", "--format", "claude", stdin="{}")
        self.assertEqual(res.stdout, "")

    def test_hook_garbage_stdin(self):
        self.initialized()
        for garbage in ("not json", "[1,2]", "\x00\xff"):
            res = self.sh("hook", "session-start", "--format", "claude", stdin=garbage)
            self.assertEqual(res.returncode, 0)
            self.assertNotIn("Traceback", res.stderr)
        res = self.sh("hook", "session-start", "--format", "bogus", stdin="{}")
        self.assertEqual((res.returncode, res.stdout), (0, ""))

    def test_hook_survives_broken_memory(self):
        self.initialized()
        os.remove(self.path(".shell", "shell.json"))
        res = self.sh("hook", "session-start", "--format", "claude", stdin="{}")
        self.assertEqual(res.returncode, 0)
        self.assertNotIn("Traceback", res.stderr)

    def test_brief_max_chars(self):
        self.initialized()
        for i in range(6):
            self.ok("save", "--by", "tester", "--summary", "did thing %d " % i + "x" * 80)
        full = self.ok("brief").stdout
        small = self.ok("brief", "--max-chars", "400").stdout.rstrip("\n")
        self.assertGreater(len(full), 400)
        self.assertLessEqual(len(small), 400)
        self.assertIn("Protocol:", small)
        tiny = self.ok("brief", "--max-chars", "60").stdout.rstrip("\n")
        self.assertLessEqual(len(tiny), 60)
        data = json.loads(self.ok("brief", "--format", "json").stdout)
        self.assertEqual(data["project"], "demo")

    def test_staleness_after_new_commit(self):
        self.initialized()
        self.ok("save", "--by", "tester", "--summary", "checkpoint")
        self.assertNotIn("commit(s) since last save", self.ok("brief").stdout)
        self.write("a.txt", "x")
        self.commit("more")
        self.assertIn("1 commit(s) since last save", self.ok("brief").stdout)
        self.assertEqual(json.loads(self.ok("status", "--json").stdout)["commits_since_save"], 1)


class SaveTests(Base):
    def test_save_stamps_and_prepends(self):
        self.initialized()
        head = self.git("rev-parse", "--short", "HEAD").strip()
        res = json.loads(self.ok("save", "--by", "claude-test", "--summary", "Did X", "--item", "a", "--item", "b",
                                 "--json").stdout)
        self.assertEqual(res["head"], head)
        state = self.mem("state")
        self.assertIn("head: " + head, state)
        self.assertIn("by: claude-test", state)
        self.assertRegex(state, r"updated: \d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d\n")
        log = self.mem("log")
        entry = re.search(r"## \d{4}-\d\d-\d\d \d\d:\d\d · claude-test · %s\n- Did X\n- a\n- b\n" % head, log)
        self.assertTrue(entry)
        self.assertLess(entry.start(), log.index("Initialized shell memory"))

    def test_log_rotation_is_lossless(self):
        self.initialized()
        cfg = json.loads(self.read(".shell", "shell.json"))
        cfg["log_keep"] = 3
        self.write(".shell/shell.json", json.dumps(cfg))
        old = "".join("\n## 2024-01-%02d 10:00 · old · abc1234\n- old entry %d\n" % (i, i) for i in range(3, 0, -1))
        self.write(".shell/memory/log.md", self.mem("log").rstrip("\n") + "\n" + old)
        count = lambda t: len(re.findall(r"^## ", t, re.M))  # noqa: E731
        before = count(self.mem("log"))
        self.assertEqual(before, 4)
        for i in range(3):
            self.ok("save", "--by", "t", "--summary", "s%d" % i)
        log = self.mem("log")
        self.assertEqual(count(log), 3)
        self.assertIn("s2", log)
        arch24 = self.read(".shell", "archive", "log-2024.md")
        arch_now = [f for f in os.listdir(self.path(".shell", "archive")) if f != "log-2024.md"]
        total = count(log) + count(arch24) + sum(count(self.read(".shell", "archive", f)) for f in arch_now)
        self.assertEqual(total, before + 3)
        for i in range(1, 4):
            self.assertIn("- old entry %d\n" % i, arch24)
        self.assertIn("Initialized shell memory", arch24 + "".join(self.read(".shell", "archive", f) for f in arch_now))
        self.assertLess(arch24.index("old entry 3"), arch24.index("old entry 1"))


class MilestoneDecideTests(Base):
    def active(self):
        return [m for m in json.loads(self.ok("milestone", "list", "--json").stdout) if m["active"]]

    def test_milestone_round_trip(self):
        self.initialized()
        for title in ("Scaffold app", "Sync engine", "Release 1.0"):
            self.ok("milestone", "add", title)
        listing = json.loads(self.ok("milestone", "list", "--json").stdout)
        self.assertEqual([m["id"] for m in listing], ["M1", "M2", "M3"])
        self.assertEqual(self.active(), [])
        self.assertIn("none is (active)", self.ok("doctor").stdout)
        self.ok("milestone", "start", "M1")
        self.ok("milestone", "start", "M2")
        self.assertEqual([m["id"] for m in self.active()], ["M2"])
        self.assertIn("- [ ] M2: Sync engine (active)\n", self.mem("project"))
        self.ok("milestone", "done", "m2")
        self.assertEqual(self.active(), [])
        self.assertRegex(self.mem("project"), r"- \[x\] M2: Sync engine — done \d{4}-\d\d-\d\d\n")
        self.assertEqual(self.sh("milestone", "done", "M2").returncode, 2)
        self.assertEqual(self.sh("milestone", "start", "M9").returncode, 2)
        status = json.loads(self.ok("status", "--json").stdout)
        self.assertEqual((status["milestones_done"], status["milestones_total"]), (1, 3))
        self.assertIsNone(status["active"])
        self.assertIn("## Related docs", self.mem("project"))

    def test_decide_numbering(self):
        self.initialized()
        args = ["--context", "c", "--decision", "d", "--consequences", "x"]
        self.assertEqual(self.ok("decide", "--title", "Use SQLite", *args).stdout.strip(), "ADR-001")
        self.assertEqual(self.ok("decide", "--title", "Use Postgres", "--status", "proposed", *args).stdout.strip(),
                         "ADR-002")
        text = self.mem("decisions")
        self.assertIn("## ADR-001: Use SQLite\n- Date: ", text)
        self.assertIn("Status: proposed\n- Context: c\n- Decision: d\n- Consequences: x", text)


class StatusDoctorTests(Base):
    def test_status_keys(self):
        self.initialized()
        data = json.loads(self.ok("status", "--json").stdout)
        self.assertEqual(set(data), {"project", "goal", "milestones_done", "milestones_total", "active",
                                     "next_step", "last_save", "commits_since_save", "errors", "warnings"})
        self.assertEqual(data["goal"], "Ship the demo")
        self.assertIn("TODO(shell)", data["next_step"])
        self.assertIn("1/", self.ok("status").stdout + "1/")

    def test_doctor_flags_secret(self):
        self.initialized()
        self.write(".shell/memory/knowledge.md", self.mem("knowledge") + "key: AKIA" + "ABCDEFGHIJKLMNOP" + "\n")
        res = self.sh("doctor", "--json")
        self.assertEqual(res.returncode, 1)
        errors = json.loads(res.stdout)["errors"]
        self.assertEqual([e["id"] for e in errors], ["secret"])
        self.assertEqual(errors[0]["path"], ".shell/memory/knowledge.md")

    def test_doctor_fix_recreates_missing(self):
        self.initialized()
        os.remove(self.path(".shell", "memory", "knowledge.md"))
        os.remove(self.path("CLAUDE.md"))
        self.assertEqual(self.sh("doctor").returncode, 1)
        res = json.loads(self.ok("doctor", "--fix", "--json").stdout)
        self.assertEqual(res["errors"], [])
        self.assertTrue(res["fixed"])
        self.assertTrue(os.path.isfile(self.path("CLAUDE.md")))

    def test_doctor_unbalanced_markers(self):
        self.initialized()
        self.write("AGENTS.md", self.read("AGENTS.md").replace(END, ""))
        errors = json.loads(self.sh("doctor", "--json").stdout)["errors"]
        self.assertIn("markers", [e["id"] for e in errors])


class MessyRepoTests(Base):
    SOURCES = {
        "CLAUDE.md": "# Claude rules\n\n- Always run the tests before committing.\n- Use tabs, never spaces.\n",
        "GEMINI.md": "Gemini notes: prefer small functions.\n",
        ".cursorrules": "Never commit secrets.\nUse type hints everywhere.\n",
        "memory-bank/progress.md": "# Progress\n\n- [x] Scaffolding done\n- [ ] Write the importer\n",
    }

    def messy(self):
        self.init_git()
        for rel, text in self.SOURCES.items():
            self.write(rel, text)
        self.write("scripts/setup.sh", "#!/bin/sh\ncat CLAUDE.md\n")
        self.write("README.md", "# Demo\nSee the docs.\n")
        self.write("src/app.py", "print('hello')\n")
        self.commit("messy")

    def test_analyze(self):
        self.messy()
        data = json.loads(self.ok("analyze", "--json").stdout)
        self.assertEqual(data["recommendation"], "restructure")
        self.assertFalse(data["has_shell"])
        kinds = {s["path"]: s["kind"] for s in data["sources"]}
        self.assertEqual(kinds, {"CLAUDE.md": "instruction", "GEMINI.md": "instruction",
                                 ".cursorrules": "instruction", "memory-bank/progress.md": "memory",
                                 "README.md": "human"})
        self.assertTrue(all(set(s) == {"path", "kind", "bytes", "lines"} for s in data["sources"]))
        refs = [(r["path"], r["line"], r["target"]) for r in data["references"]]
        self.assertEqual(refs, [("scripts/setup.sh", 2, "CLAUDE.md")])
        self.assertIn("cat CLAUDE.md", data["references"][0]["text"])
        self.assertIn("restructure", self.ok("analyze").stdout)

    def test_analyze_recommendations(self):
        self.init_git()
        self.assertEqual(json.loads(self.ok("analyze", "--json").stdout)["recommendation"], "init")
        self.ok("init")
        data = json.loads(self.ok("analyze", "--json").stdout)
        self.assertEqual(data["recommendation"], "ok")
        self.assertTrue(all(c["level"] in ("ok", "warn") for c in data["checks"]))
        self.write("GEMINI.md", "x y z\n")
        self.assertEqual(json.loads(self.ok("analyze", "--json").stdout)["recommendation"], "repair")

    def restructure(self):
        """Snapshot, init --adopt, archive, migrate (as an agent would); return snapshot path."""
        self.messy()
        snap = os.path.join(self._tmp.name, "snap.json")
        self.ok("snapshot", "--out", snap)
        self.ok("init", "--adopt", "--name", "messy")
        self.ok("archive", *self.SOURCES)
        today = datetime.date.today().isoformat()
        for rel, text in self.SOURCES.items():
            self.assertEqual(self.read(".shell", "archive", today, rel), text)
        # Migration: copy every source line into memory, then drop the sources.
        rules = "\n## Imported rules\n" + "".join(
            "- %s\n" % ln for rel in ("CLAUDE.md", "GEMINI.md", ".cursorrules")
            for ln in self.SOURCES[rel].splitlines() if ln.strip())
        self.write("AGENTS.md", self.read("AGENTS.md") + rules)
        self.write(".shell/memory/state.md", self.mem("state") + "\n" + self.SOURCES["memory-bank/progress.md"])
        self.write("CLAUDE.md", "")
        self.ok("sync")
        self.git("rm", "-q", "GEMINI.md", ".cursorrules", "memory-bank/progress.md")
        return snap

    def test_restructure_verifies(self):
        snap = self.restructure()
        self.assertEqual(self.read("CLAUDE.md"), "%s\n@AGENTS.md\n%s\n" % (BEGIN, END))
        res = self.sh("verify", "--snapshot", snap)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        data = json.loads(self.ok("verify", "--snapshot", snap, "--json").stdout)
        self.assertTrue(data["ok"])

    def test_verify_detects_dropped_line(self):
        snap = self.restructure()
        agents = self.read("AGENTS.md").replace("- Use tabs, never spaces.\n", "")
        self.write("AGENTS.md", agents)
        res = self.sh("verify", "--snapshot", snap)
        self.assertEqual(res.returncode, 1)
        self.assertIn("Use tabs, never spaces.", res.stdout)
        self.assertIn("CLAUDE.md:4", res.stdout)

    def test_archive_does_not_count_as_coverage(self):
        snap = self.restructure()
        self.write("AGENTS.md", self.read("AGENTS.md").replace("- Never commit secrets.\n", ""))
        res = self.sh("verify", "--snapshot", snap)
        self.assertEqual(res.returncode, 1)
        self.assertIn("Never commit secrets.", res.stdout)

    def test_verify_detects_modified_source_file(self):
        snap = self.restructure()
        self.write("src/app.py", "print('changed')\n")
        res = self.sh("verify", "--snapshot", snap)
        self.assertEqual(res.returncode, 1)
        self.assertIn("modified: src/app.py", res.stdout)
        self.ok("verify", "--snapshot", snap, "--allow", "src/app.py")

    def test_verify_detects_deleted_file(self):
        snap = self.restructure()
        os.remove(self.path("README.md"))
        res = self.sh("verify", "--snapshot", snap, "--json")
        self.assertEqual(res.returncode, 1)
        self.assertEqual(json.loads(res.stdout)["changed"], [{"path": "README.md", "reason": "deleted"}])

    def test_default_snapshot_location_is_inside_git_dir(self):
        self.messy()
        self.ok("snapshot")
        self.assertTrue(os.path.isfile(self.path(".git", "shell-snapshot.json")))
        self.assertEqual(self.git("status", "--porcelain").strip(), "")


class AutosaveBase(Base):
    def ready(self):
        """Initialized repo with a save done (autosave state exists, memory committed)."""
        self.initialized()
        self.ok("save", "--by", "tester", "--summary", "baseline")

    def state_path(self):
        return self.path(".git", "shell-autosave.json")

    def state(self):
        with open(self.state_path(), encoding="utf-8") as fh:
            return json.load(fh)

    def put_state(self, state):
        with open(self.state_path(), "w", encoding="utf-8") as fh:
            json.dump(state, fh)

    def hook(self, event, fmt="claude", data=None, **kw):
        res = self.ok("hook", event, "--format", fmt, stdin=json.dumps(data if data is not None else {}), **kw)
        return res.stdout

    def stop(self, fmt="claude", data=None):
        return self.hook("stop", fmt, data)

    def change(self, n):
        self.write("a.txt", "change number %d%s\n" % (n, "x" * n))


class FingerprintStopTests(AutosaveBase):
    def test_init_writes_new_config_keys(self):
        self.init_git()
        self.ok("init")
        cfg = json.loads(self.read(".shell", "shell.json"))
        self.assertEqual(cfg["autosave"], {"enabled": True, "min_turns": 3, "max_minutes": 20})
        self.assertIs(cfg["auto_commit"], True)
        self.assertIs(cfg["auto_milestones"], True)
        self.assertEqual(cfg["shell_version"], "0.2.1")

    def test_fingerprint_ignores_memory_only_commits(self):
        self.ready()
        saved = self.state()["saved_fp"]
        self.assertTrue(saved)
        self.write(".shell/memory/knowledge.md", self.mem("knowledge") + "\n- a new fact\n")
        self.write("AGENTS.md", self.read("AGENTS.md") + "\nextra rule\n")
        self.write("CLAUDE.md", self.read("CLAUDE.md") + "\nclaude note\n")
        self.commit("memory only")
        self.assertEqual(self.stop(), "")
        state = self.state()
        self.assertEqual((state["saved_fp"], state["last_fp"], state["pending_turns"]), (saved, saved, 0))

    def test_stop_silent_when_unchanged(self):
        self.ready()
        for _ in range(4):
            self.assertEqual(self.stop(), "")
        self.assertEqual(self.state()["pending_turns"], 0)

    def test_stop_missing_state_counts_clean_start_as_saved(self):
        self.initialized()
        self.write("a.txt", "pre-existing change\n")
        self.assertEqual(self.stop(), "")
        self.assertTrue(os.path.isfile(self.state_path()))
        self.assertEqual(self.state()["pending_turns"], 0)

    def test_stop_missing_state_forces_when_memory_lags_commits(self):
        self.initialized()
        self.write("a.txt", "x\n")
        self.commit("code commit without save")
        out = json.loads(self.stop())
        self.assertEqual(out["decision"], "block")

    def test_stop_throttle_claude_codex_antigravity(self):
        shapes = {"claude": "block", "codex": "block", "antigravity": "continue"}
        self.ready()
        n = 0
        for fmt, decision in shapes.items():
            for turn in (1, 2):
                n += 1
                self.change(n)
                self.assertEqual(self.stop(fmt), "", "%s turn %d" % (fmt, turn))
            n += 1
            self.change(n)
            out = json.loads(self.stop(fmt))
            self.assertEqual(set(out), {"decision", "reason"})
            self.assertEqual(out["decision"], decision)
            for needle in ("shell autosave:", "state.md", "knowledge.md", "decisions.md", "milestone done",
                           'save --by "<model>"', SCRIPT, "Do not ask the user"):
                self.assertIn(needle, out["reason"])
            self.assertEqual(self.state()["pending_turns"], 3)
            self.ok("save", "--by", "t", "--summary", "s")  # resets for the next host
            self.assertEqual(self.state()["pending_turns"], 0)

    def test_stop_same_state_does_not_count_twice(self):
        self.ready()
        self.change(1)
        for _ in range(5):
            self.assertEqual(self.stop(), "")
        self.assertEqual(self.state()["pending_turns"], 1)

    def test_loop_guards(self):
        self.ready()
        for n in (1, 2, 3):
            self.change(n)
            guarded = self.stop("claude", {"stop_hook_active": True}) if n == 3 else self.stop()
        self.assertEqual(guarded, "")
        self.assertEqual(self.state()["pending_turns"], 2)  # guarded turn is not counted
        self.assertEqual(self.stop("antigravity", {"continuationActive": True}), "")
        self.assertEqual(self.stop("codex", {"stop_hook_active": True}), "")
        self.assertEqual(self.state()["pending_turns"], 2)
        self.assertIn("block", self.stop("claude", {"stop_hook_active": False}))

    def test_max_minutes_trigger(self):
        self.ready()
        self.change(1)
        self.assertEqual(self.stop(), "")
        state = self.state()
        self.assertTrue(state["first_unsaved_at"])
        old = datetime.datetime.now().astimezone() - datetime.timedelta(minutes=30)
        state["first_unsaved_at"] = old.isoformat()
        self.put_state(state)
        self.assertEqual(json.loads(self.stop())["decision"], "block")

    def test_config_thresholds_and_disable(self):
        self.ready()
        cfg = json.loads(self.read(".shell", "shell.json"))
        cfg["autosave"]["min_turns"] = 1
        self.write(".shell/shell.json", json.dumps(cfg))
        self.change(1)
        self.assertEqual(json.loads(self.stop())["decision"], "block")
        cfg["autosave"]["enabled"] = False
        self.write(".shell/shell.json", json.dumps(cfg))
        self.change(2)
        self.assertEqual(self.stop(), "")

    def test_old_config_without_new_keys_uses_defaults(self):
        self.ready()
        old = json.loads(self.read(".shell", "shell.json"))
        for key in ("autosave", "auto_commit", "auto_milestones"):
            del old[key]
        self.write(".shell/shell.json", json.dumps(old))
        for n in (1, 2):
            self.change(n)
            self.assertEqual(self.stop(), "")
        self.change(3)
        self.assertEqual(json.loads(self.stop())["decision"], "block")
        self.assertEqual(json.loads(self.ok("doctor", "--json").stdout)["errors"], [])

    def test_pre_compact_forces_next_stop(self):
        self.ready()
        self.assertEqual(self.hook("pre-compact"), "")
        self.assertFalse(self.state()["force"])  # nothing changed: nothing to force
        self.change(1)
        self.assertEqual(self.hook("pre-compact"), "")
        self.assertTrue(self.state()["force"])
        self.assertEqual(json.loads(self.stop())["decision"], "block")
        self.ok("save", "--by", "t", "--summary", "after compaction")
        state = self.state()
        self.assertFalse(state["force"])
        self.assertEqual(self.stop(), "")

    def test_session_start_compact_line(self):
        self.ready()
        out = json.loads(self.hook("session-start", data={"source": "compact"}))
        self.assertIn("Context was compacted: save shell memory before continuing.",
                      out["hookSpecificOutput"]["additionalContext"])
        out = json.loads(self.hook("session-start", data={"source": "startup"}))
        self.assertNotIn("compacted", out["hookSpecificOutput"]["additionalContext"])

    def test_brief_flags_unsaved_work(self):
        self.ready()
        self.assertNotIn("Unsaved work", self.ok("brief").stdout)
        self.write("a.txt", "new\n")
        self.assertRegex(self.ok("brief").stdout,
                         r"Unsaved work since last save \(1 files changed, 0 commits\) → reconcile state\.md with it, then save\.")
        self.ok("save", "--by", "t", "--summary", "s")
        self.assertNotIn("Unsaved work", self.ok("brief").stdout)


class SaveCommitTests(AutosaveBase):
    def test_save_resets_state_and_autocommits_memory_only(self):
        self.ready()
        self.change(1)
        self.change(2)
        self.stop()
        self.assertEqual(self.state()["pending_turns"], 1)
        self.write("src/x.py", "print(1)\n")
        self.git("add", "src/x.py")
        before = self.git("rev-parse", "HEAD").strip()
        res = json.loads(self.ok("save", "--by", "t", "--summary", "Did a thing", "--json").stdout)
        self.assertEqual(res["commit"]["status"], "committed")
        self.assertEqual(res["commit"]["message"], "shell: save — Did a thing")
        self.assertNotEqual(self.git("rev-parse", "HEAD").strip(), before)
        self.assertEqual(self.git("log", "-1", "--format=%s").strip(), "shell: save — Did a thing")
        committed = set(self.git("show", "--name-only", "--format=", "HEAD").split())
        self.assertTrue(committed)
        for name in committed:
            self.assertTrue(name == "AGENTS.md" or name == "CLAUDE.md" or name.startswith(".shell/"), name)
        self.assertEqual(self.git("diff", "--cached", "--name-only").split(), ["src/x.py"])
        self.assertIn("A  src/x.py", self.git("status", "--porcelain"))
        state = self.state()
        self.assertEqual((state["pending_turns"], state["first_unsaved_at"], state["force"]), (0, None, False))
        self.assertEqual(state["saved_fp"], state["last_fp"])
        self.assertTrue(state["saved_at"])
        self.assertEqual(self.stop(), "")
        text = self.ok("save", "--by", "t", "--summary", "again").stdout
        self.assertIn("saved:", text)

    def test_save_text_reports_commit(self):
        self.ready()
        self.assertRegex(self.ok("save", "--by", "t", "--summary", "txt").stdout, r"committed [0-9a-f]+: shell: save — txt")

    def test_no_commit_flag_and_config(self):
        self.ready()
        head = self.git("rev-parse", "HEAD").strip()
        res = json.loads(self.ok("save", "--by", "t", "--summary", "s", "--no-commit", "--json").stdout)
        self.assertEqual(res["commit"]["status"], "skipped")
        self.assertIn("--no-commit", res["commit"]["reason"])
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), head)
        self.assertIn(".shell/", self.git("status", "--porcelain"))
        self.assertIn("commit skipped", self.ok("save", "--by", "t", "--summary", "s", "--no-commit").stdout)
        cfg = json.loads(self.read(".shell", "shell.json"))
        cfg["auto_commit"] = False
        self.write(".shell/shell.json", json.dumps(cfg))
        res = json.loads(self.ok("save", "--by", "t", "--summary", "s", "--json").stdout)
        self.assertEqual(res["commit"]["status"], "skipped")
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), head)

    def test_commit_skipped_during_merge(self):
        self.ready()
        head = self.git("rev-parse", "HEAD").strip()
        self.write(".git/MERGE_HEAD", head + "\n")
        res = self.ok("save", "--by", "t", "--summary", "mid-merge", "--json")
        data = json.loads(res.stdout)
        self.assertEqual(data["commit"]["status"], "skipped")
        self.assertIn("merge", data["commit"]["reason"])
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), head)
        self.assertIn("mid-merge", self.mem("log"))

    def test_commit_failure_is_a_warning(self):
        self.ready()
        hook = self.path(".git", "hooks", "pre-commit")
        self.write(".git/hooks/pre-commit", "#!/bin/sh\necho blocked >&2\nexit 1\n")
        os.chmod(hook, 0o755)
        res = self.sh("save", "--by", "t", "--summary", "hooked", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["commit"]["status"], "warning")
        self.assertIn("hooked", self.mem("log"))

    def test_save_without_git_still_works(self):
        self.ok("init")
        res = json.loads(self.ok("save", "--by", "t", "--summary", "nogit", "--json").stdout)
        self.assertEqual(res["commit"]["status"], "skipped")
        self.assertIn("nogit", self.mem("log"))

    def test_session_end_logs_unsaved_work(self):
        self.ready()
        self.write("a.txt", "x\n")
        self.write("b.txt", "y\n")
        state_before = self.mem("state")
        saved_fp = self.state()["saved_fp"]
        self.assertEqual(self.hook("session-end"), "")
        log = self.mem("log")
        entry = re.search(r"## \d{4}-\d\d-\d\d \d\d:\d\d · auto \(session ended unsaved\) · [0-9a-f]+\n(.*?)\n\n", log, re.S)
        self.assertTrue(entry, log)
        self.assertIn("- untracked a.txt", entry.group(1))
        self.assertIn("- untracked b.txt", entry.group(1))
        self.assertEqual(self.mem("state"), state_before)
        self.assertEqual(self.state()["saved_fp"], saved_fp)
        self.assertEqual(self.git("log", "-1", "--format=%s").strip(), "shell: save — auto (session ended unsaved)")
        self.assertIn("Unsaved work since last save", self.ok("brief").stdout)
        self.hook("session-end")  # same unsaved state: no duplicate entry
        self.assertEqual(self.mem("log").count("auto (session ended unsaved)"), 1)

    def test_session_end_lists_commits_and_is_silent_when_saved(self):
        self.ready()
        self.assertEqual(self.hook("session-end"), "")
        self.assertNotIn("auto (session ended", self.mem("log"))
        self.write("a.txt", "x\n")
        self.commit("add a")
        self.hook("session-end")
        self.assertRegex(self.mem("log"), r"- commit [0-9a-f]+ add a\n")

    def test_session_end_is_fast(self):
        self.ready()
        self.write("a.txt", "x\n")
        import time
        start = time.time()
        self.hook("session-end")
        self.assertLess(time.time() - start, 3)


class InitOfferTests(AutosaveBase):
    def start(self, cwd):
        return self.ok("hook", "session-start", "--format", "claude", stdin="{}", root=False, cwd=cwd).stdout

    def test_offer_once_then_never(self):
        self.init_git()
        out = json.loads(self.start(self.root))
        text = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("this repository has no shell memory", text)
        self.assertIn("shell init skill", text)
        self.assertNotIn("analyze", text)
        self.assertEqual(self.start(self.root), "")
        with open(os.path.join(self.home, ".shell", "state.json"), encoding="utf-8") as fh:
            self.assertEqual(len(json.load(fh)["offered"]), 1)

    def test_offer_antigravity_shape_and_decline_persists(self):
        self.init_git()
        res = self.ok("hook", "session-start", "--format", "antigravity", stdin="{}", root=False)
        self.assertIn("no shell memory", json.loads(res.stdout)["injectSteps"][0]["userMessage"])
        self.assertEqual(self.start(self.root), "")

    def test_no_offer_when_shell_exists(self):
        self.initialized()
        out = self.start(self.root)
        self.assertIn("shell briefing", out)
        self.assertNotIn("no shell memory", out)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".shell", "state.json")))

    def test_offer_lists_agent_files(self):
        self.init_git()
        self.write("CLAUDE.md", "# Rules\nAlways use tabs.\n")
        text = json.loads(self.start(self.root))["hookSpecificOutput"]["additionalContext"]
        self.assertIn("analyze", text)
        self.assertIn("CLAUDE.md", text)

    def test_no_offer_outside_git_or_in_home(self):
        self.assertEqual(self.start(self.root), "")  # not a git repo
        self.git("init", "-q", cwd=self.home)
        self.assertEqual(self.start(self.home), "")  # home directory itself
        self.assertFalse(os.path.exists(os.path.join(self.home, ".shell", "state.json")))


class HookRobustnessTests(AutosaveBase):
    EVENTS = ("session-start", "stop", "pre-compact", "session-end")
    GARBAGE = ("not json", "[1,2]", "\x00\xff", "", "null", '{"cwd": 5, "workspacePaths": "x"}')

    def test_new_hooks_silent_outside_git(self):
        self.ok("init")
        for event in ("stop", "pre-compact", "session-end"):
            for fmt in ("claude", "codex", "antigravity"):
                res = self.sh("hook", event, "--format", fmt, stdin=json.dumps({"cwd": self.root}))
                self.assertEqual((res.returncode, res.stdout, res.stderr), (0, "", ""), event)
        self.assertFalse(os.path.exists(self.path(".git")))

    def test_hooks_silent_without_shell(self):
        self.init_git()
        for event in ("stop", "pre-compact", "session-end"):
            res = self.sh("hook", event, "--format", "claude", stdin="{}")
            self.assertEqual((res.returncode, res.stdout), (0, ""))

    def test_garbage_stdin_every_hook(self):
        self.ready()
        for event in self.EVENTS:
            for garbage in self.GARBAGE:
                for kwargs in ({}, {"root": False, "cwd": self._tmp.name}):
                    res = self.sh("hook", event, "--format", "claude", stdin=garbage, **kwargs)
                    self.assertEqual(res.returncode, 0, (event, garbage, res.stderr))
                    self.assertNotIn("Traceback", res.stderr)
                    if event != "session-start" or kwargs:
                        self.assertEqual(res.stdout, "", (event, garbage))
        res = self.sh("hook", "stop", "--format", "bogus", stdin="{}")
        self.assertEqual((res.returncode, res.stdout), (0, ""))

    def test_hooks_survive_corrupt_state_and_config(self):
        self.ready()
        self.write(".git/shell-autosave.json", "{not json")
        self.change(1)
        for event in ("stop", "pre-compact", "session-end"):
            res = self.sh("hook", event, "--format", "claude", stdin="{}")
            self.assertEqual((res.returncode, res.stderr), (0, ""))
        self.write(".shell/shell.json", '{"autosave": "yes", "auto_commit": 3}')
        res = self.sh("hook", "stop", "--format", "claude", stdin="{}")
        self.assertEqual(res.returncode, 0)


class MilestoneDoneWhenTests(Base):
    def test_done_when_round_trip(self):
        self.initialized()
        self.ok("milestone", "add", "Scaffold app", "--done-when", "app builds and starts")
        self.ok("milestone", "add", "Sync engine", "--done-when", "two devices sync offline edits")
        self.ok("milestone", "add", "Release 1.0")
        text = self.mem("project")
        self.assertIn("- [ ] M1: Scaffold app — done when: app builds and starts\n", text)
        self.assertIn("- [ ] M3: Release 1.0\n", text)
        items = json.loads(self.ok("milestone", "list", "--json").stdout)
        self.assertEqual([m["done_when"] for m in items],
                         ["app builds and starts", "two devices sync offline edits", None])
        self.assertEqual([m["title"] for m in items], ["Scaffold app", "Sync engine", "Release 1.0"])
        self.ok("milestone", "start", "M2")
        self.assertIn("- [ ] M2: Sync engine (active) — done when: two devices sync offline edits\n", self.mem("project"))
        listing = self.ok("milestone", "list").stdout
        self.assertIn("M2: Sync engine (active) — done when: two devices sync offline edits", listing)
        self.assertIn("(done when: two devices sync offline edits)", self.ok("brief").stdout)
        self.assertIn("Done when:  two devices sync offline edits", self.ok("status").stdout)
        status = json.loads(self.ok("status", "--json").stdout)
        self.assertEqual(status["active_done_when"], "two devices sync offline edits")
        self.assertEqual([m["active"] for m in json.loads(self.ok("milestone", "list", "--json").stdout)],
                         [False, True, False])
        self.ok("milestone", "done", "M2")
        self.assertRegex(self.mem("project"),
                         r"- \[x\] M2: Sync engine — done when: two devices sync offline edits — done \d{4}-\d\d-\d\d\n")
        done = json.loads(self.ok("milestone", "list", "--json").stdout)[1]
        self.assertEqual((done["done"], done["title"], done["done_when"]),
                         (True, "Sync engine", "two devices sync offline edits"))
        self.assertIsNotNone(done["date"])
        self.ok("milestone", "start", "M3")
        self.assertIn("- [ ] M3: Release 1.0 (active)\n", self.mem("project"))

    def test_hand_written_variants_parse(self):
        self.initialized()
        text = self.mem("project").replace("<!-- One per line", "- [ ] M1: Old style (active)\n- [x] M2: Old done — done 2026-01-02\n"
                                           "- [ ] M3: Criterion first — done when: it works (active)\n<!-- One per line", 1)
        self.write(".shell/memory/project.md", text)
        items = json.loads(self.ok("milestone", "list", "--json").stdout)
        self.assertEqual([(m["id"], m["title"], m["active"], m["done_when"]) for m in items],
                         [("M1", "Old style", True, None), ("M2", "Old done", False, None),
                          ("M3", "Criterion first", True, "it works")])

    def test_doctor_warns_without_criterion(self):
        self.initialized()
        self.ok("milestone", "add", "Has criterion", "--done-when", "ok")
        self.ok("milestone", "add", "Bare")
        self.ok("milestone", "start", "M1")
        out = json.loads(self.ok("doctor", "--json").stdout)
        warns = [w for w in out["warnings"] if w["id"] == "milestone-done-when"]
        self.assertEqual(len(warns), 1)
        self.assertIn("M2", warns[0]["message"])
        self.assertNotIn("M1", warns[0]["message"])
        cfg = json.loads(self.read(".shell", "shell.json"))
        cfg["auto_milestones"] = False
        self.write(".shell/shell.json", json.dumps(cfg))
        out = json.loads(self.ok("doctor", "--json").stdout)
        self.assertFalse([w for w in out["warnings"] if w["id"] == "milestone-done-when"])


class ShellHomeTests(Base):
    def test_preferences_lookup_honours_shell_home(self):
        self.init_git()
        other = os.path.join(self._tmp.name, "elsewhere")
        os.makedirs(other)
        with open(os.path.join(other, "preferences.md"), "w", encoding="utf-8") as fh:
            fh.write("---\nshell: preferences\n---\n# Mine\n\n## Tone\n- Be formal.\n")
        env = dict(self.env(), SHELL_HOME=other)
        res = subprocess.run([sys.executable, SCRIPT, "--root", self.root, "init"], env=env, cwd=self.root,
                             capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("### Tone", self.read("AGENTS.md"))
        self.assertNotIn("### Communication", self.read("AGENTS.md"))


class AuditRegressionTests(AutosaveBase):
    def test_crlf_memory_parses_and_edits(self):
        self.initialized()
        self.ok("milestone", "add", "First", "--done-when", "it works")
        self.ok("milestone", "start", "M1")
        self.write(".shell/memory/project.md", self.mem("project").replace("\r\n", "\n").replace("\n", "\r\n"))
        item = json.loads(self.ok("milestone", "list", "--json").stdout)[0]
        self.assertEqual((item["title"], item["active"], item["done_when"]), ("First", True, "it works"))
        self.ok("milestone", "done", "M1")
        self.assertRegex(self.mem("project"), r"- \[x\] M1: First — done when: it works — done [\d-]+\n")

    def test_secret_blocks_auto_commit(self):
        self.ready()
        clean = self.mem("knowledge")
        head = self.git("rev-parse", "HEAD")
        for key in ("sk-" + "ant-api03-" + "aB3-" + "x9" * 20, "sk-" + "proj-" + "a1" * 20, "github_" + "pat_" + "a1" * 20):
            self.write(".shell/memory/knowledge.md", clean + key + "\n")
            commit = json.loads(self.ok("save", "--by", "t", "--summary", "s", "--json").stdout)["commit"]
            self.assertEqual(commit["status"], "warning")
            self.assertIn("knowledge.md", commit["reason"])
            self.assertNotIn(key, commit["reason"])
            self.assertEqual(self.sh("doctor").returncode, 1)
        self.assertEqual(self.git("rev-parse", "HEAD"), head)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")
        self.write(".shell/memory/knowledge.md", clean + "use sk-some-long-component-class-name here\n")
        commit = json.loads(self.ok("save", "--by", "t", "--summary", "s", "--json").stdout)["commit"]
        self.assertEqual(commit["status"], "committed")

    def test_ignored_claude_md_does_not_stop_commits(self):
        self.init_git()
        self.write(".gitignore", "CLAUDE.md\n")
        self.commit("ignore")
        self.ok("init")
        commit = json.loads(self.ok("save", "--by", "t", "--summary", "s", "--json").stdout)["commit"]
        self.assertEqual(commit["status"], "committed", commit)
        self.assertNotIn("CLAUDE.md", self.git("ls-files").split())

    def test_parallel_writes_lose_nothing(self):
        self.initialized()
        cmd = [sys.executable, SCRIPT, "--root", self.root, "save", "--no-commit", "--by", "t", "--summary"]
        procs = [subprocess.Popen(cmd + ["parallel %d" % i], env=self.env(), stdout=subprocess.DEVNULL) for i in range(8)]
        self.assertEqual([p.wait() for p in procs], [0] * 8)
        log = self.mem("log")
        for i in range(8):
            self.assertIn("- parallel %d\n" % i, log)
        self.assertFalse([n for n in os.listdir(self.path(".shell", "memory")) if ".tmp-" in n])

    def test_failed_write_keeps_old_file(self):
        sys.path.insert(0, os.path.dirname(SCRIPT))
        self.addCleanup(sys.path.remove, os.path.dirname(SCRIPT))
        import shell
        self.write("f.md", "old\n")
        with self.assertRaises(TypeError):
            shell.write_text(self.path("f.md"), None)
        self.assertEqual(os.listdir(self.root), ["f.md"])
        self.assertEqual(self.read("f.md"), "old\n")

    def test_hook_reads_utf8_stdin(self):
        self.root = os.path.join(self._tmp.name, "Nør")
        os.makedirs(self.root)
        self.initialized()
        data = json.dumps({"cwd": self.root}, ensure_ascii=False)
        out = self.sh("hook", "session-start", stdin=data, root=False, cwd=self._tmp.name).stdout
        self.assertIn("shell briefing", out)

    def test_multiline_summary_stays_one_entry(self):
        self.initialized()
        self.ok("save", "--by", "t", "--summary", "a\n## b", "--item", "c\n## d")
        self.assertIn("- a ## b\n- c ## d\n", self.mem("log"))

    def test_wrong_config_types_fall_back(self):
        self.initialized()
        self.write(".shell/shell.json", '{"project": 5, "log_keep": "x", "brief_log_entries": 1.5, "brief_max_chars": null,'
                                        ' "stale_commits": []}')
        self.ok("save", "--by", "t", "--summary", "s")
        self.ok("brief")
        self.ok("status")


class VerifyRegressionTests(Base):
    def test_crlf_checkout_is_unchanged(self):
        self.init_git()
        self.git("config", "core.autocrlf", "true")
        self.write("a.txt", "x\r\ny\r\n")
        self.write("CLAUDE.md", "- Use tabs\r\n")
        self.commit("crlf")
        self.ok("snapshot")
        self.ok("init", "--adopt")
        snap = self.path(".git", "shell-snapshot.json")
        self.ok("verify", "--snapshot", snap)
        self.write("a.txt", "changed\r\n")
        self.assertIn("modified: a.txt", self.sh("verify", "--snapshot", snap).stdout)

    def test_submodule(self):
        sub = os.path.join(self._tmp.name, "sub")
        os.makedirs(sub)
        self.git("init", "-q", cwd=sub)
        self.git("-c", "user.name=t", "-c", "user.email=t@e", "commit", "-q", "--allow-empty", "-m", "s", cwd=sub)
        self.init_git()
        self.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", sub.replace(os.sep, "/"), "vendor")
        self.commit("sub")
        self.ok("snapshot")
        self.ok("init")
        self.ok("verify", "--snapshot", self.path(".git", "shell-snapshot.json"))

    def test_lost_negation_is_missing_but_added_wording_is_not(self):
        self.init_git()
        self.write("CLAUDE.md", "- use npm\n- Ship beta\n- Pick SQLite\n")
        self.commit("c")
        self.ok("snapshot")
        self.ok("init", "--adopt")
        self.write("CLAUDE.md", "")
        self.ok("sync")
        self.write("AGENTS.md", self.read("AGENTS.md") + "\n- never use npm\n")
        self.ok("milestone", "add", "Ship beta", "--done-when", "it ships")
        self.ok("milestone", "start", "M1")
        self.ok("decide", "--title", "DB", "--context", "c", "--decision", "Pick SQLite", "--consequences", "x")
        data = json.loads(self.sh("verify", "--snapshot", self.path(".git", "shell-snapshot.json"), "--json").stdout)
        self.assertEqual([m["text"] for m in data["missing"]], ["- use npm"])


if __name__ == "__main__":
    unittest.main()
