# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 The Everything Search Skill Authors
"""Test suite for the helper script (skills/everything-search/scripts/everything_search.py).

Run all suites (from the repository root):   python -m unittest discover -s tests -v
Run this one:                                python tests/test_everything_search.py -v

Part 1 (Unit) needs no Everything. Part 2 (Integration) builds a throw-away fixture tree and
waits for Everything to index it. Part 3 (CLI) drives the script as a subprocess.
Parts 2 and 3 are skipped when no live Everything is reachable (EVERYTHING_REQUIRE_LIVE=1 makes
that a failure).
"""
import datetime as dt
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _fixture import CORE_FILE, Fixture, load_core, require_live  # noqa: E402

# A developer's own default instance must not leak into the tests.
os.environ.pop("EVERYTHING_INSTANCE", None)
core = load_core()


# --------------------------------------------------------------------------- #
# Part 1 - unit tests (no Everything required)
# --------------------------------------------------------------------------- #
class TestQueryValidation(unittest.TestCase):
    def test_accepts_real_world_queries(self):
        for q in [
            r"C:\Projects\demo\ *.md !path:node_modules !path:.git",
            r'path:"D:\a b\" file:',                  # consumer pattern: backslash before a quote
            r'exact:"Usage-Instructions.md"',
            "harness | delegate", "ext:json;yaml size:>1mb dm:today",
            r"regex:app_debug.*\.log\.\d+", '"-quoted-dash"', "!-foo", "ünï 文件",
        ]:
            with self.subTest(q=q):
                self.assertEqual(core.validate_query(q), q.strip())

    def test_rejects_option_injection(self):
        for q in ["-reindex", "foo -exit", "  -save-db", "/ad", "foo /a-d", "foo\t-n 5",
                  "a -set-run-count x 0"]:
            with self.subTest(q=q):
                with self.assertRaises(core.QueryError):
                    core.validate_query(q)

    def test_rejects_empty_and_control_chars(self):
        for q in ["", "   ", "foo\nbar", "foo\x00bar"]:
            with self.subTest(q=repr(q)):
                with self.assertRaises(core.QueryError):
                    core.validate_query(q)

    def test_query_error_is_a_value_error(self):
        self.assertTrue(issubclass(core.QueryError, ValueError))


class TestInstanceValidation(unittest.TestCase):
    """--instance is spliced into es.exe's raw command line, like the query (analysis H-1)."""

    def test_accepts_real_instance_names(self):
        for name in ["1.5a", "no_such_instance", "my-instance", "Inst.2"]:
            with self.subTest(name=name):
                self.assertEqual(core.validate_instance(name), name)
        self.assertIsNone(core.validate_instance(None))
        self.assertIsNone(core.validate_instance(""))

    def test_rejects_option_smuggling(self):
        for bad in ["x -reindex", "x\t-exit", '"x" -save-db', "-reindex", "/ad", "a\nb"]:
            with self.subTest(bad=repr(bad)):
                with self.assertRaises(core.QueryError):
                    core.validate_instance(bad)

    def test_search_and_count_validate_before_running(self):
        with self.assertRaises(core.QueryError):
            core.search("foo", instance="x -get-everything-version", autostart=False)
        with self.assertRaises(core.QueryError):
            core.count("foo", instance="x -get-everything-version")


class TestSortAndColumns(unittest.TestCase):
    def test_sort_normalisation(self):
        # Direction is always explicit (es.exe's own default differs per field).
        self.assertEqual(core.normalize_sort("size"), "size-ascending")
        self.assertEqual(core.normalize_sort("size", True), "size-descending")
        self.assertEqual(core.normalize_sort("Date_Modified", True), "date-modified-descending")
        self.assertEqual(core.normalize_sort("date"), "date-modified-ascending")
        self.assertEqual(core.normalize_sort("ext"), "extension-ascending")
        self.assertEqual(core.normalize_sort("name-ascending"), "name-ascending")
        self.assertEqual(core.normalize_sort("size-descending"), "size-descending")

    def test_sort_rejects_unknown(self):
        for bad in ["bogus", "", "sizee", "-sort"]:
            with self.subTest(bad=bad):
                with self.assertRaises(core.QueryError):
                    core.normalize_sort(bad)

    def test_columns(self):
        self.assertEqual(core._normalize_columns("size, dm"), ["-size", "-date-modified"])
        self.assertEqual(core._normalize_columns(["ext", "ext"]), ["-extension"])
        with self.assertRaises(core.QueryError):
            core._normalize_columns("nonsense")


class TestCommandBuilding(unittest.TestCase):
    def _cmd(self, query, **kw):
        base = dict(max_results=50, offset=0, files_only=False, folders_only=False, sort=None,
                    sort_descending=False, columns=[], regex=False, case=False, whole_word=False,
                    match_path=False, instance=None, es_args=(), extra="")
        base.update(kw)
        return core._build_search_cmd(r"C:\x\es.exe", query, r"C:\t\r.txt", "text", **base)

    def test_query_is_appended_raw_never_requoted(self):
        # es.exe returns nothing for a re-quoted multi-term argument (verified), so the query
        # must be the verbatim tail of the command line.
        q = r'C:\Projects\demo\ *.md !path:node_modules path:"D:\a b\" file:'
        self.assertTrue(self._cmd(q).endswith(" " + q))

    def test_paths_are_quoted_and_flags_present(self):
        cmd = self._cmd("foo", files_only=True, sort="size-descending", regex=True)
        self.assertTrue(cmd.startswith('"C:\\x\\es.exe" -export-txt "C:\\t\\r.txt"'))
        for part in ["-n 50", "/a-d", "-sort size-descending", "-regex"]:
            self.assertIn(part, cmd)

    def test_unlimited_omits_n(self):
        self.assertNotIn(" -n ", self._cmd("foo", max_results=0))

    def test_paging_uses_viewport_options_never_n_with_o(self):
        # es.exe 1.1.0.37: "-n 5 -o 10" returns NOTHING (-n is an end index); only the
        # viewport options page correctly.
        cmd = self._cmd("foo", max_results=5, offset=10)
        self.assertIn("-viewport-offset 10 -viewport-count 5", cmd)
        self.assertNotIn(" -n ", cmd)
        self.assertNotIn(" -o ", cmd)
        self.assertNotIn("-viewport-count", self._cmd("foo", max_results=0, offset=10))

    def test_csv_with_columns_requests_iso_dates(self):
        cmd = core._build_search_cmd(r"C:\x\es.exe", "foo", r"C:\t\r.csv", "csv", max_results=1,
                                     offset=0, files_only=False, folders_only=False, sort=None,
                                     sort_descending=False, columns=["-size"], regex=False,
                                     case=False, whole_word=False, match_path=False,
                                     instance=None, es_args=(), extra="")
        self.assertIn("-date-format 3", cmd)  # ISO-8601 UTC, same as the JSON output


class TestFiletime(unittest.TestCase):
    def test_known_values(self):
        self.assertEqual(core._filetime_to_iso(116444736000000000), "1970-01-01T00:00:00Z")
        self.assertEqual(core._filetime_to_iso(125911584000000000), "2000-01-01T00:00:00Z")

    def test_json_rows_normalised_only_for_date_keys(self):
        rows = core._normalize_json_rows([{"filename": "a", "size": 5, "date_modified": 125911584000000000}])
        self.assertEqual(rows[0]["date_modified"], "2000-01-01T00:00:00Z")
        self.assertEqual(rows[0]["size"], 5)


class TestLocating(unittest.TestCase):
    def test_env_override_must_exist(self):
        old = os.environ.get(core.ENV_ES)
        os.environ[core.ENV_ES] = r"C:\definitely\not\here\es.exe"
        try:
            with self.assertRaises(core.EsNotFoundError):
                core.find_es()
        finally:
            if old is None:
                os.environ.pop(core.ENV_ES, None)
            else:
                os.environ[core.ENV_ES] = old

    def test_exit_codes_are_distinct_and_stable(self):
        codes = {c.__name__: c.exit_code for c in
                 (core.QueryError, core.EsNotFoundError, core.EverythingNotRunningError,
                  core.EsTimeoutError)}
        self.assertEqual(codes, {"QueryError": 2, "EsNotFoundError": 3,
                                 "EverythingNotRunningError": 4, "EsTimeoutError": 5})

    def test_candidates_come_from_the_environment_not_fixed_folders(self):
        with mock.patch.dict(os.environ, {"ProgramW6432": r"X:\PF", "ProgramFiles": r"X:\PF",
                                          "ProgramFiles(x86)": r"X:\PF86"}):
            es = core._es_candidates()
            engines = core._engine_candidates()
        self.assertIn(os.path.join(r"X:\PF", "Everything", "es.exe"), es)
        self.assertIn(os.path.join(r"X:\PF86", "Everything", "es.exe"), es)
        self.assertIn(os.path.join(r"X:\PF", "Everything", "Everything.exe"), engines)
        self.assertEqual(len(es), len(set(es)), "duplicate Program Files entries were not collapsed")
        for path in es + engines:
            self.assertTrue(path.startswith(("X:\\PF\\", "X:\\PF86\\")), path)

    def test_non_windows_gives_a_clear_error(self):
        with mock.patch.object(core.os, "name", "posix"):
            with self.assertRaises(core.EsNotFoundError) as ctx:
                core.find_es()
        self.assertIn("Windows-only", str(ctx.exception))


class TestEverything15Alpha(unittest.TestCase):
    """The 1.5 alpha layout (``Everything 1.5a`` folder, ``Everything64.exe``, instance ``1.5a``),
    simulated: a fake Program Files tree and canned tasklist output. No real install needed."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="es_pf_")
        self.alpha = os.path.join(self.tmp, "Everything 1.5a")
        os.makedirs(self.alpha)
        for name in ("es.exe", "Everything64.exe"):
            with open(os.path.join(self.alpha, name), "wb") as fh:
                fh.write(b"MZ")
        self.env = {"ProgramW6432": self.tmp, "ProgramFiles": self.tmp,
                    "ProgramFiles(x86)": os.path.join(self.tmp, "x86")}

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_alpha_es_and_engine_are_discovered(self):
        with mock.patch.dict(os.environ, self.env):
            os.environ.pop(core.ENV_ES, None)
            os.environ.pop(core.ENV_ENGINE, None)
            with mock.patch.object(core, "ES_CANDIDATES", tuple(core._es_candidates())), \
                    mock.patch.object(core, "ENGINE_CANDIDATES", tuple(core._engine_candidates())):
                self.assertEqual(core.find_es(), os.path.join(self.alpha, "es.exe"))
                self.assertEqual(core.find_everything_exe(), os.path.join(self.alpha, "Everything64.exe"))

    def _engine_running_with(self, stdout, rc=0):
        fake = mock.Mock(returncode=rc, stdout=stdout)
        with mock.patch.object(core.subprocess, "run", return_value=fake) as run:
            result = core._engine_running()
        self.assertIn("IMAGENAME eq Everything*", run.call_args[0][0])
        return result

    def test_engine_detection_recognises_both_process_names(self):
        self.assertTrue(self._engine_running_with(b'"Everything64.exe","4242","Console","1","90,000 K"\r\n'))
        self.assertTrue(self._engine_running_with(b'"Everything.exe","4242","Services","0","2,000 K"\r\n'))
        # tasklist prints an INFO line (rc 0) when nothing matches the filter
        self.assertFalse(self._engine_running_with(b"INFO: No tasks are running which match the specified criteria.\r\n"))
        self.assertFalse(self._engine_running_with(b'"EverythingElse.exe","1","Console","1","1 K"\r\n'))
        self.assertIsNone(self._engine_running_with(b"", rc=1))

    def test_running_alpha_engine_is_never_started_twice(self):
        # rc 8 with the alpha engine already running must raise, not auto-start another engine.
        with mock.patch.object(core, "_invoke", return_value=(8, "", "direct")), \
                mock.patch.object(core, "_engine_running", return_value=True), \
                mock.patch.object(core, "_start_engine") as start:
            with self.assertRaises(core.EverythingNotRunningError):
                core._execute("es.exe", lambda extra: "es.exe x", 5, "auto", autostart=True)
        start.assert_not_called()


class TestRawArguments(unittest.TestCase):
    def test_raw_keeps_a_spaced_argument_together(self):
        captured = {}

        def fake(args, timeout, mode):
            captured["args"] = list(args)
            return 0, "123"

        with mock.patch.object(core, "run_es_raw", fake), \
                mock.patch("sys.stdout", new_callable=io.StringIO):
            rc = core.main(["raw", "-get-folder-size", r"C:\My Folder\sub", "-n", '"pre quoted"'])
        self.assertEqual(rc, 0)
        self.assertEqual(captured["args"],
                         ["-get-folder-size", r'"C:\My Folder\sub"', "-n", '"pre quoted"'])


class TestDefaultInstance(unittest.TestCase):
    def test_env_supplies_the_default_and_explicit_values_win(self):
        with mock.patch.dict(os.environ, {core.ENV_INSTANCE: "1.5a"}):
            self.assertEqual(core.validate_instance(None), "1.5a")
            self.assertEqual(core.validate_instance("other"), "other")
            self.assertIsNone(core.validate_instance(""))  # explicit "" ignores the variable
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(core.ENV_INSTANCE, None)
            self.assertIsNone(core.validate_instance(None))

    def test_env_value_is_validated_like_the_flag(self):
        with mock.patch.dict(os.environ, {core.ENV_INSTANCE: "x -reindex"}):
            with self.assertRaises(core.QueryError):
                core.validate_instance(None)
            with self.assertRaises(core.QueryError):
                core.search("foo", autostart=False)

    def test_env_instance_reaches_the_command_line(self):
        with mock.patch.dict(os.environ, {core.ENV_INSTANCE: "1.5a"}):
            inst = core.validate_instance(None)
        cmd = core._build_search_cmd(r"C:\x\es.exe", "foo", r"C:\t\r.txt", "text", max_results=5,
                                     offset=0, files_only=False, folders_only=False, sort=None,
                                     sort_descending=False, columns=[], regex=False, case=False,
                                     whole_word=False, match_path=False, instance=inst,
                                     es_args=(), extra="")
        self.assertIn("-instance 1.5a", cmd)


class TestDiagnosticsQuoting(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "PowerShell diagnostics are Windows-only")
    def test_file_versions_survives_a_single_quote_in_the_path(self):
        # Paths are embedded in a PowerShell command; an unescaped ' used to break the script.
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "it's here.txt")
            with open(path, "w") as fh:
                fh.write("x")
            versions = core._file_versions([path])
        self.assertIn(path, versions)


# --------------------------------------------------------------------------- #
# Part 2 - integration tests (real Everything, throw-away fixture)
# --------------------------------------------------------------------------- #
class IntegrationBase(unittest.TestCase):
    fx = None

    @classmethod
    def setUpClass(cls):
        require_live()
        cls.fx = Fixture().build()
        try:
            cls.fx.wait_indexed(core)
        except Exception:
            cls.fx.cleanup()
            raise

    @classmethod
    def tearDownClass(cls):
        if cls.fx:
            cls.fx.cleanup()

    # helpers
    def names(self, results):
        return [os.path.basename(r.rstrip("\\")) for r in results]

    def tok(self, suffix):
        return f"{self.fx.token}{suffix}"


class TestSearchBasics(IntegrationBase):
    def test_find_everything_under_folder_consumer_pattern(self):
        res = core.search(self.fx.folder_query, max_results=0)
        self.assertEqual({os.path.normcase(r) for r in res},
                         {os.path.normcase(p) for p in self.fx.files})

    def test_unlimited_vs_limited(self):
        self.assertEqual(len(core.search(self.fx.folder_query, max_results=0)), 6)
        self.assertEqual(len(core.search(self.fx.folder_query, max_results=2)), 2)

    def test_files_only_and_folders_only_are_exclusive(self):
        q = f"{self.fx.token}"
        files = core.search(q, files_only=True, max_results=0)
        folders = core.search(q, folders_only=True, max_results=0)
        self.assertTrue(files and all(os.path.isfile(f) for f in files))
        self.assertTrue(folders and all(os.path.isdir(f) for f in folders))
        with self.assertRaises(core.QueryError):
            core.search(q, files_only=True, folders_only=True)

    def test_extension_or_not_and_regex(self):
        t = self.fx.token
        md = core.search(f'ext:md {t}', max_results=0)
        self.assertEqual(sorted(self.names(md)), sorted([f"{t}_beta.md", f"{t} spaced name.md"]))
        # Grouping in Everything is <...>, not (...); OR binds looser than the implicit AND.
        either = core.search(f"{t} <ext:log|ext:md>", max_results=0, files_only=True)
        self.assertEqual(len(either), 3)
        self.assertEqual(len(core.search(f"{t} ext:log;md", max_results=0, files_only=True)), 3)
        not_txt = core.search(f"{t} !ext:txt", max_results=0, files_only=True)
        self.assertFalse(any(r.endswith(".txt") for r in not_txt))
        rx = core.search(rf"regex:{t}_(alpha|gamma)\.", max_results=0, regex=False)
        self.assertEqual(sorted(self.names(rx)), sorted([f"{t}_alpha.txt", f"{t}_gamma.log"]))

    def test_size_filter(self):
        res = core.search(f"{self.fx.token} size:>3kb", max_results=0, files_only=True)
        self.assertEqual(self.names(res), [f"{self.fx.token}_gamma.log"])

    def test_date_filter_today_matches_only_fresh_file(self):
        res = core.search(f"{self.fx.token} dm:today", max_results=0, files_only=True)
        self.assertTrue(any("ünïcode" in r for r in res), res)
        self.assertFalse(any(r.endswith("_gamma.log") for r in res))

    def test_unicode_and_spaces_round_trip(self):
        res = core.search(f"{self.fx.token}_ünïcode-文件.txt", max_results=5)
        self.assertEqual(len(res), 1)
        self.assertTrue(os.path.exists(res[0]), res[0])
        spaced = core.search(f'"{self.fx.token} spaced name.md"', max_results=5)
        self.assertEqual(len(spaced), 1)

    def test_no_match_is_empty_not_error(self):
        self.assertEqual(core.search("zzz_no_such_file_qqq_123.nope"), [])
        self.assertEqual(core.search("zzz_no_such_file_qqq_123.nope", fmt="json"), [])
        csv_text = core.search("zzz_no_such_file_qqq_123.nope", fmt="csv")
        self.assertEqual(csv_text.strip().splitlines(), ["Filename"])  # header only

    def test_match_path_and_whole_word_flags(self):
        res = core.search(f"{self.fx.token}_sub {self.fx.token}_delta", match_path=True, max_results=0)
        self.assertTrue(any(r.endswith("_delta.txt") for r in res))
        self.assertEqual(core.search(f"{self.fx.token}_alph", whole_word=True, max_results=0), [])

    def test_case_sensitive_flag(self):
        upper = f"{self.fx.token.upper()}_alpha.txt"
        self.assertTrue(core.search(upper, max_results=5))
        self.assertEqual(core.search(upper, case=True, max_results=5), [])


class TestSortingAndPaging(IntegrationBase):
    def _order(self, **kw):
        res = core.search(self.fx.folder_query, max_results=0, **kw)
        return [os.path.basename(r) for r in res]

    def test_sort_size_descending_and_ascending(self):
        t = self.fx.token
        desc = self._order(sort="size", sort_descending=True)
        self.assertEqual(desc, [f"{t}_gamma.log", f"{t}_beta.md", f"{t}_alpha.txt",
                                f"{t} spaced name.md", f"{t}_delta.txt", f"{t}_ünïcode-文件.txt"])
        self.assertEqual(self._order(sort="size"), list(reversed(desc)))

    def test_sort_date_modified_both_directions(self):
        t = self.fx.token
        asc = self._order(sort="date-modified")
        self.assertEqual(asc, [f"{t}_delta.txt", f"{t} spaced name.md", f"{t}_alpha.txt",
                               f"{t}_beta.md", f"{t}_gamma.log", f"{t}_ünïcode-文件.txt"])
        self.assertEqual(self._order(sort="date", sort_descending=True), list(reversed(asc)))

    def test_offset_paging_partitions_the_result(self):
        full = core.search(self.fx.folder_query, max_results=0, sort="name")
        page1 = core.search(self.fx.folder_query, max_results=4, offset=0, sort="name")
        page2 = core.search(self.fx.folder_query, max_results=4, offset=4, sort="name")
        self.assertEqual(len(page1), 4)
        self.assertEqual(len(page2), 2)
        self.assertEqual(page1 + page2, full)

    def test_offset_window_in_the_middle(self):
        full = core.search(self.fx.folder_query, max_results=0, sort="name")
        self.assertEqual(core.search(self.fx.folder_query, max_results=2, offset=2, sort="name"),
                         full[2:4])
        self.assertEqual(core.search(self.fx.folder_query, max_results=0, offset=3, sort="name"),
                         full[3:])
        self.assertEqual(core.search(self.fx.folder_query, max_results=5, offset=99, sort="name"), [])


class TestStructuredOutput(IntegrationBase):
    def test_json_default_has_filename_only(self):
        rows = core.search(self.fx.folder_query, max_results=0, fmt="json")
        self.assertEqual(len(rows), 6)
        self.assertTrue(all(set(r) == {"filename"} for r in rows))

    def test_legacy_json_mode_flag(self):
        rows = core.search(self.fx.folder_query, max_results=0, json_mode=True)
        self.assertIsInstance(rows, list)
        self.assertTrue(all(os.path.exists(r["filename"]) for r in rows))

    def test_json_columns_match_the_disk(self):
        rows = core.search(self.fx.folder_query, max_results=0, fmt="json",
                           columns=["size", "date-modified"])
        for row in rows:
            st = os.stat(row["filename"])
            self.assertEqual(row["size"], st.st_size)
            when = dt.datetime.fromisoformat(row["date_modified"].replace("Z", "+00:00"))
            self.assertLess(abs(when.timestamp() - st.st_mtime), 2.5, row)

    def test_csv_has_header_and_rows(self):
        text = core.search(self.fx.folder_query, max_results=0, fmt="csv", columns="size")
        lines = text.strip().splitlines()
        self.assertEqual(len(lines), 7)
        self.assertIn("Filename", lines[0])
        self.assertIn("Size", lines[0])

    def test_csv_and_json_dates_agree_in_utc(self):
        import csv
        import io
        as_json = {os.path.normcase(r["filename"]): r["date_modified"] for r in core.search(
            self.fx.folder_query, max_results=0, fmt="json", columns="dm")}
        text = core.search(self.fx.folder_query, max_results=0, fmt="csv", columns="dm")
        rows = list(csv.DictReader(io.StringIO(text)))
        self.assertEqual(len(rows), 6)
        for row in rows:
            iso_json = as_json[os.path.normcase(row["Filename"])]
            # fromisoformat() accepts a trailing "Z" only from Python 3.11 on.
            csv_dt = dt.datetime.fromisoformat(row["Date Modified"].replace("Z", "")).replace(
                tzinfo=dt.timezone.utc)
            json_dt = dt.datetime.fromisoformat(iso_json.replace("Z", "+00:00"))
            self.assertLess(abs((csv_dt - json_dt).total_seconds()), 1.5, (row, iso_json))

    def test_columns_with_text_format_is_rejected(self):
        with self.assertRaises(core.QueryError):
            core.search("foo", columns="size")


class TestMatchModes(IntegrationBase):
    def test_regex_flag_without_prefix(self):
        res = core.search(rf"^{self.fx.token}_(alpha|gamma)\.", regex=True, max_results=0)
        self.assertEqual(sorted(os.path.basename(r) for r in res),
                         sorted([f"{self.fx.token}_alpha.txt", f"{self.fx.token}_gamma.log"]))

    def test_folders_end_with_backslash_in_text_output(self):
        folders = core.search(f"{self.fx.token}_sub", folders_only=True, max_results=0)
        self.assertTrue(folders and all(f.endswith("\\") for f in folders), folders)


class TestCount(IntegrationBase):
    def test_count_matches_search(self):
        self.assertEqual(core.count(self.fx.folder_query), 6)
        self.assertEqual(core.count(f"{self.fx.token} ext:md"), 2)
        self.assertEqual(core.count("zzz_no_such_file_qqq_123.nope"), 0)


class TestErrorHandling(unittest.TestCase):
    """Failures must be loud. The old wrappers returned an empty result for all of these."""

    NEEDS_LIVE = {"test_es_side_error_surfaces_code_and_message",
                  "test_explicit_bridge_mode_does_not_change_later_auto_calls",
                  "test_bridge_errors_fall_back_to_documented_meaning",
                  "test_unreachable_instance_is_error_4_semantics", "test_timeout_raises",
                  "test_quoted_option_text_is_searched_not_executed"}

    def setUp(self):
        if self._testMethodName in self.NEEDS_LIVE:
            require_live()

    def test_bad_sort_raises_before_running(self):
        with self.assertRaises(core.QueryError):
            core.search("foo", sort="bogus")

    def test_option_injection_never_reaches_es(self):
        with self.assertRaises(core.QueryError):
            core.search("-reindex")

    def test_es_side_error_surfaces_code_and_message(self):
        with self.assertRaises(core.EsCommandError) as ctx:
            core.search("foo", es_args=["-definitely-not-an-option"], mode="direct")
        self.assertEqual(ctx.exception.returncode, 6)
        self.assertIn("Unknown switch", str(ctx.exception))

    def test_explicit_bridge_mode_does_not_change_later_auto_calls(self):
        core._learned_mode.clear()
        try:
            core.search("foo", max_results=1, mode="bridge")
        except core.EverythingError:
            self.skipTest("desktop bridge unavailable in this session")
        self.assertNotIn("m", core._learned_mode)

    def test_bridge_errors_fall_back_to_documented_meaning(self):
        # The bridge cannot capture stderr; the message must still be informative.
        try:
            with self.assertRaises(core.EsCommandError) as ctx:
                core.search("foo", es_args=["-definitely-not-an-option"], mode="bridge")
        except core.EverythingError:
            self.skipTest("desktop bridge unavailable in this session")
        self.assertIn("unknown switch", str(ctx.exception))

    def test_unreachable_instance_is_error_4_semantics(self):
        with self.assertRaises(core.EverythingNotRunningError):
            core.search("foo", instance="no_such_instance", autostart=False)

    def test_timeout_raises(self):
        with self.assertRaises(core.EsTimeoutError):
            core.search("foo", timeout=0.001, mode="direct")

    def test_quoted_option_text_is_searched_not_executed(self):
        # es.exe has no backslash-quote escape, so a quote cannot hide an option from the guard
        # (architecture fact 12). An executed unknown switch would raise EsCommandError (rc 6).
        for q in ['\\"zzq_noq -definitely-not-an-option', 'zzq_noq"x -definitely-not-an-option',
                  '"zzq_noq -definitely-not-an-option']:
            with self.subTest(q=q):
                self.assertEqual(core.search(q, max_results=1, mode="direct", autostart=False), [])


class TestConnectionModes(IntegrationBase):
    def test_bridge_returns_same_results_as_direct(self):
        direct = core.search(self.fx.folder_query, max_results=0, sort="name", mode="direct")
        try:
            bridged = core.search(self.fx.folder_query, max_results=0, sort="name", mode="bridge")
        except core.EverythingError as exc:
            self.skipTest(f"desktop bridge unavailable in this session: {exc}")
        self.assertEqual(direct, bridged)

    def test_bridge_error_codes_are_still_reported(self):
        try:
            with self.assertRaises(core.EsCommandError):
                core.search("foo", es_args=["-definitely-not-an-option"], mode="bridge")
        except core.EverythingError as exc:
            self.skipTest(f"desktop bridge unavailable in this session: {exc}")

    def test_status_reports_healthy(self):
        rep = core.status()
        self.assertTrue(rep["ok"], rep)
        self.assertIn(rep["connection_mode"], ("direct", "bridge"))
        self.assertTrue(rep["es_version"] and rep["engine_version"])
        self.assertTrue(all(c["status"] in ("PASS", "WARN", "INFO") for c in rep["checks"]), rep["checks"])


class TestPerformance(IntegrationBase):
    def test_latency_is_reasonable(self):
        samples = []
        for _ in range(3):
            t0 = time.perf_counter()
            core.search(self.fx.folder_query, max_results=20)
            samples.append((time.perf_counter() - t0) * 1000)
        print(f"\n   [info] search latency ms: {[round(s) for s in samples]}")
        # Loose on purpose: es.exe process start on a loaded box varies 0.3-2.5 s.
        self.assertLess(min(samples), 8000)

    def test_large_unlimited_result_set(self):
        rows = core.search("ext:dll", max_results=2000, files_only=True)  # any Windows has >2000
        self.assertEqual(len(rows), 2000)


# --------------------------------------------------------------------------- #
# Part 3 - CLI (subprocess)
# --------------------------------------------------------------------------- #
class TestCli(IntegrationBase):
    def run_cli(self, *args, env=None):
        full_env = dict(os.environ, **(env or {}))
        cp = subprocess.run([sys.executable, "-I", "-B", CORE_FILE, *args], capture_output=True,
                            env=full_env, timeout=120)
        return cp.returncode, cp.stdout.decode("utf-8"), cp.stderr.decode("utf-8")

    def test_bare_query_means_search(self):
        rc, out, err = self.run_cli(self.fx.folder_query, "-n", "0", "--sort", "name")
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(out.splitlines()), 6)
        self.assertTrue(any("ünïcode-文件" in line for line in out.splitlines()))

    def test_json_flag_and_columns(self):
        rc, out, err = self.run_cli("search", self.fx.folder_query, "-n", "0", "--json",
                                    "--columns", "size")
        self.assertEqual(rc, 0, err)
        rows = json.loads(out)
        self.assertEqual(len(rows), 6)
        self.assertTrue(all("size" in r for r in rows))

    def test_query_env(self):
        rc, out, err = self.run_cli("search", "--query-env", "EV_Q", "-n", "0",
                                    env={"EV_Q": self.fx.folder_query})
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(out.splitlines()), 6)

    def test_count_subcommand(self):
        rc, out, err = self.run_cli("count", self.fx.folder_query)
        self.assertEqual((rc, out.strip()), (0, "6"), err)

    def test_exit_codes(self):
        self.assertEqual(self.run_cli("foo", "--sort", "bogus")[0], 2)
        self.assertEqual(self.run_cli("foo -exit")[0], 2)
        self.assertEqual(self.run_cli("zzz_none_qqq.nope", "--fail-if-empty")[0], 9)
        self.assertEqual(self.run_cli("zzz_none_qqq.nope")[0], 0)
        self.assertEqual(self.run_cli("foo", "--instance", "no_such_instance", "--no-autostart")[0], 4)

    def test_error_text_goes_to_stderr_not_stdout(self):
        rc, out, err = self.run_cli("foo", "--sort", "bogus")
        self.assertEqual(out, "")
        self.assertIn("unknown sort field", err)

    def test_doctor_json_and_version(self):
        rc, out, err = self.run_cli("doctor", "--json")
        self.assertEqual(rc, 0, out + err)
        self.assertTrue(json.loads(out)["ok"])
        rc, out, _ = self.run_cli("version")
        self.assertEqual(rc, 0)
        self.assertIn("everything", json.loads(out))

    def test_raw_passthrough(self):
        rc, out, _ = self.run_cli("raw", "-get-everything-version")
        self.assertEqual(rc, 0)
        self.assertRegex(out.strip(), r"^\d+\.\d+\.\d+\.\d+")

    def test_raw_exit_codes_use_the_helper_scheme(self):
        # es.exe 6 (unknown switch) would collide with nothing, but es 4/5 collide with the
        # helper's 4 (unreachable) / 5 (timeout); raw maps everything onto one scheme (H-2).
        rc, _, err = self.run_cli("raw", "-definitely-not-an-option")
        self.assertEqual(rc, 1)
        self.assertIn("es.exe exited with 6", err)
        rc, _, _ = self.run_cli("raw", "-get-result-count", "zzz_none_qqq.nope", "-no-result-error")
        self.assertIn(rc, (0, 9))  # 9 = no results, same meaning as --fail-if-empty
        rc, _, _ = self.run_cli("raw", "-instance", "no_such_instance", "-get-everything-version")
        self.assertEqual(rc, 4)

    def test_count_accepts_query_env(self):
        rc, out, err = self.run_cli("count", "--query-env", "EV_Q", env={"EV_Q": self.fx.folder_query})
        self.assertEqual((rc, out.strip()), (0, "6"), err)
        self.assertEqual(self.run_cli("count")[0], 2)  # neither a query nor --query-env

    def test_engine_detection_sees_the_running_engine(self):
        self.assertTrue(core._engine_running())

    def test_compact_json_is_one_line(self):
        rc, out, err = self.run_cli(self.fx.folder_query, "-n", "0", "--json", "--compact")
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(out.strip().splitlines()), 1)
        self.assertEqual(len(json.loads(out)), 6)

    def test_dash_word_error_explains_the_rule(self):
        rc, out, err = self.run_cli("foo", "-zzz")
        self.assertEqual(rc, 2)
        self.assertIn("may not start with '-'", err)

    def test_doctor_names_a_wrong_instance(self):
        rc, out, _ = self.run_cli("doctor", env={"EVERYTHING_INSTANCE": "no_such_instance"})
        self.assertEqual(rc, 4, out)
        self.assertIn("no Everything instance named 'no_such_instance' answered", out)

    def test_doctor_exit_3_when_es_missing(self):
        rc, out, _ = self.run_cli("doctor", env={"EVERYTHING_ES": r"C:\no\such\es.exe"})
        self.assertEqual(rc, 3, out)
        self.assertIn("FAIL", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
