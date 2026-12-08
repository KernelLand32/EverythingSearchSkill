#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 The Everything Search Skill Authors
"""Install, update or verify the everything-search skill in one or more agent skills folders.

The skill is the folder ``skills/everything-search`` of this repository. Installing copies that
whole folder to ``<skills-dir>/everything-search``; updating replaces it (only if the existing
folder is this skill); ``--check`` reports drift without writing anything.

    python tools/install_skill.py --list                         # known agents and their skills dirs
    python tools/install_skill.py --agent claude                 # install for one agent (user scope)
    python tools/install_skill.py --agent claude --agent codex   # several
    python tools/install_skill.py --agent all                    # every known agent that is installed
    python tools/install_skill.py --dest .claude/skills          # any skills directory (e.g. a project)
    python tools/install_skill.py --agent all --check            # verify; exit 1 if any copy differs
    python tools/install_skill.py --agent claude --dry-run       # show what would happen

Nothing is installed unless --agent or --dest is given. Preset folders are used only when the
agent's own config folder already exists (the agent is installed); --dest is always honoured.
Standard library only; works on Windows, macOS and Linux (the skill itself needs Windows).
"""
from __future__ import annotations

import argparse
import filecmp
import json
import os
import shutil
import sys
from typing import Dict, List, Optional, Tuple

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL_NAME = "everything-search"
SOURCE = os.path.join(REPO, "skills", SKILL_NAME)
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "*.tmp", ".DS_Store", "Thumbs.db")

# agent -> (config root that must exist, skills folder relative to it). User-scope locations as
# commonly documented at the time of writing; check your agent's documentation, or use --dest.
PRESETS: Dict[str, Tuple[str, str]] = {
    "claude": ("~/.claude", "skills"),
    "agents": ("~/.agents", "skills"),            # shared cross-agent folder read by several tools
    "codex": ("~/.codex", "skills"),
    "opencode": ("~/.config/opencode", "skills"),
    "copilot": ("~/.copilot", "skills"),
    "cursor": ("~/.cursor", "skills"),
    "gemini": ("~/.gemini", "skills"),
    "windsurf": ("~/.codeium/windsurf", "skills"),
    "cline": ("~/.cline", "skills"),
    "roo": ("~/.roo", "skills"),
    "kiro": ("~/.kiro", "skills"),
    "qoder": ("~/.qoder", "skills"),
    "factory": ("~/.factory", "skills"),
    "continue": ("~/.continue", "skills"),
    "augment": ("~/.augment", "skills"),
    "trae": ("~/.trae", "skills"),
    "junie": ("~/.junie", "skills"),
}


class InstallError(Exception):
    pass


def _files(root: str) -> List[str]:
    """Relative paths of all files under root, skipping the IGNORE patterns."""
    out: List[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        ignored = IGNORE(dirpath, dirnames + filenames)
        dirnames[:] = sorted(d for d in dirnames if d not in ignored)
        for name in sorted(filenames):
            if name not in ignored:
                out.append(os.path.relpath(os.path.join(dirpath, name), root).replace(os.sep, "/"))
    return out


def _is_this_skill(folder: str) -> bool:
    """True if folder holds a SKILL.md whose frontmatter names this skill."""
    path = os.path.join(folder, "SKILL.md")
    if not os.path.isfile(path):
        return False
    with open(path, encoding="utf-8", errors="replace") as fh:
        head = fh.read(4096)
    if not head.startswith("---"):
        return False
    front = head.split("---", 2)[1] if head.count("---") >= 2 else ""
    return any(line.strip() == f"name: {SKILL_NAME}" for line in front.splitlines())


def state_of(target: str) -> str:
    """in-sync | drift | missing | foreign (folder exists but is not this skill)."""
    if not os.path.exists(target):
        return "missing"
    if not os.path.isdir(target) or not _is_this_skill(target):
        return "foreign"
    want, have = _files(SOURCE), _files(target)
    if want != have:
        return "drift"
    _, mismatch, errors = filecmp.cmpfiles(SOURCE, target, want, shallow=False)
    return "drift" if (mismatch or errors) else "in-sync"


def resolve_targets(agents: List[str], dests: List[str]) -> List[Dict[str, str]]:
    """Expand --agent/--dest into target rows, de-duplicated by real path (junctions/symlinks)."""
    rows: List[Dict[str, str]] = []
    names = list(PRESETS) if "all" in agents else agents
    for name in names:
        if name not in PRESETS:
            raise InstallError(f"unknown agent {name!r}; known: {', '.join(PRESETS)}, all")
        root, rel = PRESETS[name]
        root_abs = os.path.normpath(os.path.expanduser(root))
        skills_dir = os.path.join(root_abs, rel)
        row = {"source": f"agent:{name}", "skills_dir": skills_dir,
               "target": os.path.join(skills_dir, SKILL_NAME)}
        if not os.path.isdir(root_abs):
            row["skip"] = f"{root} not found (agent not installed)"
        rows.append(row)
    for dest in dests:
        skills_dir = os.path.abspath(os.path.expanduser(dest))
        if os.path.basename(os.path.normpath(skills_dir)) == SKILL_NAME:
            raise InstallError(f"--dest is the skills directory, not the skill folder: use "
                               f"{os.path.dirname(skills_dir)}")
        rows.append({"source": "dest", "skills_dir": skills_dir,
                     "target": os.path.join(skills_dir, SKILL_NAME)})
    seen: Dict[str, str] = {}
    for row in rows:
        if "skip" in row:
            continue
        key = os.path.normcase(os.path.realpath(row["target"]))
        if key in seen:
            row["skip"] = f"same folder as {seen[key]} (linked)"
        else:
            seen[key] = row["source"]
    return rows


def install_one(target: str, dry_run: bool) -> str:
    """Copy the skill into target atomically-ish; returns the action taken."""
    before = state_of(target)
    if before == "in-sync":
        return "unchanged"
    if before == "foreign":
        raise InstallError(f"{target} exists but is not the {SKILL_NAME} skill; not touching it")
    if dry_run:
        return "would install" if before == "missing" else "would update"
    parent = os.path.dirname(target)
    os.makedirs(parent, exist_ok=True)
    staging = f"{target}.installing-{os.getpid()}"
    backup = f"{target}.previous-{os.getpid()}"
    shutil.rmtree(staging, ignore_errors=True)
    shutil.copytree(SOURCE, staging, ignore=IGNORE)
    try:
        if before == "drift":
            os.replace(target, backup)
        os.replace(staging, target)
    except OSError as exc:
        if os.path.isdir(backup) and not os.path.exists(target):
            os.replace(backup, target)  # roll back
        shutil.rmtree(staging, ignore_errors=True)
        raise InstallError(f"could not replace {target}: {exc} (is a file in it open?)") from exc
    shutil.rmtree(backup, ignore_errors=True)
    return "installed" if before == "missing" else "updated"


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 epilog="Exit codes: 0 ok, 1 drift found (--check) or an install "
                                        "failed, 2 usage error.")
    ap.add_argument("--agent", action="append", default=[], metavar="NAME",
                    help="install for a known agent (repeatable; 'all' = every detected agent)")
    ap.add_argument("--dest", action="append", default=[], metavar="SKILLS_DIR",
                    help="install into this skills directory (repeatable), e.g. .claude/skills")
    ap.add_argument("--check", action="store_true", help="only report whether copies are up to date")
    ap.add_argument("--dry-run", action="store_true", help="show what would change; write nothing")
    ap.add_argument("--list", action="store_true", help="list known agents and their skills folders")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args(argv)

    if not _is_this_skill(SOURCE):
        print(f"install_skill: skill source not found or invalid: {SOURCE}", file=sys.stderr)
        return 2
    if args.list:
        rows = resolve_targets(["all"], [])
        for r in rows:
            if "skip" not in r:
                r["state"] = state_of(r["target"])
            else:  # a linked folder is reported under the agent that saw it first
                r["state"] = "linked" if r["skip"].startswith("same folder") else "agent not found"
        if args.json:
            print(json.dumps(rows, indent=2))
        else:
            for r in rows:
                print(f"  {r['source'][6:]:<9} {r['state']:<16} {r['skills_dir']}")
        return 0
    if not args.agent and not args.dest:
        ap.print_help()
        print("\nNothing to do: pass --agent NAME or --dest SKILLS_DIR (see --list).", file=sys.stderr)
        return 2
    try:
        rows = resolve_targets(args.agent, args.dest)
    except InstallError as exc:
        print(f"install_skill: {exc}", file=sys.stderr)
        return 2

    failed = drift = 0
    for row in rows:
        if "skip" in row:
            row["result"] = "skipped: " + row["skip"]
            continue
        if args.check:
            row["result"] = state_of(row["target"])
            drift += row["result"] != "in-sync"
            continue
        try:
            row["result"] = install_one(row["target"], args.dry_run)
        except (InstallError, OSError) as exc:
            row["result"] = f"FAILED: {exc}"
            failed += 1
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        for row in rows:
            print(f"  [{row['result']}] {row['target']}")
    if args.check and drift:
        print(f"{drift} target(s) missing or out of date; run without --check to install/update.",
              file=sys.stderr)
    return 1 if (failed or (args.check and drift)) else 0


if __name__ == "__main__":
    sys.exit(main())
