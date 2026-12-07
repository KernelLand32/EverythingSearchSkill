# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 The Everything Search Skill Authors
"""Packaging checks (no Everything needed): Agent Skills format, version consistency, licensing,
file hygiene, and a scan for private data that must never be published."""
import hashlib
import importlib.util
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _fixture import REPO_ROOT, SKILL_DIR, load_core  # noqa: E402

SKILL_MD = os.path.join(SKILL_DIR, "SKILL.md")
APACHE_2_SHA256 = "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4"  # canonical text
SPEC_FIELDS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
SKIP_DIRS = {".git", "__pycache__", "_fixtures", "dist", ".venv", "venv"}
TEXT_SUFFIXES = (".md", ".py", ".txt", ".yml", ".yaml", ".json", ".toml", ".cfg", ".ini", ".ps1",
                 ".cmd", ".bat", ".sh", "")


def parse_frontmatter(text):
    """Minimal YAML subset used by SKILL.md: scalars and one level of nested string maps."""
    if not text.startswith("---\n"):
        raise AssertionError("SKILL.md must start with '---' frontmatter")
    block, _, body = text[4:].partition("\n---\n")
    data, current = {}, None
    for raw in block.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        m = re.match(r"^(\s*)([A-Za-z0-9_-]+):\s*(.*)$", raw)
        if not m:
            raise AssertionError(f"unparseable frontmatter line: {raw!r}")
        indent, key, value = m.groups()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if indent:
            if current is None:
                raise AssertionError(f"indented key without a parent: {raw!r}")
            data[current][key] = value
        elif value == "":
            data[key], current = {}, key
        else:
            data[key], current = value, None
    return data, body


def repo_files():
    for dirpath, dirnames, filenames in os.walk(REPO_ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS
                       and not re.search(r"\.(installing|previous)-\d+$", d)]
        for name in filenames:
            yield os.path.join(dirpath, name)


def text_files():
    for path in repo_files():
        name = os.path.basename(path)
        if name in ("LICENSE", "NOTICE") or os.path.splitext(name)[1].lower() in TEXT_SUFFIXES:
            with open(path, "rb") as fh:
                data = fh.read()
            if b"\x00" not in data:
                yield path, data.decode("utf-8")


class TestSkillFormat(unittest.TestCase):
    """Rules from the Agent Skills specification (https://agentskills.io/specification)."""

    @classmethod
    def setUpClass(cls):
        with open(SKILL_MD, encoding="utf-8") as fh:
            cls.text = fh.read()
        cls.meta, cls.body = parse_frontmatter(cls.text)

    def test_only_known_fields(self):
        self.assertLessEqual(set(self.meta), SPEC_FIELDS)

    def test_name(self):
        name = self.meta["name"]
        self.assertRegex(name, r"^[a-z0-9]+(-[a-z0-9]+)*$")
        self.assertLessEqual(len(name), 64)
        self.assertEqual(name, os.path.basename(SKILL_DIR), "name must match the folder name")

    def test_description(self):
        desc = self.meta["description"]
        self.assertTrue(1 <= len(desc) <= 1024, len(desc))
        self.assertIn("Use when", desc, "description should say when to use the skill")
        self.assertNotRegex(desc, r"[<>]", "angle brackets can be mistaken for markup")

    def test_optional_fields(self):
        self.assertEqual(self.meta["license"], "Apache-2.0")
        self.assertLessEqual(len(self.meta["compatibility"]), 500)
        self.assertIsInstance(self.meta["metadata"], dict)
        self.assertTrue(all(isinstance(v, str) for v in self.meta["metadata"].values()))

    def test_body_is_concise(self):
        self.assertLess(len(self.body.splitlines()), 500)

    def test_relative_links_resolve_and_every_reference_is_linked(self):
        links = re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", self.body)
        local = [link for link in links if not re.match(r"^[a-z]+:", link)]
        for link in local:
            with self.subTest(link=link):
                self.assertTrue(os.path.exists(os.path.join(SKILL_DIR, link)), link)
        for name in sorted(os.listdir(os.path.join(SKILL_DIR, "references"))):
            self.assertIn(f"references/{name}", local, f"SKILL.md does not link references/{name}")

    def test_skill_folder_contains_only_distributable_files(self):
        files = set()
        for dirpath, dirnames, filenames in os.walk(SKILL_DIR):
            dirnames[:] = [d for d in dirnames if d != "__pycache__"]
            for n in filenames:
                files.add(os.path.relpath(os.path.join(dirpath, n), SKILL_DIR).replace(os.sep, "/"))
        allowed = re.compile(r"^(SKILL\.md|LICENSE\.txt|scripts/[\w-]+\.py|references/[\w-]+\.md)$")
        self.assertEqual(sorted(f for f in files if not allowed.match(f)), [])
        self.assertIn("scripts/everything_search.py", files)


class TestVersionAndLicence(unittest.TestCase):
    def test_versions_agree(self):
        spec = importlib.util.spec_from_file_location(
            "build_release", os.path.join(REPO_ROOT, "tools", "build_release.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        found = mod.versions()
        self.assertEqual(len(set(found.values())), 1, found)
        self.assertEqual(found["scripts/everything_search.py"], load_core().__version__)
        self.assertRegex(load_core().__version__, r"^\d+\.\d+\.\d+$")

    def test_release_archive_is_reproducible_and_complete(self):
        import tempfile
        import zipfile
        spec = importlib.util.spec_from_file_location(
            "build_release", os.path.join(REPO_ROOT, "tools", "build_release.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as tmp:
            first = mod.build(os.path.join(tmp, "a"))
            second = mod.build(os.path.join(tmp, "b"))
            with open(first, "rb") as fa, open(second, "rb") as fb:
                self.assertEqual(fa.read(), fb.read(), "archive is not byte-reproducible")
            with zipfile.ZipFile(first) as zf:
                infos = zf.infolist()
                names = sorted(i.filename for i in infos)
        expected = sorted("everything-search/" + os.path.relpath(p, SKILL_DIR).replace(os.sep, "/")
                          for p in mod.skill_files())
        self.assertEqual(names, expected)
        self.assertIn("everything-search/SKILL.md", names)
        # stored entries: no dependence on the local zlib build
        self.assertTrue(all(i.compress_type == zipfile.ZIP_STORED for i in infos))

    def test_licence_files_are_the_unmodified_apache_2_text(self):
        for path in (os.path.join(REPO_ROOT, "LICENSE"), os.path.join(SKILL_DIR, "LICENSE.txt")):
            with open(path, "rb") as fh:
                self.assertEqual(hashlib.sha256(fh.read()).hexdigest(), APACHE_2_SHA256, path)

    def test_notice_and_readme_name_the_licence(self):
        for name in ("NOTICE", "README.md"):
            with open(os.path.join(REPO_ROOT, name), encoding="utf-8") as fh:
                self.assertIn("Apache License, Version 2.0", fh.read(), name)

    def test_every_source_file_has_an_spdx_header(self):
        for path in repo_files():
            if path.endswith((".py", ".yml")):
                with self.subTest(path=os.path.relpath(path, REPO_ROOT)):
                    with open(path, encoding="utf-8") as fh:
                        head = fh.read(400)
                    self.assertIn("SPDX-License-Identifier: Apache-2.0", head)

    def test_no_other_licence_is_claimed(self):
        for path, text in text_files():
            if os.path.basename(path) in ("LICENSE", "LICENSE.txt") or os.path.abspath(path) == TestPrivacy.SELF:
                continue
            with self.subTest(path=os.path.relpath(path, REPO_ROOT)):
                self.assertNotRegex(text, r"SPDX-License-Identifier:\s*(?!Apache-2\.0)\S+")
                self.assertNotRegex(text, r"(?i)\b(MIT License|GNU General Public License|BSD [23]-Clause)\b")


class TestPrivacy(unittest.TestCase):
    """Nothing identifying may be published. Patterns are generic on purpose: this file must not
    itself contain the names it guards against."""

    # Generic example locations (lower case, single backslashes). The path regex stops at a space,
    # so "C:\Program Files" is seen as "c:\program".
    ALLOWED_PATH_PREFIXES = (
        "c:\\projects", "c:\\path\\to\\", "c:\\program", "c:\\windows", "c:\\dir", "d:\\dir",
        "d:\\tests\\", "c:\\x\\", "c:\\t\\", "c:\\tmp\\", "c:\\no\\such\\", "c:\\definitely\\not\\here\\",
        "c:\\my", "c:\\users\\you\\", "d:\\a", "x:\\pf",
    )
    SELF = os.path.abspath(__file__)
    USER_DIR = re.compile(r"(?i)(?:[A-Z]:\\Users\\|/Users/|/home/)([^\\/\s\"'`<>]+)")
    DRIVE_PATH = re.compile(r"(?<![\w%])[A-Za-z]:\\[^\s\"'`|)\]]*")
    EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
    SECRETS = re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}"
                         r"|AKIA[0-9A-Z]{16}|xox[abposr]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{30,}"
                         r"|-----BEGIN [A-Z ]*PRIVATE KEY-----)")
    PRIVATE_IP = re.compile(r"\b(?:10|127|192\.168|172\.(?:1[6-9]|2\d|3[01]))(?:\.\d{1,3}){2,3}\b")

    def scan(self, pattern, allow=lambda m: False):
        hits = []
        for path, text in text_files():
            if os.path.abspath(path) == self.SELF:
                continue  # this file holds the patterns themselves
            for m in pattern.finditer(text):
                if not allow(m):
                    line = text.count("\n", 0, m.start()) + 1
                    hits.append(f"{os.path.relpath(path, REPO_ROOT)}:{line}: {m.group(0)[:60]}")
        return hits

    def test_the_scanners_detect_planted_leaks(self):
        sample = r"log at C:\Users\jdoe\notes.txt, mail dev.ops@corp-mail.io, share E:\Work\plan.md"
        self.assertEqual(self.USER_DIR.search(sample).group(1), "jdoe")
        self.assertTrue(self.EMAIL.search(sample))
        paths = [m.group(0).lower() for m in self.DRIVE_PATH.finditer(sample)]
        self.assertIn("e:\\work\\plan.md", paths)
        self.assertFalse(any(p.startswith(self.ALLOWED_PATH_PREFIXES) for p in paths))
        self.assertTrue(self.PRIVATE_IP.search("host 192.168.1.20"))

    def test_no_user_profile_paths(self):
        self.assertEqual(self.scan(self.USER_DIR, lambda m: m.group(1).lower() in ("you", "public")), [])

    def test_only_generic_example_paths(self):
        def generic(m):
            path = m.group(0).replace("\\\\", "\\").lower()
            return path.startswith(self.ALLOWED_PATH_PREFIXES) or path in ("c:\\", "d:\\")
        self.assertEqual(self.scan(self.DRIVE_PATH, generic), [])

    def test_no_email_addresses(self):
        self.assertEqual(self.scan(self.EMAIL, lambda m: m.group(0).lower().endswith(
            ("@example.com", "@example.org", "@users.noreply.github.com"))), [])

    def test_no_secrets_or_private_addresses(self):
        self.assertEqual(self.scan(self.SECRETS), [])
        self.assertEqual(self.scan(self.PRIVATE_IP), [])

    def test_no_development_leftovers(self):
        bad = [os.path.relpath(p, REPO_ROOT) for p in repo_files()
               if re.search(r"(?i)(\.bak|\.orig|\.rej|\.swp|~|\.log|\.tmp)$|_backup|analysis-\d{4}",
                            os.path.basename(p))]
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
