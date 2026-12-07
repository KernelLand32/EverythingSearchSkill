# Helper usage — `everything_search.py`

[← Skill](../SKILL.md) · [Query syntax](query-syntax.md) · [Troubleshooting](troubleshooting.md) · [Architecture](architecture.md)

One zero-dependency Python file that is both a **CLI** and an **importable library**.
Path: `scripts/everything_search.py` inside the skill folder (Python 3.8+, Windows, standard library only).

---

## 1. CLI

```text
python everything_search.py [search] QUERY… [options]       # a bare query means "search"
python everything_search.py count QUERY…                    # or: count --query-env NAME
python everything_search.py doctor [--json]
python everything_search.py version
python everything_search.py raw [--timeout S] [--mode M] ES_OPTIONS…
```

> A word that equals a subcommand (`count`, `doctor`, `version`, `raw`, `search`) must be searched as
> `search count`. Multi-word queries may be given as several arguments or one quoted string — they are
> joined with spaces. Use inner quotes for exact phrases: `'"my file.txt"'`.

### `search` options

| Option | Meaning |
|---|---|
| `-n, --max-results N` | Max results. Default **50**; `0` = unlimited (mind the size!) |
| `--offset N` | Skip the first N results (paging; see [architecture](architecture.md#paging)) |
| `-f, --files-only` / `-d, --folders-only` | Mutually exclusive filters |
| `--sort FIELD` `--desc` | Fields: `name path size extension date-created date-modified date-accessed attributes run-count date-recently-changed` (aliases `date`, `ext`, `created`, `accessed`). **Direction is always explicit**: ascending unless `--desc` |
| `--format text\|json\|csv`, `--json` | Output shape (default `text`: one path per line) |
| `--compact` | JSON on a single line, no indentation (measured ~12% smaller on a typical 20-row result with two columns; paths dominate the size) |
| `--columns a,b` | Extra columns for json/csv: `size date-modified date-created date-accessed extension attributes run-count` |
| `-r, --regex` · `-i, --case` · `-w, --whole-word` · `-p, --match-path` | Matching modes. `-i`/`--case` makes matching **case-sensitive** (es.exe convention; the default is case-insensitive) |
| `--query-env NAME` | Read the query from an environment variable (immune to shell quoting) |
| `--es-arg RAW` | Insert raw `es.exe` option text before the query (repeatable). Escape hatch for options the helper does not wrap |
| `--instance NAME` | Named Everything instance, e.g. `1.5a` for the Everything 1.5 alpha (validated: no whitespace, quotes or leading `-`/`/`, because it is part of es.exe's raw command line). Defaults to `EVERYTHING_INSTANCE`; `--instance ""` ignores that variable |
| `--timeout S` | Seconds to allow `es.exe` (default 30) |
| `--mode auto\|direct\|bridge` | Connection strategy (default `auto`; see below) |
| `--no-autostart` | Never launch `Everything.exe` |
| `--fail-if-empty` | Exit 9 when nothing matched |
| `-v, --verbose` | Print the exact `es.exe` command line to stderr |

Examples:

```powershell
$ev = 'C:\path\to\everything-search\scripts\everything_search.py'   # adjust to your install

python $ev "C:\Projects\demo\ *.md !path:node_modules !path:.git" -f -n 50
python $ev "ext:log dm:today" --sort date-modified --desc -n 10
python $ev "ext:mkv size:>1gb" --json --columns size,date-modified
python $ev 'wfn:"ffmpeg.exe"' -f -n 20                      # exact filename
python $ev "ext:json" -n 100 --offset 200 --sort path       # 3rd page of 100
python $ev '^app_debug.*\.log\.\d+$' -r                      # -r = whole query is a regex (or use the regex: prefix)
python $ev "ext:onnx" --format csv --columns size > models.csv
python $ev count "ext:onnx"
python $ev raw -get-folder-size "C:\Projects\demo"
```

### Output shapes

| Format | Shape | Notes |
|---|---|---|
| `text` | one path per line | folders end with `\` |
| `json` | array of objects with `filename` + requested columns | `date_*` are **ISO-8601 UTC** (`2026-09-18T09:50:01.770117Z`) |
| `csv` | es.exe's CSV text (header always present) | with date columns, dates are **ISO-8601 UTC** too (`2026-09-18T09:50:01`) |

Output is UTF-8 on stdout. PowerShell 5.1 decodes native output with the OEM code page — set
`[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)` first if paths contain non-ASCII text.

### `doctor`

Checks es.exe, the IPC connection (direct or desktop bridge), installed engine versions (warns if
several differ), a latency sample, and a round-trip search for the script itself. `PASS/WARN/INFO/FAIL`
per line; exit 0 if no `FAIL`, 3 if es.exe is missing, else 4. `--json` for machines.

### `raw`

Passes everything after the optional `--timeout/--mode` to `es.exe` and prints stdout. An argument that contains whitespace (a quoted path such as `"C:\My Folder"`) is re-quoted so it stays one es.exe argument; everything else is passed unchanged. For version
probes and the options in [es-cli-reference.md](es-cli-reference.md). The exit code follows the helper's
scheme so callers need only one table: es.exe 0 → 0, 7/8 → 4 (unreachable), 9 → 9 (no results, with
`-no-result-error`), anything else → 1 with `es.exe exited with N (meaning)` on stderr. (es.exe's own 4 and
5 mean something else than the helper's 4 and 5, which is why they are mapped.) The Python `run_es_raw()`
returns es.exe's own code.
**State-changing options (`-reindex`, `-exit`, `-save-db`, `-set-run-count`, …) run exactly as typed — use
only when the task authorises it.**

### Connection modes

1. `direct` — run `es.exe` normally. Works from ordinary shells.
2. `bridge` — create the process on the interactive `winsta0\Default` desktop. Needed when the caller lives
   on an isolated desktop (some agent sandboxes), where direct calls fail with *error 8*. No stderr capture.
3. `auto` (default) — direct first; on error 8 retry through the bridge; if Everything is genuinely not
   running, start it (unless `--no-autostart`) and wait up to 10 s; remember which mode worked.

---

## 2. Python API

```python
import sys; sys.path.insert(0, r"C:\path\to\everything-search\scripts")
from everything_search import search, count, EverythingError
```

```python
search(query, max_results=50, files_only=False, folders_only=False, sort=None,
       sort_descending=False, json_mode=False, *, fmt=None, columns=None, offset=0,
       regex=False, case=False, whole_word=False, match_path=False, instance=None,
       timeout=30.0, autostart=True, mode="auto", es_args=(), verbose=False)
```

| Returns | When |
|---|---|
| `list[str]` | `fmt="text"` (default) |
| `list[dict]` | `fmt="json"` or legacy `json_mode=True` |
| `str` | `fmt="csv"` |

`count(query, **flags) -> int` · `status() -> dict` · `doctor(as_json=False) -> int` ·
`run_es_raw(args, timeout, mode) -> (rc, text)`.

```python
rows = search(r"path:C:\Projects\demo\ ext:py", fmt="json", columns=["size", "date-modified"], max_results=0)
big  = [r["filename"] for r in rows if r["size"] > 1_000_000]

# Folder inventory (note the trailing backslash before the closing quote):
files = search(f'path:"{folder}\\" file:', max_results=0)
```

### Errors — nothing is swallowed

| Exception | CLI exit | Raised when |
|---|---:|---|
| `QueryError` (also a `ValueError`) | 2 | empty query, `-`/`/`-prefixed token, unknown sort/column, files+folders both set, invalid instance name |
| `EsNotFoundError` | 3 | es.exe missing (set `EVERYTHING_ES` to override) |
| `EverythingNotRunningError` | 4 | es.exe cannot reach Everything (error 7/8), after bridge + auto-start attempts |
| `EsTimeoutError` | 5 | `timeout` elapsed |
| `EsCommandError` (`.returncode`, `.stderr`) | 1 | es.exe returned any other non-zero code |

All derive from `EverythingError`. A search with **no matches is not an error** — it returns `[]`.

```python
try:
    hits = search(user_query)
except EverythingError as exc:
    hits = fallback_walk()          # e.g. fall back to os.walk on a known folder
```

### Why a query may not start a token with `-`

`es.exe` is given the query as raw command-line text, so a token like `-reindex` or `-exit` would be run as
an **option**. The helper rejects such queries (`QueryError`); use `!term` for NOT. Deliberate options go
through `es_args=[...]` / `--es-arg`.

---

## 3. Environment variables

| Variable | Effect |
|---|---|
| `EVERYTHING_ES` | Full path to `es.exe` (checked first; must exist) |
| `EVERYTHING_EXE` | Full path to the `Everything.exe` used for auto-start |
| `EVERYTHING_INSTANCE` | Default named instance (e.g. `1.5a`); an explicit `--instance` / `instance=` wins |

---
