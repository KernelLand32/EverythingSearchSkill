# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 The Everything Search Skill Authors
"""Shared, self-contained fixture for the Everything Search test suites.

Creates a uniquely named folder tree with files of KNOWN size and modification time
(plus a Unicode name and a name with spaces), then waits until Everything has indexed it
with matching metadata. Nothing here depends on the contents of any other folder, so the
tests are deterministic (the previous suite broke whenever live log files changed).
"""
import importlib.util
import os
import shutil
import sys
import time
import unittest
import uuid

# Never leave __pycache__ inside the distributable skill folder.
sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
SKILL_DIR = os.path.join(REPO_ROOT, "skills", "everything-search")
CORE_FILE = os.path.join(SKILL_DIR, "scripts", "everything_search.py")
FIXTURE_PARENT = os.path.join(HERE, "_fixtures")


def load_core():
    """Import the single entry point by path (independent of sys.path)."""
    spec = importlib.util.spec_from_file_location("everything_search_under_test", CORE_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_LIVE = None


def live_reason():
    """None when a live Everything is reachable, else a human-readable reason (cached).

    Integration tests call this and skip when Everything is unavailable (e.g. on CI runners).
    Set EVERYTHING_REQUIRE_LIVE=1 to turn the skip into a failure.
    """
    global _LIVE
    if _LIVE is None:
        core = load_core()
        try:
            core.find_es()
            rc, out = core.run_es_raw(["-get-everything-version"], 20)
            _LIVE = "" if rc == 0 else f"es.exe cannot reach Everything (rc {rc})"
        except core.EverythingError as exc:
            _LIVE = str(exc)
    return _LIVE or None


def require_live():
    """Skip (or fail, with EVERYTHING_REQUIRE_LIVE=1) when no live Everything is reachable.

    Raises, so it works both inside a test method and inside setUpClass.
    """
    reason = live_reason()
    if reason:
        if os.environ.get("EVERYTHING_REQUIRE_LIVE") == "1":
            raise AssertionError(f"live Everything required but unavailable: {reason}")
        raise unittest.SkipTest(f"live Everything unavailable: {reason}")


class Fixture:
    def __init__(self):
        self.token = "evt" + uuid.uuid4().hex[:8]
        self.root = os.path.join(FIXTURE_PARENT, "run_" + self.token)
        self.sub = os.path.join(self.root, f"{self.token}_sub")
        now = time.time()
        day = 86400
        # name -> (size_bytes, mtime_epoch)   (None mtime = leave as "now")
        self.files = {
            os.path.join(self.root, f"{self.token}_alpha.txt"): (1024, now - 3 * day),
            os.path.join(self.root, f"{self.token}_beta.md"): (2048, now - 2 * day),
            os.path.join(self.root, f"{self.token}_gamma.log"): (5120, now - 1 * day),
            os.path.join(self.root, f"{self.token} spaced name.md"): (100, now - 4 * day),
            os.path.join(self.root, f"{self.token}_ünïcode-文件.txt"): (10, None),
            os.path.join(self.sub, f"{self.token}_delta.txt"): (50, now - 5 * day),
        }

    # Convenience: the "everything under this folder" query used by real consumers.
    @property
    def folder_query(self):
        return f'path:"{self.root}\\" file:'

    def path(self, suffix):
        for p in self.files:
            if os.path.basename(p).endswith(suffix):
                return p
        raise KeyError(suffix)

    def build(self):
        os.makedirs(self.sub, exist_ok=True)
        for path, (size, mtime) in self.files.items():
            with open(path, "wb") as fh:
                fh.write(b"x" * size)
            if mtime is not None:
                os.utime(path, (mtime, mtime))
        return self

    def wait_indexed(self, core, timeout=60.0):
        """Block until Everything reports every fixture file with the right size/mtime."""
        deadline = time.monotonic() + timeout
        last = "nothing indexed yet"
        while time.monotonic() < deadline:
            try:
                rows = core.search(self.folder_query, max_results=0, fmt="json",
                                   columns=["size", "date-modified"], autostart=False)
            except core.EverythingError as exc:
                last = f"search error: {exc}"
                time.sleep(0.5)
                continue
            seen = {os.path.normcase(r["filename"]): r for r in rows}
            ok = True
            for path in self.files:
                row = seen.get(os.path.normcase(path))
                if not row:
                    ok, last = False, f"not indexed yet: {path}"
                    break
                st = os.stat(path)
                if int(row.get("size", -1)) != st.st_size:
                    ok, last = False, f"size not updated yet: {path}"
                    break
                stamp = row.get("date_modified")
                if not stamp:
                    ok, last = False, "Everything returned no date_modified (not indexed?)"
                    break
                import datetime as dt
                epoch = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
                if abs(epoch - st.st_mtime) > 2:
                    ok, last = False, f"mtime not updated yet: {path}"
                    break
            if ok:
                return
            time.sleep(0.5)
        raise AssertionError(f"Everything did not index the test fixtures in {timeout:g}s: {last}")

    def cleanup(self):
        shutil.rmtree(self.root, ignore_errors=True)
        try:  # remove the parent only if empty
            os.rmdir(FIXTURE_PARENT)
        except OSError:
            pass
