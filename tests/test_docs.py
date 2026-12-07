# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 The Everything Search Skill Authors
"""Documentation integrity: every relative link and anchor resolves, the references link back to
SKILL.md, and the facts the docs state (sort fields, exit codes, env vars) match the code."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _fixture import REPO_ROOT, SKILL_DIR, load_core  # noqa: E402

REFS = os.path.join(SKILL_DIR, "references")
DOC_FILES = ([os.path.join(REPO_ROOT, n) for n in ("README.md", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md")]
             + [os.path.join(SKILL_DIR, "SKILL.md")]
             + [os.path.join(REFS, n) for n in sorted(os.listdir(REFS)) if n.endswith(".md")])
LINK = re.compile(r"(?<!\!)\[[^\]]*\]\(([^)\s]+)\)")


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def slug(heading):
    """GitHub-style heading anchor."""
    text = re.sub(r"<[^>]+>", "", heading).strip().lower()
    text = re.sub(r"[`*_]", "", text)
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def anchors(path):
    found = set()
    in_code = False
    for line in read(path).splitlines():
        if line.startswith("```"):
            in_code = not in_code
        if in_code:
            continue
        m = re.match(r"^#{1,6}\s+(.*)", line)
        if m:
            found.add(slug(m.group(1)))
        found.update(re.findall(r'<a id="([^"]+)"', line))
    return found


class TestDocLinks(unittest.TestCase):
    def test_every_relative_link_and_anchor_resolves(self):
        problems = []
        for doc in DOC_FILES:
            for target in LINK.findall(read(doc)):
                if re.match(r"^(https?:|mailto:)", target):
                    continue
                path, _, anchor = target.partition("#")
                dest = os.path.normpath(os.path.join(os.path.dirname(doc), path)) if path else doc
                rel = os.path.relpath(doc, REPO_ROOT)
                if not os.path.exists(dest):
                    problems.append(f"{rel}: missing file {target}")
                elif not os.path.realpath(dest).startswith(os.path.realpath(REPO_ROOT)):
                    problems.append(f"{rel}: link leaves the repository {target}")
                elif anchor and dest.endswith(".md") and anchor not in anchors(dest):
                    problems.append(f"{rel}: missing anchor {target}")
        self.assertEqual(problems, [])

    def test_skill_docs_never_link_outside_the_skill_folder(self):
        # The skill folder is installed on its own; links into the repository would break there.
        for doc in [os.path.join(SKILL_DIR, "SKILL.md")] + [d for d in DOC_FILES if d.startswith(REFS)]:
            for target in LINK.findall(read(doc)):
                if re.match(r"^(https?:|mailto:|#)", target):
                    continue
                dest = os.path.normpath(os.path.join(os.path.dirname(doc), target.partition("#")[0]))
                with self.subTest(doc=os.path.basename(doc), target=target):
                    self.assertTrue(os.path.realpath(dest).startswith(os.path.realpath(SKILL_DIR)))

    def test_every_reference_links_back_to_the_skill(self):
        for doc in DOC_FILES:
            if doc.startswith(REFS):
                self.assertIn("](../SKILL.md)", read(doc), os.path.basename(doc))


class TestDocumentedFacts(unittest.TestCase):
    core = load_core()

    def test_documented_sort_fields_match_the_code(self):
        self.assertIn(" ".join(self.core.SORT_FIELDS), read(os.path.join(REFS, "helper-usage.md")))

    def test_exit_code_tables_match_the_code(self):
        codes = (self.core.QueryError.exit_code, self.core.EsNotFoundError.exit_code,
                 self.core.EverythingNotRunningError.exit_code, self.core.EsTimeoutError.exit_code)
        for doc in (os.path.join(SKILL_DIR, "SKILL.md"), os.path.join(REPO_ROOT, "README.md")):
            text = read(doc)
            for code in codes:
                with self.subTest(doc=os.path.basename(doc), code=code):
                    self.assertRegex(text, rf"\|\s*{code}\s*\|")

    def test_environment_variables_are_documented(self):
        for var in (self.core.ENV_ES, self.core.ENV_ENGINE, self.core.ENV_INSTANCE):
            for doc in ("SKILL.md", "references/helper-usage.md"):
                with self.subTest(var=var, doc=doc):
                    self.assertIn(var, read(os.path.join(SKILL_DIR, doc)))
            self.assertIn(var, read(os.path.join(REPO_ROOT, "README.md")))

    def test_cli_flags_in_docs_exist(self):
        help_text = self.core._build_parser()._subparsers._group_actions[0].choices["search"].format_help()
        documented = set(re.findall(r"`(--[a-z][a-z-]+)", read(os.path.join(REFS, "helper-usage.md"))))
        for flag in sorted(documented):
            with self.subTest(flag=flag):
                self.assertIn(flag, help_text + " --json --timeout --mode --instance")


if __name__ == "__main__":
    unittest.main(verbosity=2)
