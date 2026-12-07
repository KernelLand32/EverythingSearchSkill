# Troubleshooting

[← Skill](../SKILL.md) · [Helper usage](helper-usage.md) · [Query syntax](query-syntax.md) · [Architecture](architecture.md)

**First step, always:** `python scripts/everything_search.py doctor` (path relative to the skill folder) — it reports es.exe,
the connection mode, engine versions, latency and a round-trip search, and says what is wrong.

## Symptom table

| Symptom | Likely cause | Fix |
|---|---|---|
| Exit **4** / `EverythingNotRunningError` / es.exe *Error 8: Everything IPC not found* | Everything is not running, **or** it runs as a named instance (1.5 alpha: `1.5a`), **or** the caller is on an isolated desktop (agent sandbox) | The helper already retries via the desktop bridge and auto-starts Everything once. If it still fails: run `doctor`; start Everything (`Everything.exe -startup`) or check the `Everything` service is *Running*; for the 1.5 alpha set `EVERYTHING_INSTANCE=1.5a`. With an instance set, auto-start is disabled by design |
| Exit **2** `QueryError: … starts with '-'` | A query token like `-foo` would be an es.exe *option* | Use `!foo` for NOT. For deliberate options use `--es-arg` / `es_args` |
| Exit **2** `unknown sort field` | Typo; es.exe would otherwise ignore or reject it | Valid fields are listed in the error message |
| Exit **5** timeout | Machine under load (es.exe start-up alone can vary from ~0.1 s to several seconds), or a huge unlimited result | Raise `--timeout`; lower `-n`; scope the query |
| **Zero results** but the file exists | (a) Overly strict filter; (b) parentheses used for grouping; (c) `!name` used where `!path:` was meant; (d) volume/folder not indexed; (e) file created < 1 s ago | See [query syntax §1](query-syntax.md#1-the-traps-first-each-one-silently-returns-nothing-or-the-wrong-thing). Test the bare filename first. Check Tools ▸ Options ▸ Indexes for the volume |
| Too many / irrelevant results | Unscoped common word | Add `path:`, `ext:`, `wfn:`, `!path:node_modules`, and `-n` |
| Wrong ordering | Direction used to depend on the field (es.exe defaults size/dates to *descending*) | Fixed: direction is now always explicit; use `--desc` for newest/largest first |
| Paging (`--offset`) returns nothing | Only affects hand-written `-n N -o M` es.exe commands (`-n` is an end index) | Use the helper's `--offset`, which uses `-viewport-offset/-viewport-count` |
| Garbled non-ASCII in PowerShell 5.1 | Console decodes native output as the OEM code page | `[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)` before the call |
| Dates look hours off vs. Explorer/`Get-Item` | Helper dates (json **and** csv) are **UTC**; Windows tools show local time | Convert with `datetime.astimezone()` / `.ToLocalTime()` |
| Exit **3** / *es.exe was not found* | The Everything command-line client is not installed, or not on PATH | `winget install voidtools.Everything.Cli`, or set `EVERYTHING_ES` to the full path of `es.exe` |
| `python` opens the Microsoft Store or is not found | Python not installed / only the Store alias exists | Install Python 3.8+ or use `py -3` |
| *Windows-only* error under WSL/Linux/macOS | Everything is a Windows program | From WSL call the Windows interpreter: `python.exe scripts/everything_search.py …` |
| `doctor` WARN: multiple Everything engines | Several installs (e.g. 1.4 portable + 1.5 service) | Run only one engine at startup; auto-start prefers the first standard location |

## New files not showing up

Everything follows the NTFS USN journal, so changes normally appear within about a second.
If they don't:

1. Retry after a second or two.
2. Confirm the volume is NTFS and indexed (Everything ▸ Tools ▸ Options ▸ Indexes ▸ NTFS). ReFS, network
   shares and FAT/exFAT drives need a folder/refresh index and update on a schedule.
3. Last resort: force a rescan — **state-changing, do it only when authorised** —
   `python scripts/everything_search.py raw -reindex`.

## Running from an agent sandbox

Sandboxed processes frequently run on a different Windows desktop. `es.exe` reaches Everything with window
messages, which cannot cross desktops, hence *error 8* even though Everything is up. The helper handles this
automatically (`--mode auto`: direct → `winsta0\Default` bridge). Things to know:

- Bridge runs cannot capture stderr, so messages come from a built-in table of es.exe exit codes.
- `--mode bridge` forces it; `--mode direct` forbids it. An explicit mode never changes what later `auto`
  calls do.
- The mode `auto` learns is remembered only **inside one process**. Each CLI call is a new process, so from a
  sandbox every `auto` call pays for one failing direct attempt first. If `doctor` reports "only via the …
  desktop bridge", pass `--mode bridge` on every call. (A cross-process cache was considered and rejected: a
  stale entry would mis-route callers that are not sandboxed.)
- In bridge mode `count` cannot read es.exe's stdout, so it counts by exporting **every** match — keep counted
  queries scoped.
- If `CreateProcessW` itself is denied (policy), the bridge raises `EverythingError` — there is no further
  fallback; run the search from the interactive session.

## Collecting a good bug report

Run these from the skill folder and attach the output. Review it first: paths in the output may reveal
folder and user names, so redact anything private before sharing it publicly.

```powershell
python scripts/everything_search.py doctor --json
python scripts/everything_search.py <your query> -v     # prints the exact es.exe command line
python scripts/everything_search.py version
```
