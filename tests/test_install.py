# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 The Everything Search Skill Authors
"""tools/install_skill.py: install, update, check and refusal cases - only in temp folders."""
import contextlib
import importlib.util
import io
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _fixture import REPO_ROOT, SKILL_DIR  # noqa: E402

spec = importlib.util.spec_from_file_location("install_skill", os.path.join(REPO_ROOT, "tools", "install_skill.py"))
inst = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inst)


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = inst.main(list(argv))
    return rc, out.getvalue(), err.getvalue()


class TestInstaller(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="es_skill_install_")
        self.skills = os.path.join(self.tmp, "skills")
        self.target = os.path.join(self.skills, "everything-search")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_nothing_happens_without_a_target(self):
        rc, _, err = run()
        self.assertEqual(rc, 2)
        self.assertIn("Nothing to do", err)

    def test_install_copies_the_whole_skill_folder(self):
        rc, out, err = run("--dest", self.skills)
        self.assertEqual(rc, 0, err)
        self.assertIn("[installed]", out)
        self.assertEqual(inst._files(self.target), inst._files(SKILL_DIR))
        for rel in ("SKILL.md", "LICENSE.txt", "scripts/everything_search.py",
                    "references/query-syntax.md"):
            self.assertTrue(os.path.isfile(os.path.join(self.target, rel)), rel)
        self.assertFalse(any("__pycache__" in f for f in inst._files(self.target)))
        self.assertEqual(run("--dest", self.skills, "--check")[0], 0)
        self.assertIn("[unchanged]", run("--dest", self.skills)[1])

    def test_check_reports_missing_and_drift(self):
        rc, out, _ = run("--dest", self.skills, "--check")
        self.assertEqual(rc, 1)
        self.assertIn("[missing]", out)
        run("--dest", self.skills)
        with open(os.path.join(self.target, "references", "query-syntax.md"), "a", encoding="utf-8") as fh:
            fh.write("\nlocal edit\n")
        rc, out, _ = run("--dest", self.skills, "--check")
        self.assertEqual((rc, "[drift]" in out), (1, True))

    def test_update_replaces_and_removes_stale_files(self):
        run("--dest", self.skills)
        stale = os.path.join(self.target, "references", "old-name.md")
        with open(stale, "w", encoding="utf-8") as fh:
            fh.write("renamed long ago")
        rc, out, err = run("--dest", self.skills)
        self.assertEqual(rc, 0, err)
        self.assertIn("[updated]", out)
        self.assertFalse(os.path.exists(stale))
        self.assertEqual(inst.state_of(self.target), "in-sync")
        leftovers = [n for n in os.listdir(self.skills) if n != "everything-search"]
        self.assertEqual(leftovers, [], "staging/backup folders were left behind")

    def test_dry_run_writes_nothing(self):
        rc, out, _ = run("--dest", self.skills, "--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn("[would install]", out)
        self.assertFalse(os.path.exists(self.skills))

    def test_refuses_to_overwrite_a_foreign_folder(self):
        os.makedirs(self.target)
        with open(os.path.join(self.target, "SKILL.md"), "w", encoding="utf-8") as fh:
            fh.write("---\nname: something-else\ndescription: x\n---\n")
        rc, out, _ = run("--dest", self.skills)
        self.assertEqual(rc, 1)
        self.assertIn("not the everything-search skill", out)
        with open(os.path.join(self.target, "SKILL.md"), encoding="utf-8") as fh:
            self.assertIn("something-else", fh.read())

    def test_dest_must_be_the_skills_dir_not_the_skill_folder(self):
        rc, _, err = run("--dest", self.target)
        self.assertEqual(rc, 2)
        self.assertIn("skills directory", err)

    def test_unknown_agent_is_a_usage_error(self):
        rc, _, err = run("--agent", "no-such-agent")
        self.assertEqual(rc, 2)
        self.assertIn("unknown agent", err)

    def test_duplicate_destinations_are_installed_once(self):
        rc, out, _ = run("--dest", self.skills, "--dest", self.skills + os.sep)
        self.assertEqual(rc, 0)
        self.assertEqual(out.count("[installed]"), 1)
        self.assertIn("skipped: same folder", out)

    def test_presets_skip_agents_that_are_not_installed(self):
        fake_home = os.path.join(self.tmp, "home")
        os.makedirs(os.path.join(fake_home, ".claude"))
        env = {"HOME": fake_home, "USERPROFILE": fake_home}
        old = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        try:
            rc, out, err = run("--agent", "claude", "--agent", "codex")
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertEqual(rc, 0, err)
        self.assertIn("[installed]", out)
        self.assertIn("skipped: ~/.codex not found", out)
        self.assertTrue(os.path.isfile(os.path.join(fake_home, ".claude", "skills", "everything-search", "SKILL.md")))
        self.assertFalse(os.path.exists(os.path.join(fake_home, ".codex")))

    def test_list_tells_linked_folders_from_missing_agents(self):
        # e.g. ~/.claude/skills is a junction to ~/.agents/skills: the second preset is "linked".
        rows = [{"source": "agent:claude", "skills_dir": self.skills, "target": self.target},
                {"source": "agent:agents", "skills_dir": self.skills, "target": self.target,
                 "skip": "same folder as agent:claude (linked)"},
                {"source": "agent:codex", "skills_dir": "x", "target": "x",
                 "skip": "~/.codex not found (agent not installed)"}]
        real = inst.resolve_targets
        inst.resolve_targets = lambda agents, dests: [dict(r) for r in rows]
        try:
            rc, out, _ = run("--list")
        finally:
            inst.resolve_targets = real
        self.assertEqual(rc, 0)
        states = {line.split()[0]: line.split()[1] for line in out.splitlines() if line.strip()}
        self.assertEqual(states, {"claude": "missing", "agents": "linked", "codex": "agent"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
