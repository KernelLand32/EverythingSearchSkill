---
name: everything-search
description: "Find files and folders anywhere on a Windows machine in milliseconds using the voidtools Everything index (es.exe). Use when a task needs to LOCATE files by name, extension, size, or date across drives or large directory trees - 'find all .pst files', 'where is the largest log file', 'recently modified files under a folder', 'which folders contain node_modules', 'does a file named X exist anywhere'. Prefer this over recursive crawls (Get-ChildItem -Recurse, os.walk, find, glob across trees) when the target may live outside the current directory or the tree is large. Not for searching file CONTENTS - Everything matches file and folder names only; use grep/ripgrep for text inside files."
license: Apache-2.0
compatibility: "Windows only. Requires Python 3.8+ (standard library only), voidtools Everything 1.4 or 1.5 running (app or service), and the Everything command-line client es.exe (winget install voidtools.Everything.Cli)."
metadata:
  version: "1.0.0"
---

# Everything Search - instant host-wide file lookup

voidtools Everything keeps an in-memory index of every file name on the machine's NTFS volumes,
so lookups across millions of files take milliseconds instead of minutes. This skill ships one
helper script that wraps Everything's `es.exe` client safely (option-injection guard, exit-code
checking, UTF-8 output, sandbox fallback):

```text
python scripts/everything_search.py QUERY [options]
```

**Paths in this file are relative to this skill's folder** - the folder you loaded this
`SKILL.md` from (its location depends on the agent, e.g. `<home>\.claude\skills\everything-search`
or `<project>\.agents\skills\everything-search`). Your working directory is usually somewhere
else, so in every command replace `scripts/everything_search.py` with the script's **absolute
path in double quotes**, for example
`python "C:\path\to\skills\everything-search\scripts\everything_search.py" doctor`.
If `python` is not on PATH, use `py -3` instead.

More detail, loaded only when needed:

- [references/query-syntax.md](references/query-syntax.md) - query operators, filters, and the traps that return nothing
- [references/helper-usage.md](references/helper-usage.md) - every CLI flag, output formats, and the Python API
- [references/troubleshooting.md](references/troubleshooting.md) - symptoms, causes, fixes (error 8, sandboxes, index lag)
- [references/es-cli-reference.md](references/es-cli-reference.md) - raw `es.exe` options the helper does not wrap
- [references/architecture.md](references/architecture.md) - verified `es.exe` behaviour and design decisions

## When to use

| Situation | Use |
| --- | --- |
| Find files anywhere on the host (any drive, outside the workspace) | this skill |
| Filter a huge tree (all `.md` on a drive, minus `node_modules`) | this skill |
| Enumerate a directory you already know | `ls` / glob / your file tools |
| Find text *inside* files | grep / ripgrep (Everything matches names only) |

## First run

Check the installation once per session before relying on results:

```text
python scripts/everything_search.py doctor
```

Exit 0 means healthy. Exit 3 means `es.exe` is missing; exit 4 means some other check failed
(read the `[FAIL]` lines - usually Everything is not reachable). One retry is allowed: if the
`Engine installs` line mentions an `Everything 1.5a` folder, run `doctor` again with
`EVERYTHING_INSTANCE` set to `1.5a` (see rule 8). Otherwise tell the user what `doctor` reported
and stop - do not install software or start services yourself unless the user asks you to (see
[Prerequisites](#prerequisites)).

## Recipes

They work unchanged in PowerShell, cmd and bash (double quotes only, no variables). Replace
`scripts/everything_search.py` with the script's absolute path (see above) unless your working
directory is the skill folder, and `C:\Projects\demo\` with the folder you want to search.

```text
# Files by pattern under a folder (keep the space after the trailing backslash), capped
python scripts/everything_search.py "C:\Projects\demo\ *.md !path:node_modules" -n 20

# Largest log files, as compact JSON with size and date (use --json whenever a program parses it)
python scripts/everything_search.py "ext:log size:>1mb" --sort size --desc -n 10 --json --compact --columns size,date-modified

# Recently modified files under a folder, newest first
python scripts/everything_search.py "C:\Projects\demo\ dm:thisweek !path:node_modules !path:.git" -f --sort date-modified --desc -n 20

# Folders only / files only
python scripts/everything_search.py -d "wfn:node_modules" -n 20
python scripts/everything_search.py -f "wfn:*.ps1 path:C:\Projects\demo\ !path:node_modules" -n 20

# Does a file with this exact name exist anywhere? (exit 9 = no)
python scripts/everything_search.py -f "wfn:notepad.exe" -n 20 --fail-if-empty

# Count matches
python scripts/everything_search.py count "ext:dll"

# Health check - run first when a search misbehaves
python scripts/everything_search.py doctor
```

Queries that need inner quotes (`path:"C:\My Folder\"`) are shell-specific. Pass them through an
environment variable instead (`search` and `count` accept `--query-env NAME` in place of the
query). Set the variable in the same command, because many agent shells do not keep variables
between calls:

```text
PowerShell:  $env:EV_Q = 'path:"C:\My Folder\" ext:md'; python "<script>" --query-env EV_Q -n 20
bash:        EV_Q='path:"C:\My Folder\" ext:md' python "<script>" --query-env EV_Q -n 20
cmd:         set "EV_Q=path:"C:\My Folder\" ext:md" && python "<script>" --query-env EV_Q -n 20
```

## Rules of thumb (the zero-result traps)

1. **Always scope** with a folder prefix (`C:\Projects\demo\ ` - trailing backslash, then a space)
   or `ext:` / `wfn:`, and always pass `-n N` to cap output.
2. **Exclude dependency trees** with `!path:node_modules` (also `!path:.git`, `!path:.venv`).
   Plain `!node_modules` only excludes *names*, not files inside such folders.
3. **Group with `< >`, not `( )`**: `ext:log <old|bak>`. Parentheses are literal characters.
4. **Matching is case-insensitive by default.** For case-sensitive matching use `case:Term` or
   the `--case` flag. Note: the short form `-i` means *match case* here (es.exe convention), the
   opposite of grep's `-i`. A bare drive-letter prefix such as `d:Term` means "on drive D:", not
   case-sensitivity.
5. **Query words may not start with `-`** (es.exe would run them as options; the helper rejects
   them with exit 2). Use `!term` for NOT.
6. Useful filters: `size:>10mb`, `dm:today` (modified), `dc:thisweek` (created), `wfn:name.ext`
   (whole file name), `--sort size --desc`. Dates in JSON/CSV output are UTC.
7. **Sandboxed shells**: if `doctor` reports "only via the ... desktop bridge", add `--mode bridge`
   to every call to skip the failing direct attempt.
8. **Named instance**: current 1.5 builds use the default instance (nothing to set), but older
   1.5 *alpha* builds listen as instance `1.5a`. If `doctor`
   lists an `Everything 1.5a` install and cannot connect, add `--instance 1.5a` to your calls (or
   suggest the user sets `EVERYTHING_INSTANCE=1.5a` permanently).
9. A file created within the last second may not be indexed yet; retry once after a moment.
10. Several hits for a tool name (`wfn:python.exe`) are normal - present the candidates rather
    than silently picking the first.

## Exit codes (interpret before retrying)

| Code | Meaning | Action |
| ---: | --- | --- |
| 0 | Success (an empty result is still 0 unless `--fail-if-empty`) | Proceed |
| 1 | es.exe reported an error | Read the message; usually the query or an `--es-arg` |
| 2 | Bad query/option rejected before running | Fix the query (see references/query-syntax.md) |
| 3 | es.exe not found | Report it; the user can install it or set `EVERYTHING_ES` |
| 4 | Everything unreachable (from `doctor`: any failed check) | The helper already retried through the desktop bridge and, for searches, may have tried to start Everything once. Apply rule 8 if it fits; otherwise report it and stop - do not restart services or reinstall anything |
| 5 | Timed out | Narrow the query; add scoping or `--timeout 60` |
| 9 | No matches and `--fail-if-empty` given | The expected "does not exist" answer |

`raw` and `doctor` use the same codes.

## Safety boundaries

- The helper only **reads** the index. Never run state-changing raw commands (`raw -reindex`,
  `-exit`, `-save-db`, `-set-run-count`, settings changes) unless the user explicitly asks; the
  Everything engine is owned by the user.
- Search results reveal file names and paths. Report only what the task needs, and do not
  enumerate private folders (other users' profiles, password stores, mail archives) without a
  task-related reason.
- Do not install, upgrade or reconfigure Everything or `es.exe` without the user's approval.

## Python API (for composing results in a script)

```python
import sys
sys.path.insert(0, r"C:\path\to\everything-search\scripts")  # this skill's scripts folder
from everything_search import search, count, EverythingError

paths = search(r"C:\Projects\demo\ *.md", max_results=20, files_only=True)        # -> list[str]
rows = search("ext:log size:>1mb", fmt="json", columns=["size"], sort="size", sort_descending=True)
```

Failures raise `EverythingError` subclasses (never a silent empty list); no match returns `[]`.
Full signature and error table: [references/helper-usage.md](references/helper-usage.md).

## Prerequisites

| Requirement | How to get it |
| --- | --- |
| Windows 10/11 (or Windows Server) | - |
| Python 3.8+ on PATH (`python` or `py -3`) | python.org or `winget install Python.Python.3.13` |
| voidtools Everything 1.4 or 1.5, running | `winget install voidtools.Everything` |
| `es.exe` command-line client | `winget install voidtools.Everything.Cli` |

Environment overrides: `EVERYTHING_ES` (path to es.exe), `EVERYTHING_EXE` (Everything.exe used
for auto-start), `EVERYTHING_INSTANCE` (default named instance).
