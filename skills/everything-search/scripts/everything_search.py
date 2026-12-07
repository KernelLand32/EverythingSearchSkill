#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 The Everything Search Skill Authors
"""
everything_search.py - fast host-wide file lookup through voidtools Everything.

One zero-dependency (standard library only) module that is both a CLI and an
importable library for querying voidtools Everything through its ``es.exe``
command-line client. Windows only, Python 3.8+.

    python everything_search.py "C:\\Projects\\demo\\ *.md !path:node_modules" -n 20
    python everything_search.py count "ext:log"
    python everything_search.py doctor

    from everything_search import search
    paths = search("C:\\Projects\\demo\\ *.md", max_results=20, files_only=True)

Documentation: ../SKILL.md and ../references/ (relative to this file).

Design notes (all verified against es.exe 1.1.0.37 / Everything 1.5.0.1424):

* es.exe parses its own command line. A multi-term query must reach it as RAW
  command-line text; standard argv quoting (one quoted argument containing
  spaces) matches nothing. The command line is therefore built as a string.
  Because of that, a query token that starts with ``-`` would be parsed as an
  es.exe OPTION (``-reindex``, ``-exit`` ...); ``validate_query`` rejects those.
* Results always travel through an ``-export-*`` file, which is UTF-8 and avoids
  console code-page problems. Exit code and stderr are always checked - a failed
  search raises; it never silently returns an empty result.
* Connection strategy: run es.exe directly; on error 8 ("IPC not found", which
  is what sandboxed/isolated desktops produce) retry through the
  ``winsta0\\Default`` desktop bridge; if Everything is genuinely not running,
  start it and retry. The mode that worked is remembered for the process.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, Iterable, List, NoReturn, Optional, Sequence, Tuple

__version__ = "1.0.0"

__all__ = [
    "search",
    "count",
    "status",
    "doctor",
    "run_es_raw",
    "find_es",
    "find_everything_exe",
    "validate_query",
    "validate_instance",
    "normalize_sort",
    "EverythingError",
    "QueryError",
    "EsNotFoundError",
    "EverythingNotRunningError",
    "EsTimeoutError",
    "EsCommandError",
    "main",
]

# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #

ENV_ES = "EVERYTHING_ES"              # override: full path to es.exe
ENV_ENGINE = "EVERYTHING_EXE"         # override: full path to Everything.exe
ENV_INSTANCE = "EVERYTHING_INSTANCE"  # default named instance (e.g. "1.5a"); --instance wins


def _program_dirs() -> List[str]:
    """Program Files folders from the environment (never hard-coded drive letters)."""
    seen: List[str] = []
    for var, fallback in (("ProgramW6432", None), ("ProgramFiles", r"C:\Program Files"),
                          ("ProgramFiles(x86)", r"C:\Program Files (x86)")):
        value = os.environ.get(var) or fallback
        if value and os.path.normcase(value) not in [os.path.normcase(s) for s in seen]:
            seen.append(value)
    return seen


def _es_candidates() -> List[str]:
    """Standard es.exe locations, checked before PATH (winget/scoop/choco put it on PATH)."""
    out: List[str] = []
    for base in _program_dirs():
        out += [os.path.join(base, "Everything", "es.exe"),
                os.path.join(base, "Everything", "ES", "es.exe"),
                os.path.join(base, "Everything 1.5a", "es.exe")]
    return out


def _engine_candidates() -> List[str]:
    """Standard Everything.exe locations; the first existing one is used for auto-start."""
    out: List[str] = []
    for base in _program_dirs():
        out += [os.path.join(base, "Everything", "Everything.exe"),
                os.path.join(base, "Everything 1.5a", "Everything64.exe"),
                os.path.join(base, "Everything 1.5a", "Everything.exe")]
    return out


ES_CANDIDATES = tuple(_es_candidates())
ENGINE_CANDIDATES = tuple(_engine_candidates())

DEFAULT_TIMEOUT = 30.0              # seconds for one es.exe invocation
READY_TIMEOUT = 10.0                # seconds to wait for a freshly started engine
CREATE_NO_WINDOW = 0x08000000

SORT_FIELDS = (
    "name", "path", "size", "extension",
    "date-created", "date-modified", "date-accessed",
    "attributes", "run-count", "date-recently-changed",
)
SORT_ALIASES = {
    "date": "date-modified", "modified": "date-modified", "mtime": "date-modified",
    "created": "date-created", "ctime": "date-created",
    "accessed": "date-accessed", "atime": "date-accessed",
    "ext": "extension", "dm": "date-modified", "dc": "date-created", "da": "date-accessed",
}

COLUMN_FLAGS = {
    "size": "-size",
    "date-modified": "-date-modified",
    "date-created": "-date-created",
    "date-accessed": "-date-accessed",
    "extension": "-extension",
    "attributes": "-attributes",
    "run-count": "-run-count",
}
COLUMN_ALIASES = {"dm": "date-modified", "dc": "date-created", "da": "date-accessed",
                  "ext": "extension", "attrib": "attributes", "attribs": "attributes"}

FORMATS = ("text", "json", "csv")
MODES = ("auto", "direct", "bridge")

# Process-wide memory of which connection mode worked ("direct" | "bridge").
_learned_mode: Dict[str, str] = {}

# es.exe exit codes (used when stderr is unavailable, i.e. through the desktop bridge).
_ES_ERRORS = {
    4: "expected switch parameter (missing option value, or an unknown sort field)",
    5: "failed to create the export output file",
    6: "unknown switch",
    7: "IPC query failed",
    8: "Everything IPC not found",
    9: "no results found",
}


# --------------------------------------------------------------------------- #
# Errors (each maps to a stable CLI exit code)
# --------------------------------------------------------------------------- #

class EverythingError(Exception):
    """Base class. ``exit_code`` is what the CLI returns for this failure."""
    exit_code = 1


class QueryError(EverythingError, ValueError):
    """The query or an option is invalid. Nothing was sent to es.exe."""
    exit_code = 2


class EsNotFoundError(EverythingError):
    """es.exe could not be located."""
    exit_code = 3


class EverythingNotRunningError(EverythingError):
    """es.exe is present but cannot reach an Everything instance (es error 8/7)."""
    exit_code = 4


class EsTimeoutError(EverythingError):
    """es.exe did not finish inside the allowed time."""
    exit_code = 5


class EsCommandError(EverythingError):
    """es.exe reported an error; carries its return code and message."""
    exit_code = 1

    def __init__(self, message: str, returncode: int = 1, stderr: str = ""):
        super().__init__(message)
        self.returncode = returncode
        self.stderr = stderr


# --------------------------------------------------------------------------- #
# Locating binaries
# --------------------------------------------------------------------------- #

def find_es() -> str:
    """Return the path of es.exe (env override, known folders, then PATH)."""
    if os.name != "nt":
        raise EsNotFoundError(
            "voidtools Everything and es.exe are Windows-only; run this helper with a Windows "
            "Python (from WSL: python.exe everything_search.py ...).")
    override = os.environ.get(ENV_ES)
    if override:
        if os.path.isfile(override):
            return override
        raise EsNotFoundError(f"{ENV_ES} points to a missing file: {override}")
    for candidate in ES_CANDIDATES:
        if os.path.isfile(candidate):
            return candidate
    on_path = shutil.which("es.exe")
    if on_path:
        return on_path
    raise EsNotFoundError(
        "es.exe (the Everything command-line client) was not found in the standard folders or "
        f"on PATH. Install it (winget install voidtools.Everything.Cli) or set {ENV_ES} to its "
        "full path."
    )


def find_everything_exe() -> Optional[str]:
    """Return the Everything.exe engine to auto-start, or None."""
    override = os.environ.get(ENV_ENGINE)
    if override and os.path.isfile(override):
        return override
    for candidate in ENGINE_CANDIDATES:
        if os.path.isfile(candidate):
            return candidate
    return None


# --------------------------------------------------------------------------- #
# Query / option validation
# --------------------------------------------------------------------------- #

_SLASH_SWITCH = re.compile(r"^/[A-Za-z-]")


def _iter_tokens(query: str) -> Iterable[str]:
    """Split a query into whitespace-separated tokens, keeping "quoted phrases" whole."""
    token: List[str] = []
    in_quote = False
    for ch in query:
        if ch == '"':
            in_quote = not in_quote
            token.append(ch)
        elif ch.isspace() and not in_quote:
            if token:
                yield "".join(token)
                token = []
        else:
            token.append(ch)
    if token:
        yield "".join(token)


def validate_query(query: str) -> str:
    """Validate and return the query text, or raise :class:`QueryError`.

    es.exe receives the query as raw command-line text, so a token beginning with
    ``-`` (or a DIR-style ``/a`` ``/o`` switch) would be executed as an es.exe
    option - including state-changing ones such as ``-reindex`` or ``-exit``.
    Use the ``es_args`` parameter / ``--es-arg`` flag for deliberate options, and
    ``!term`` for negation.
    """
    if not isinstance(query, str):
        raise QueryError("query must be a string")
    text = query.strip()
    if not text:
        raise QueryError("query is empty (an empty query would list the entire index)")
    if any(ord(c) < 0x20 for c in text):
        raise QueryError("query contains control characters (newline/tab/NUL)")
    if len(text) > 30000:
        raise QueryError("query is too long for a Windows command line")
    for tok in _iter_tokens(text):
        if tok.startswith("-"):
            raise QueryError(
                f"query token {tok!r} starts with '-' and would be parsed by es.exe as an "
                "option. Use '!term' for NOT, or pass real options via es_args / --es-arg."
            )
        if _SLASH_SWITCH.match(tok):
            raise QueryError(
                f"query token {tok!r} looks like an es.exe '/' switch. Use files_only / "
                "folders_only / sort instead, or pass raw options via es_args / --es-arg."
            )
    return text


def validate_instance(instance: Optional[str]) -> Optional[str]:
    """Validate a named-instance value, or raise :class:`QueryError`.

    Like the query, the instance name is spliced into es.exe's raw command line, so
    whitespace, quotes or a leading ``-``/``/`` would let it smuggle in extra es.exe
    options (``--instance "x -reindex"``). Real instance names are short identifiers
    such as ``1.5a``.
    """
    if instance is None:
        instance = os.environ.get(ENV_INSTANCE) or None
    if instance is None or instance == "":
        return None
    if not isinstance(instance, str):
        raise QueryError("instance must be a string")
    if (any(c.isspace() or ord(c) < 0x20 for c in instance) or '"' in instance
            or instance[0] in "-/"):
        raise QueryError(
            f"invalid instance name {instance!r}: no whitespace, quotes or leading '-'/'/' allowed")
    return instance


def normalize_sort(sort: str, descending: bool = False) -> str:
    """Return the es.exe sort spec, e.g. ``'date-modified-descending'``.

    The direction is ALWAYS explicit (``ascending`` unless ``descending`` is set or the
    name already ends in ``-ascending``/``-descending``). es.exe's own default is
    field-dependent - size and dates come back largest/newest first - which made
    "not descending" mean "descending" for those fields in the old wrappers.
    """
    if not sort or not isinstance(sort, str):
        raise QueryError("sort must be a non-empty string")
    key = sort.strip().lower().replace("_", "-")
    direction = "descending" if descending else "ascending"
    for suffix in ("-ascending", "-descending"):
        if key.endswith(suffix):
            direction = suffix[1:]
            key = key[: -len(suffix)]
            break
    key = SORT_ALIASES.get(key, key)
    if key not in SORT_FIELDS:
        raise QueryError(f"unknown sort field {sort!r}. Valid: {', '.join(SORT_FIELDS)}")
    return f"{key}-{direction}"


def _normalize_columns(columns: Optional[Iterable[str]]) -> List[str]:
    if not columns:
        return []
    if isinstance(columns, str):
        columns = [c for c in re.split(r"[,;\s]+", columns) if c]
    flags: List[str] = []
    for col in columns:
        key = col.strip().lower().replace("_", "-")
        key = COLUMN_ALIASES.get(key, key)
        if key not in COLUMN_FLAGS:
            raise QueryError(f"unknown column {col!r}. Valid: {', '.join(COLUMN_FLAGS)}")
        if COLUMN_FLAGS[key] not in flags:
            flags.append(COLUMN_FLAGS[key])
    return flags


# --------------------------------------------------------------------------- #
# Process execution: direct + desktop bridge
# --------------------------------------------------------------------------- #

def _quote(path: str) -> str:
    return '"' + path + '"'


def _run_direct(cmdline: str, timeout: float) -> Tuple[int, str]:
    """Run es.exe normally. ``cmdline`` is passed to CreateProcess verbatim."""
    try:
        cp = subprocess.run(
            cmdline,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except subprocess.TimeoutExpired as exc:
        raise EsTimeoutError(f"es.exe did not finish within {timeout:g}s") from exc
    except OSError as exc:
        raise EsNotFoundError(f"could not start es.exe: {exc}") from exc
    message = (cp.stderr or b"").decode("utf-8", "replace").strip()
    return cp.returncode, message or (cp.stdout or b"").decode("utf-8", "replace").strip()


def _run_bridge(cmdline: str, timeout: float) -> Tuple[int, str]:
    """Run es.exe on the interactive ``winsta0\\Default`` desktop.

    Sandboxed agents often live on an isolated desktop; es.exe talks to Everything
    through window messages, which cannot cross desktops, giving error 8. Creating
    the process on the default desktop bridges that. stdio is not inherited, so no
    stderr text is available - only the exit code.
    """
    import ctypes
    from ctypes import wintypes

    class STARTUPINFOW(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR),
            ("lpDesktop", wintypes.LPWSTR), ("lpTitle", wintypes.LPWSTR),
            ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
            ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD),
            ("dwXCountChars", wintypes.DWORD), ("dwYCountChars", wintypes.DWORD),
            ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
            ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
            ("lpReserved2", ctypes.c_void_p), ("hStdInput", wintypes.HANDLE),
            ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE),
        ]

    class PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
            ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD),
        ]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateProcessW.argtypes = [
        wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
        wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
        ctypes.POINTER(STARTUPINFOW), ctypes.POINTER(PROCESS_INFORMATION),
    ]
    k32.CreateProcessW.restype = wintypes.BOOL
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetExitCodeProcess.restype = wintypes.BOOL
    k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.TerminateProcess.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL

    si = STARTUPINFOW()
    si.cb = ctypes.sizeof(STARTUPINFOW)
    si.lpDesktop = "winsta0\\Default"
    pi = PROCESS_INFORMATION()
    buf = ctypes.create_unicode_buffer(cmdline)  # CreateProcessW may modify it

    if not k32.CreateProcessW(None, buf, None, None, False, CREATE_NO_WINDOW,
                              None, None, ctypes.byref(si), ctypes.byref(pi)):
        err = ctypes.get_last_error()
        raise EverythingError(f"desktop bridge: CreateProcessW failed (Win32 error {err})")
    try:
        wait_ms = max(1, int(timeout * 1000))
        if k32.WaitForSingleObject(pi.hProcess, wait_ms) != 0:  # WAIT_OBJECT_0
            k32.TerminateProcess(pi.hProcess, 1)
            raise EsTimeoutError(f"es.exe (desktop bridge) did not finish within {timeout:g}s")
        code = wintypes.DWORD(1)
        k32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
        return int(code.value), ""
    finally:
        k32.CloseHandle(pi.hProcess)
        k32.CloseHandle(pi.hThread)


def _invoke(cmdline: str, timeout: float, mode: str) -> Tuple[int, str, str]:
    """Run once using ``mode``; returns (rc, message, mode_used). Auto mode falls
    back from direct to bridge on error 8."""
    if mode == "bridge" or (mode == "auto" and _learned_mode.get("m") == "bridge"):
        rc, msg = _run_bridge(cmdline, timeout)
        return rc, msg, "bridge"
    rc, msg = _run_direct(cmdline, timeout)
    if rc == 8 and mode == "auto":
        rc2, msg2 = _run_bridge(cmdline, timeout)
        if rc2 == 0:
            _learned_mode["m"] = "bridge"
            return rc2, msg2, "bridge"
    return rc, msg, "direct"


def _engine_running() -> Optional[bool]:
    """True/False if tasklist can tell us whether Everything.exe runs; None if unknown."""
    try:
        cp = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq Everything*", "/NH", "/FO", "CSV"],
            capture_output=True, timeout=10, creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if cp.returncode != 0:
        return None
    out = cp.stdout.lower()
    # 1.4/1.5 run as Everything.exe; the 1.5 alpha x64 build runs as Everything64.exe.
    return b'"everything.exe"' in out or b'"everything64.exe"' in out


def _start_engine() -> bool:
    exe = find_everything_exe()
    if not exe:
        return False
    try:
        subprocess.Popen([exe, "-startup"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
    except OSError:
        return False
    return True


def _wait_until_ready(es: str, mode: str, deadline_s: float) -> bool:
    end = time.monotonic() + deadline_s
    probe = f"{_quote(es)} -get-everything-version"
    while time.monotonic() < end:
        try:
            rc, _, _ = _invoke(probe, 5.0, mode)
        except EverythingError:
            rc = 1
        if rc == 0:
            return True
        time.sleep(0.4)
    return False


def _execute(es: str, cmd_for: "callable", timeout: float, mode: str,
             autostart: bool, verbose: bool = False) -> int:
    """Run an es.exe command (built by ``cmd_for(extra_options)``) with the full
    recovery strategy. Returns rc 0 or the first non-connection rc; raises on error 8/7."""
    if mode not in MODES:
        raise QueryError(f"mode must be one of {MODES}")
    cmdline = cmd_for("")
    if verbose:
        print(f"[everything_search] {cmdline}", file=sys.stderr)
    rc, msg, used = _invoke(cmdline, timeout, mode)
    if rc == 8 and autostart and _engine_running() is False and _start_engine():
        if _wait_until_ready(es, mode, READY_TIMEOUT):
            rc, msg, used = _invoke(cmd_for(f"-timeout {int(READY_TIMEOUT * 1000)} "), timeout, mode)
    if rc in (7, 8):
        raise EverythingNotRunningError(
            f"es.exe cannot reach Everything (error {rc}). Is the Everything service/app running? "
            "Run 'everything_search.py doctor' for a diagnosis."
        )
    if rc != 0:
        # The desktop bridge cannot capture stderr, so fall back to the documented meaning.
        raise EsCommandError(f"es.exe failed with error {rc}: {msg or _ES_ERRORS.get(rc, 'no message')}",
                             rc, msg)
    if used == "bridge" and mode == "auto":
        # Only an AUTO run may teach the process which mode works; an explicit
        # mode="bridge" must not silently change how later auto calls behave.
        _learned_mode["m"] = "bridge"
    return rc


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #

_FILETIME_EPOCH = 116444736000000000


def _filetime_to_iso(value: int) -> Optional[str]:
    try:
        seconds = (int(value) - _FILETIME_EPOCH) / 10_000_000
        stamp = _dt.datetime.fromtimestamp(seconds, _dt.timezone.utc)
        return stamp.isoformat().replace("+00:00", "Z")
    except (OverflowError, OSError, ValueError):
        return None


def _normalize_json_rows(rows: Any) -> Any:
    if not isinstance(rows, list):
        return rows
    for row in rows:
        if isinstance(row, dict):
            for key, val in list(row.items()):
                if key.startswith("date_") and isinstance(val, int):
                    iso = _filetime_to_iso(val)
                    if iso:
                        row[key] = iso
    return rows


def _build_search_cmd(es: str, query: str, out_path: str, fmt: str, *, max_results: int,
                      offset: int, files_only: bool, folders_only: bool, sort: Optional[str],
                      sort_descending: bool, columns: List[str], regex: bool, case: bool,
                      whole_word: bool, match_path: bool, instance: Optional[str],
                      es_args: Sequence[str], extra: str) -> str:
    parts = [_quote(es)]
    if extra.strip():
        parts.append(extra.strip())
    if instance:
        parts += ["-instance", instance]
    parts += [{"text": "-export-txt", "json": "-export-json", "csv": "-export-csv"}[fmt],
              _quote(out_path)]
    if columns:
        parts += columns
        if fmt == "csv":
            parts += ["-date-format", "3"]  # ISO-8601 in UTC, matching the JSON output
    if offset and offset > 0:
        # NOT "-n N -o M": in es.exe 1.1.0.37 -n acts as an END index ("-n 5 -o 10" returns
        # nothing). The viewport options are the ones with real skip/count semantics.
        parts += ["-viewport-offset", str(int(offset))]
        if max_results and max_results > 0:
            parts += ["-viewport-count", str(int(max_results))]
    elif max_results and max_results > 0:
        parts += ["-n", str(int(max_results))]
    if files_only:
        parts.append("/a-d")
    elif folders_only:
        parts.append("/ad")
    if sort:
        parts += ["-sort", sort]
    if regex:
        parts.append("-regex")
    if case:
        parts.append("-case")
    if whole_word:
        parts.append("-whole-word")
    if match_path:
        parts.append("-match-path")
    parts.extend(a for a in es_args if a and a.strip())
    parts.append(query)  # RAW - es.exe must parse this itself (see module docstring)
    return " ".join(parts)


def search(
    query: str,
    max_results: int = 50,
    files_only: bool = False,
    folders_only: bool = False,
    sort: Optional[str] = None,
    sort_descending: bool = False,
    json_mode: bool = False,
    *,
    fmt: Optional[str] = None,
    columns: Optional[Iterable[str]] = None,
    offset: int = 0,
    regex: bool = False,
    case: bool = False,
    whole_word: bool = False,
    match_path: bool = False,
    instance: Optional[str] = None,
    timeout: float = DEFAULT_TIMEOUT,
    autostart: bool = True,
    mode: str = "auto",
    es_args: Sequence[str] = (),
    verbose: bool = False,
) -> Any:
    """Run an Everything query.

    Returns ``list[str]`` of paths (``fmt='text'``, the default), ``list[dict]``
    (``fmt='json'`` / legacy ``json_mode=True``; each row has ``filename`` plus
    any requested ``columns``, with ``date_*`` as ISO-8601 UTC strings) or the raw
    CSV ``str`` (``fmt='csv'``; header line only when nothing matches; dates are
    ISO-8601 UTC, like JSON). ``max_results<=0`` means unlimited; ``offset`` skips leading results
    (paging). Sorting direction is always explicit. No match gives ``[]``. Failures
    raise :class:`EverythingError` subclasses; nothing is swallowed.
    """
    fmt = fmt or ("json" if json_mode else "text")
    if fmt not in FORMATS:
        raise QueryError(f"fmt must be one of {FORMATS}")
    if files_only and folders_only:
        raise QueryError("files_only and folders_only are mutually exclusive")
    text = validate_query(query)
    instance = validate_instance(instance)
    sort_spec = normalize_sort(sort, sort_descending) if sort else None
    col_flags = _normalize_columns(columns)
    if col_flags and fmt == "text":
        raise QueryError("columns require fmt='json' or fmt='csv'")
    es = find_es()

    tmpdir = tempfile.mkdtemp(prefix="everything_search_")
    out_path = os.path.join(tmpdir, "result." + {"text": "txt", "json": "json", "csv": "csv"}[fmt])
    try:
        def cmd_for(extra: str) -> str:
            return _build_search_cmd(
                es, text, out_path, fmt, max_results=max_results, offset=offset,
                files_only=files_only, folders_only=folders_only, sort=sort_spec,
                sort_descending=sort_descending, columns=col_flags, regex=regex, case=case,
                whole_word=whole_word, match_path=match_path, instance=instance,
                es_args=es_args, extra=extra)

        _execute(es, cmd_for, timeout, mode, autostart and not instance, verbose)
        if not os.path.exists(out_path):
            return "" if fmt == "csv" else []
        with open(out_path, "r", encoding="utf-8-sig", errors="replace", newline="") as fh:
            content = fh.read()
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    if fmt == "json":
        if not content.strip():
            return []
        try:
            return _normalize_json_rows(json.loads(content))
        except json.JSONDecodeError as exc:
            raise EsCommandError(f"es.exe produced invalid JSON: {exc}") from exc
    if fmt == "csv":
        return content
    return [line for line in (ln.rstrip("\r\n") for ln in content.splitlines()) if line.strip()]


def run_es_raw(args: Sequence[str], timeout: float = DEFAULT_TIMEOUT,
               mode: str = "auto") -> Tuple[int, str]:
    """Escape hatch: run es.exe with raw option text and return (rc, stdout/stderr).

    Used for ``-get-everything-version``, ``-get-result-count`` etc. In bridge mode
    stdout is not captured, so the text is empty. State-changing options
    (``-reindex``, ``-exit``, ``-save-db``, ``-set-run-count``...) are passed through
    unchanged - only call them when the task authorises it.
    """
    es = find_es()
    cmdline = " ".join([_quote(es)] + [a for a in args if a])
    use_bridge = mode == "bridge" or (mode == "auto" and _learned_mode.get("m") == "bridge")
    if use_bridge:
        rc, _ = _run_bridge(cmdline, timeout)
        return rc, ""
    try:
        cp = subprocess.run(cmdline, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=timeout,
                            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0)
    except subprocess.TimeoutExpired as exc:
        raise EsTimeoutError(f"es.exe did not finish within {timeout:g}s") from exc
    except OSError as exc:
        raise EsNotFoundError(f"could not start es.exe: {exc}") from exc
    out = (cp.stdout or b"").decode("utf-8", "replace").strip()
    err = (cp.stderr or b"").decode("utf-8", "replace").strip()
    if cp.returncode == 8 and mode == "auto":
        rc, _ = _run_bridge(cmdline, timeout)
        if rc == 0:
            _learned_mode["m"] = "bridge"
            return 0, ""
    return cp.returncode, out or err


def count(query: str, *, timeout: float = DEFAULT_TIMEOUT, mode: str = "auto",
          instance: Optional[str] = None, regex: bool = False, case: bool = False,
          whole_word: bool = False, match_path: bool = False) -> int:
    """Number of matches for ``query`` (uses ``-get-result-count``; in bridge mode,
    where stdout is unavailable, it counts an unlimited text export instead)."""
    text = validate_query(query)
    instance = validate_instance(instance)
    args: List[str] = []
    if instance:
        args += ["-instance", instance]
    for flag, on in (("-regex", regex), ("-case", case), ("-whole-word", whole_word),
                     ("-match-path", match_path)):
        if on:
            args.append(flag)
    rc, out = run_es_raw(args + ["-get-result-count", text], timeout, mode)
    if rc in (7, 8):
        raise EverythingNotRunningError(f"es.exe cannot reach Everything (error {rc}).")
    if rc != 0:
        raise EsCommandError(f"es.exe failed with error {rc}: {out}", rc, out)
    if out.strip().isdigit():
        return int(out.strip())
    # bridge mode (no stdout) -> fall back to counting an unlimited export
    return len(search(text, max_results=0, timeout=timeout, mode=mode, instance=instance,
                      regex=regex, case=case, whole_word=whole_word, match_path=match_path))


# --------------------------------------------------------------------------- #
# Diagnostics
# --------------------------------------------------------------------------- #

def _file_versions(paths: Sequence[str]) -> Dict[str, str]:
    """Product versions of existing files via PowerShell (diagnostics only)."""
    existing = [p for p in paths if os.path.isfile(p)]
    if not existing:
        return {}

    def ps_literal(text: str) -> str:  # PowerShell single-quoted literal: ' is escaped as ''
        return "'" + text.replace("'", "''") + "'"

    script = ("$ErrorActionPreference='SilentlyContinue';"
              + ";".join(f"{ps_literal(p + '|')}+(Get-Item -LiteralPath {ps_literal(p)})"
                         ".VersionInfo.ProductVersion" for p in existing))
    try:
        cp = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                            capture_output=True, timeout=20, creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return {}
    result: Dict[str, str] = {}
    for line in cp.stdout.decode("utf-8", "replace").splitlines():
        if "|" in line:
            path, _, ver = line.rpartition("|")
            result[path.strip()] = ver.strip()
    return result


def status() -> Dict[str, Any]:
    """Machine-readable health report (also the data behind ``doctor``)."""
    checks: List[Dict[str, str]] = []

    def add(name: str, state: str, detail: str) -> None:
        checks.append({"name": name, "status": state, "detail": detail})

    report: Dict[str, Any] = {"helper_version": __version__, "checks": checks}
    try:
        es = find_es()
    except EsNotFoundError as exc:
        add("es.exe", "FAIL", str(exc))
        report["ok"] = False
        return report
    report["es_path"] = es

    rc, out = run_es_raw(["-version"], 15, "direct")
    report["es_version"] = out if rc == 0 else None
    add("es.exe", "PASS" if rc == 0 else "FAIL", f"{es}  (version {out or 'unknown'})")

    try:
        instance = validate_instance(None)  # EVERYTHING_INSTANCE, if set
    except QueryError as exc:
        add("Instance", "FAIL", f"{ENV_INSTANCE}: {exc}")
        report["ok"] = False
        return report
    inst_args = ["-instance", instance] if instance else []
    report["instance"] = instance
    if instance:
        add("Instance", "INFO", f"using named instance {instance!r} (from {ENV_INSTANCE})")

    engine_version = None
    mode_used = None
    for mode in ("direct", "bridge"):
        try:
            rc, out = run_es_raw(inst_args + ["-get-everything-version"], 15, mode)
        except EverythingError as exc:
            rc, out = 1, str(exc)
        if rc == 0:
            mode_used = mode
            engine_version = out or None
            break
    report["connection_mode"] = mode_used
    report["engine_version"] = engine_version
    if mode_used == "direct":
        add("IPC connection", "PASS", f"direct (Everything {engine_version})")
    elif mode_used == "bridge":
        add("IPC connection", "WARN",
            "only via the winsta0\\Default desktop bridge (isolated desktop?); works, but slower")
    else:
        running = _engine_running()
        if running is False:
            hint = "Everything is NOT running - the user needs to start it (or its service)"
        elif instance:
            hint = (f"no Everything instance named {instance!r} answered - check the name, or unset "
                    f"{ENV_INSTANCE} if the running Everything is not a named instance")
        else:
            hint = ("Everything appears to run on another desktop/session, under a named instance "
                    f"(set {ENV_INSTANCE}, e.g. 1.5a), or tasklist is unavailable - check that "
                    "Everything or its service is started")
        add("IPC connection", "FAIL", f"es.exe cannot reach Everything (error 8). {hint}")

    versions = _file_versions(list(ENGINE_CANDIDATES) + [es])
    report["installed_versions"] = versions
    engines = [p for p in ENGINE_CANDIDATES if p in versions]
    if len(engines) > 1 and len({versions[p] for p in engines}) > 1:
        add("Engine installs", "WARN",
            "multiple Everything engines with different versions: "
            + "; ".join(f"{p} = {versions[p]}" for p in engines)
            + ". Auto-start prefers the first listed; make sure only one is run on startup.")
    elif engines:
        add("Engine installs", "PASS", "; ".join(f"{p} = {versions[p]}" for p in engines))
    else:
        add("Engine installs", "WARN", "no Everything.exe found in standard locations")

    shadow = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WindowsApps\es.exe")
    if os.path.isfile(shadow) and os.path.normcase(shadow) != os.path.normcase(es):
        add("PATH shadow copy", "INFO",
            f"{shadow} also exists (a copy of es.exe on PATH); this helper uses {es}")

    if mode_used:
        samples = []
        for _ in range(3):
            t0 = time.perf_counter()
            try:
                run_es_raw(inst_args + ["-get-result-count", "everything_search.py"], 20, mode_used)
            except EverythingError:
                break
            samples.append((time.perf_counter() - t0) * 1000)
        if samples:
            samples.sort()
            report["latency_ms"] = [round(s) for s in samples]
            add("Latency", "PASS" if samples[len(samples) // 2] < 3000 else "WARN",
                f"es.exe round trip min/median/max = {samples[0]:.0f}/"
                f"{samples[len(samples) // 2]:.0f}/{samples[-1]:.0f} ms "
                "(dominated by es.exe process start; the index query itself is ~ms)")
        try:
            me = os.path.abspath(__file__)
            # Scoped to this folder: several installed copies must not push ours past the limit.
            hits = search(f'path:"{os.path.dirname(me)}\\" wfn:"{os.path.basename(me)}"',
                          max_results=20, mode=mode_used, autostart=False)
            found = any(os.path.normcase(h) == os.path.normcase(me) for h in hits)
            add("Round-trip search", "PASS" if found else "WARN",
                "found this script via Everything" if found else
                "this script's folder is not (yet) in the index - volume excluded or index lag")
        except EverythingError as exc:
            add("Round-trip search", "FAIL", str(exc))

    report["ok"] = not any(c["status"] == "FAIL" for c in checks)
    return report


def doctor(as_json: bool = False) -> int:
    rep = status()
    if as_json:
        print(json.dumps(rep, indent=2))
    else:
        print(f"everything_search.py {__version__} - doctor")
        for c in rep["checks"]:
            print(f"  [{c['status']:<4}] {c['name']}: {c['detail']}")
        print("Result:", "healthy" if rep["ok"] else "PROBLEMS FOUND")
    if rep["ok"]:
        return 0
    # Same exit-code scheme as searches: 3 = es.exe missing, 4 = anything else unhealthy.
    return EsNotFoundError.exit_code if "es_path" not in rep else EverythingNotRunningError.exit_code


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

_SUBCOMMANDS = {"search", "count", "doctor", "version", "raw"}


class _Parser(argparse.ArgumentParser):
    """ArgumentParser whose 'unrecognized arguments' error explains the '-' query rule.

    A query word such as ``-foo`` is claimed by argparse before validate_query ever
    sees it (``-version`` even parses as ``-v`` + ``ersion``), so the stock message is
    misleading. Subparsers inherit this class.
    """

    def error(self, message: str) -> NoReturn:
        if "unrecognized arguments" in message or "expected one argument" in message:
            message += ("\nhint: query words may not start with '-' (es.exe would run them as "
                        "options). Use '!term' for NOT, or --query-env NAME to pass the query "
                        "through an environment variable.")
        super().error(message)


# es.exe exit code -> helper exit code, for the 'raw' subcommand (keeps one scheme for agents).
_RAW_EXIT_MAP = {0: 0, 7: EverythingNotRunningError.exit_code, 8: EverythingNotRunningError.exit_code,
                 9: 9}


def _add_common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--instance",
                   help=f"named Everything instance, e.g. 1.5a (default: ${ENV_INSTANCE}, if set)")
    p.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT,
                   help=f"seconds to allow es.exe (default {DEFAULT_TIMEOUT:g})")
    p.add_argument("--mode", choices=MODES, default="auto",
                   help="connection: auto (direct, then desktop bridge), direct, or bridge")
    p.add_argument("-v", "--verbose", action="store_true", help="print the es.exe command line to stderr")


def _query_from(args: argparse.Namespace) -> str:
    if getattr(args, "query_env", None):
        value = os.environ.get(args.query_env)
        if value is None:
            raise QueryError(f"environment variable {args.query_env} is not set")
        return value
    return " ".join(args.query or [])


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="everything_search.py",
        description="Query voidtools Everything via es.exe. A bare query means 'search'. "
                    "Subcommands: search, count, doctor, version, raw.",
        epilog="Query tokens may not start with '-' (es.exe would treat them as options); use "
               "'!term' for NOT. To search for a word that equals a subcommand name, write "
               "'search count'. Exit codes: 0 ok, 1 error, 2 bad query, 3 es.exe missing, "
               "4 Everything unreachable, 5 timeout, 9 no results (with --fail-if-empty).")
    sub = parser.add_subparsers(dest="cmd")

    s = sub.add_parser("search", help="run a query (default)")
    s.add_argument("query", nargs="*", help="Everything query (multiple words are joined with spaces)")
    s.add_argument("--query-env", metavar="NAME", help="read the query from this environment variable")
    s.add_argument("-n", "--max-results", type=int, default=50, help="max results (default 50; 0 = unlimited)")
    s.add_argument("--offset", type=int, default=0, help="skip the first N results")
    g = s.add_mutually_exclusive_group()
    g.add_argument("-f", "--files-only", action="store_true")
    g.add_argument("-d", "--folders-only", action="store_true")
    s.add_argument("--sort", help=f"one of: {', '.join(SORT_FIELDS)} (aliases: date, ext, ...)")
    s.add_argument("--desc", action="store_true", help="sort descending")
    s.add_argument("--format", choices=FORMATS, default="text", help="output format (default text)")
    s.add_argument("--json", action="store_true", help="shorthand for --format json")
    s.add_argument("--compact", action="store_true",
                   help="print JSON on one line (fewer tokens for LLM/script callers)")
    s.add_argument("--columns", help="extra columns for json/csv: " + ", ".join(COLUMN_FLAGS))
    s.add_argument("-r", "--regex", action="store_true", help="treat the query as a regular expression")
    s.add_argument("-i", "--case", action="store_true", help="case sensitive")
    s.add_argument("-w", "--whole-word", action="store_true")
    s.add_argument("-p", "--match-path", action="store_true", help="match the full path, not just the name")
    s.add_argument("--es-arg", action="append", default=[], metavar="RAW",
                   help="raw es.exe option text inserted before the query (repeatable)")
    s.add_argument("--no-autostart", action="store_true", help="never start Everything.exe")
    s.add_argument("--fail-if-empty", action="store_true", help="exit 9 when nothing matches")
    _add_common(s)

    c = sub.add_parser("count", help="number of matches")
    c.add_argument("query", nargs="*")
    c.add_argument("--query-env", metavar="NAME", help="read the query from this environment variable")
    c.add_argument("-r", "--regex", action="store_true")
    c.add_argument("-i", "--case", action="store_true")
    c.add_argument("-w", "--whole-word", action="store_true")
    c.add_argument("-p", "--match-path", action="store_true")
    _add_common(c)

    dr = sub.add_parser("doctor", help="diagnose the installation and connectivity")
    dr.add_argument("--json", action="store_true")

    sub.add_parser("version", help="print helper, es.exe and Everything versions")

    # 'raw' is parsed by hand in main(): argparse cannot take a leading -option as a positional.
    sub.add_parser("raw", help="pass raw options to es.exe: raw [--timeout S] [--mode M] ES_OPTIONS...",
                   add_help=False)
    return parser


def _parse_raw(argv: List[str]) -> Tuple[List[str], float, str]:
    """Parse ``raw [--timeout S] [--mode M] ES_OPTIONS...`` (everything else is es.exe's)."""
    timeout, mode, rest = DEFAULT_TIMEOUT, "auto", list(argv)
    while rest and rest[0] in ("--timeout", "--mode"):
        flag = rest.pop(0)
        if not rest:
            raise QueryError(f"{flag} needs a value")
        value = rest.pop(0)
        if flag == "--timeout":
            try:
                timeout = float(value)
            except ValueError:
                raise QueryError(f"--timeout needs a number, got {value!r}") from None
        else:
            if value not in MODES:
                raise QueryError(f"--mode must be one of {MODES}")
            mode = value
    if not rest:
        raise QueryError("raw needs at least one es.exe option, e.g. raw -get-everything-version")
    return rest, timeout, mode


def main(argv: Optional[Sequence[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    # A bare query (anything that is not a subcommand/help flag) means "search".
    if not argv or argv[0] not in _SUBCOMMANDS | {"-h", "--help"}:
        argv = ["search"] + argv
    if argv[0] == "raw":
        try:
            es_args, timeout, mode = _parse_raw(argv[1:])
            # One shell argument containing spaces (e.g. a folder path) must stay one es.exe
            # argument; es.exe parses its own command line, so re-quote it.
            es_args = [_quote(a) if any(c.isspace() for c in a) and '"' not in a else a
                       for a in es_args]
            rc, out = run_es_raw(es_args, timeout, mode)
        except EverythingError as exc:
            print(f"everything_search: {exc}", file=sys.stderr)
            return exc.exit_code
        if out:
            print(out)
        mapped = _RAW_EXIT_MAP.get(rc, EsCommandError.exit_code)
        if mapped not in (0, 9):
            print(f"everything_search: es.exe exited with {rc} "
                  f"({_ES_ERRORS.get(rc, 'see es.exe -help')})", file=sys.stderr)
        return mapped
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        if args.cmd == "doctor":
            return doctor(args.json)
        if args.cmd == "version":
            rep = {"helper": __version__}
            rc, out = run_es_raw(["-version"], 15)
            rep["es"] = out if rc == 0 else "unavailable"
            instance = validate_instance(None)
            rc, out = run_es_raw((["-instance", instance] if instance else [])
                                 + ["-get-everything-version"], 15)
            rep["everything"] = out if rc == 0 else f"unreachable (error {rc})"
            print(json.dumps(rep, indent=2))
            return 0
        if args.cmd == "count":
            print(count(_query_from(args), timeout=args.timeout, mode=args.mode,
                        instance=args.instance, regex=args.regex, case=args.case,
                        whole_word=args.whole_word, match_path=args.match_path))
            return 0

        fmt = "json" if args.json else args.format
        results = search(
            _query_from(args), max_results=args.max_results, files_only=args.files_only,
            folders_only=args.folders_only, sort=args.sort, sort_descending=args.desc, fmt=fmt,
            columns=args.columns, offset=args.offset, regex=args.regex, case=args.case,
            whole_word=args.whole_word, match_path=args.match_path, instance=args.instance,
            timeout=args.timeout, autostart=not args.no_autostart, mode=args.mode,
            es_args=args.es_arg, verbose=args.verbose)
        if fmt == "json":
            if args.compact:
                print(json.dumps(results, ensure_ascii=False, separators=(",", ":")))
            else:
                print(json.dumps(results, indent=2, ensure_ascii=False))
        elif fmt == "csv":
            sys.stdout.write(results)
        else:
            for item in results:
                print(item)
        empty = (not results) if fmt != "csv" else (len(results.strip().splitlines()) <= 1)
        return 9 if (args.fail_if_empty and empty) else 0
    except EverythingError as exc:
        print(f"everything_search: {exc}", file=sys.stderr)
        return exc.exit_code


if __name__ == "__main__":
    sys.exit(main())
