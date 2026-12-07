# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 The Everything Search Skill Authors
"""The agent-facing SKILL.md is code too: every recipe in it is executed (from the skill folder,
exactly as an agent would run it), recipes must be shell-neutral and avoid the known zero-result
traps, and the Python snippet must run.

The placeholder folder used in the recipes (C:\\Projects\\demo\\) is replaced by a throw-away
fixture tree, so recipes scoped to it are guaranteed to have results on any machine.
"""
import os
import re
import shlex
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _fixture import SKILL_DIR, Fixture, load_core, require_live  # noqa: E402

SKILL = os.path.join(SKILL_DIR, "SKILL.md")
PREFIX = "python scripts/everything_search.py"
PLACEHOLDER = "C:\\Projects\\demo\\"
SCRIPTS_PLACEHOLDER = "C:\\path\\to\\everything-search\\scripts"


def skill_text():
    with open(SKILL, encoding="utf-8") as fh:
        return fh.read()


def recipes():
    """Command lines in the Recipes section (lines starting with the documented prefix)."""
    lines = [ln.strip() for ln in skill_text().splitlines() if ln.strip().startswith(PREFIX + " ")]
    return [ln for ln in lines if "QUERY [options]" not in ln]  # skip the usage synopsis


class TestRecipeText(unittest.TestCase):
    def test_there_are_recipes(self):
        self.assertGreaterEqual(len(recipes()), 8)

    def test_recipes_are_shell_neutral(self):
        for line in recipes():
            with self.subTest(line=line):
                self.assertNotIn("$", line, "shell variables break in PowerShell/cmd")
                self.assertNotIn('\\"', line, "backslash-quote is mangled differently per shell")
                self.assertNotIn("'", line, "single quotes are not quotes in cmd")
                self.assertNotIn("%", line, "%VAR% only expands in cmd")

    def test_recipes_avoid_the_drive_letter_case_trap(self):
        # 'c:Term' means "on drive C:", not case-sensitive (that is 'case:Term').
        for line in recipes():
            with self.subTest(line=line):
                self.assertIsNone(re.search(r"(?<![\w\\:])[A-Za-z]:(?![\\/])\w", line))

    def test_recipe_folders_are_the_generic_placeholder(self):
        for line in recipes():
            for drive_path in re.findall(r"[A-Za-z]:\\[^\s\"]*", line):
                with self.subTest(path=drive_path):
                    self.assertTrue(drive_path.startswith(PLACEHOLDER), drive_path)


class TestRecipesRun(unittest.TestCase):
    """Run each recipe exactly as written, with the working directory set to the skill folder."""

    fx = None

    @classmethod
    def setUpClass(cls):
        require_live()
        cls.fx = Fixture()
        cls.fx.files[os.path.join(cls.fx.root, f"{cls.fx.token}_tool.ps1")] = (64, None)
        cls.fx.build()
        try:
            cls.fx.wait_indexed(load_core())
        except Exception:
            cls.fx.cleanup()
            raise

    @classmethod
    def tearDownClass(cls):
        if cls.fx:
            cls.fx.cleanup()

    def localise(self, text):
        return text.replace(PLACEHOLDER, self.fx.root + "\\")

    def run_recipe(self, line):
        args = shlex.split(self.localise(line)[len("python "):], posix=True)
        cp = subprocess.run([sys.executable, "-I", "-B", *args], cwd=SKILL_DIR, capture_output=True,
                            timeout=180)
        return cp.returncode, cp.stdout.decode("utf-8", "replace"), cp.stderr.decode("utf-8", "replace")

    def test_every_recipe_succeeds(self):
        for line in recipes():
            with self.subTest(recipe=line):
                rc, out, err = self.run_recipe(line)
                self.assertEqual(rc, 0, err or out)
                scoped = PLACEHOLDER in line
                universal = "notepad.exe" in line or " count " in f" {line} " or line.endswith(" doctor")
                if scoped or universal:
                    self.assertTrue(out.strip(), "recipe must return results on any Windows machine")
                if " count " in f" {line} ":
                    self.assertGreater(int(out.strip()), 0)

    def test_python_api_snippet_runs(self):
        block = re.search(r"```python\n(.*?)```", skill_text(), re.S).group(1)
        self.assertIn(SCRIPTS_PLACEHOLDER, block)
        code = self.localise(block.replace(SCRIPTS_PLACEHOLDER, os.path.join(SKILL_DIR, "scripts")))
        scope = {}
        exec(compile(code, "SKILL.md", "exec"), scope)  # noqa: S102 - our own documentation
        self.assertEqual(len(scope["paths"]), 2)  # the fixture's two .md files
        self.assertTrue(all(isinstance(p, str) for p in scope["paths"]))
        self.assertIsInstance(scope["rows"], list)
        if scope["rows"]:
            self.assertIn("size", scope["rows"][0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
