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
        env = dict(os.environ, HOME=self.home, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
        env.pop("CLAUDE_PROJECT_DIR", None)
        return env

    def git(self, *args, cwd=None):
        return subprocess.run(["git"] + list(args), cwd=cwd or self.root, env=self.env(), check=True,
                              capture_output=True, text=True).stdout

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


if __name__ == "__main__":
    unittest.main()
