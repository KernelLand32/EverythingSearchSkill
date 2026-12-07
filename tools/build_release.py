#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 The Everything Search Skill Authors
"""Build a reproducible release archive of the skill: dist/everything-search-<version>.zip.

The archive contains only the installable skill folder (``everything-search/SKILL.md`` at its top
level, plus scripts/, references/ and LICENSE.txt). It refuses to build when the version in the
helper, SKILL.md and CHANGELOG.md disagree.

    python tools/build_release.py              # -> dist/everything-search-<version>.zip
    python tools/build_release.py --out DIR    # write the archive into DIR instead
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
import zipfile
from typing import Dict, List, Optional

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL_NAME = "everything-search"
SKILL_DIR = os.path.join(REPO, "skills", SKILL_NAME)
FIXED_TIME = (2026, 1, 1, 0, 0, 0)  # constant timestamps make the archive byte-reproducible
# Stored, not deflated: compressed bytes depend on the zlib build (Python 3.14 on Windows ships
# zlib-ng), which would make the archive differ between machines. The skill is only ~100 KB.
SKIP_DIRS = {"__pycache__"}
SKIP_SUFFIXES = (".pyc", ".tmp")


def versions() -> Dict[str, Optional[str]]:
    """The version as stated by each of the three sources."""
    def grab(path: str, pattern: str) -> Optional[str]:
        with open(path, encoding="utf-8") as fh:
            m = re.search(pattern, fh.read(), re.M)
        return m.group(1) if m else None

    return {
        "scripts/everything_search.py": grab(os.path.join(SKILL_DIR, "scripts", "everything_search.py"),
                                             r'^__version__ = "([^"]+)"'),
        "SKILL.md metadata.version": grab(os.path.join(SKILL_DIR, "SKILL.md"),
                                          r'^\s+version:\s*"?([0-9][^"\s]*)"?\s*$'),
        "CHANGELOG.md": grab(os.path.join(REPO, "CHANGELOG.md"), r"^## \[?(\d+\.\d+\.\d+[^\]\s]*)"),
    }


def skill_files() -> List[str]:
    out: List[str] = []
    for dirpath, dirnames, filenames in os.walk(SKILL_DIR):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            if not name.endswith(SKIP_SUFFIXES):
                out.append(os.path.join(dirpath, name))
    return out


def build(out_dir: str) -> str:
    found = versions()
    if len(set(found.values())) != 1 or None in found.values():
        raise SystemExit("build_release: version mismatch: "
                         + ", ".join(f"{k}={v}" for k, v in found.items()))
    version = next(iter(found.values()))
    os.makedirs(out_dir, exist_ok=True)
    target = os.path.join(out_dir, f"{SKILL_NAME}-{version}.zip")
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_STORED) as zf:
        for path in skill_files():
            arc = SKILL_NAME + "/" + os.path.relpath(path, SKILL_DIR).replace(os.sep, "/")
            info = zipfile.ZipInfo(arc, date_time=FIXED_TIME)
            info.compress_type = zipfile.ZIP_STORED
            info.external_attr = 0o644 << 16
            with open(path, "rb") as fh:
                zf.writestr(info, fh.read())
    return target


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default=os.path.join(REPO, "dist"), help="output folder (default: dist/)")
    args = ap.parse_args(argv)
    target = build(os.path.abspath(args.out))
    with open(target, "rb") as fh:
        digest = hashlib.sha256(fh.read()).hexdigest()
    print(f"{target}\nsha256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
