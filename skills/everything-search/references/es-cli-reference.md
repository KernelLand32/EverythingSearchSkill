# Raw `es.exe` / `Everything.exe` reference

[← Skill](../SKILL.md) · [Helper usage](helper-usage.md) · [Query syntax](query-syntax.md) · [Architecture](architecture.md)

> **Most work should go through the helper** (`everything_search.py`, see [helper-usage](helper-usage.md)): it
> handles quoting, connection fallbacks, exit codes and parsing. Use this page for the `es.exe` features the
> helper does not wrap — journal/change tracking, run counts, folder sizes, DB control — via
> `everything_search.py raw …` or `es.exe` directly.
>
> Option tables below were diffed against the installed `es.exe -help` (1.1.0.37, 291 lines) on 2026-11-12:
> every `es.exe` option listed exists. Section 8 (`Everything.exe` options) is **not** in `es.exe -help` and is
> taken from upstream documentation.

---

## 1. Where things usually live

| Component | Typical location | Notes |
|---|---|---|
| Everything engine | `%ProgramFiles%\Everything\Everything.exe` — 1.4 and current 1.5 builds (verified with 1.5.0.1424b), default instance; `%ProgramFiles%\Everything 1.5a\Everything64.exe` — older 1.5 alpha builds, named instance `1.5a` | Runs as an app, a tray process, and/or the `Everything` Windows service |
| `es.exe` CLI | On `PATH` after `winget install voidtools.Everything.Cli`, or next to `Everything.exe` | The helper checks `EVERYTHING_ES`, the Program Files folders, then `PATH` |

Ask the tools themselves: `es.exe -get-everything-version` (e.g. `1.5.0.1424`) and `es.exe -version`
(e.g. `1.1.0.37`). The engine must be running for any query; if not, `es.exe` exits **8**. The 1.5 alpha
runs as the named instance `1.5a` by default — add `-instance 1.5a` (helper: `--instance 1.5a` or
`EVERYTHING_INSTANCE=1.5a`).

## 2. Basic use

```powershell
$es = (Get-Command es.exe).Source        # or the full path to es.exe
& $es -n 20 -sort path-ascending 'ffmpeg.exe'
$hits = @(& $es -n 50 'ffmpeg.exe' 2>$null); $rc = $LASTEXITCODE      # always check $rc
```

- Pass the whole query as **raw text** after the options; do not wrap multi-term queries in one quoted string
  (matches nothing — [architecture #1](architecture.md)).
- `@(…)` keeps one result an array in PowerShell.
- Exit codes: 8 engine not found · 7 IPC query failed · 6 unknown switch · 5 cannot create export file ·
  4 missing switch parameter · 9 no results (only with `-no-result-error`).

## 3. Matching & limiting

| Option | Meaning |
|---|---|
| `-r <search>`, `-regex <search>` | Regular-expression search |
| `-i`, `-case` | Match case |
| `-w`, `-ww`, `-whole-word(s)` | Whole words |
| `-p`, `-match-path` | Match full path + name |
| `-a`, `-diacritics` | Match diacritics |
| `-prefix` / `-suffix` | Match start / end of words |
| `-ignore-punctuation` / `-ignore-whitespace` | Ignore in filenames |
| `-n <N>`, `-count <N>` | Maximum number of results (**an end index when combined with `-o`** — don't combine) |
| `-viewport-offset <N>` + `-viewport-count <M>` | **Paging**: skip N, show M |
| `-path <p>` / `-parent-path <p>` / `-parent <p>` | Under a path / in a path's parent / direct children |
| `/ad` · `/a-d` · `/a[RHSDAVNTPLCOIEUPM]` | Folders only · files only · DIR-style attributes (`-` negates) |

Attribute letters: R read-only, H hidden, S system, D directory, A archive, V device, X no-scrub, N normal,
T temporary, L reparse point, C compressed, O offline, I not content-indexed, E encrypted, U unpinned,
P pinned, M recall-on-access.

## 4. Sorting

`-sort <name>[-ascending|-descending]` with `name path size extension date-created date-modified date-accessed
attributes run-count date-recently-changed`; `-s` = by full path. DIR style: `/on /o-n /os /o-s /oe /o-e /od /o-d`.

> **Always give the direction explicitly.** Without it `size` and the date fields sort **largest/newest first**
> while `name`/`path` sort ascending. (The helper always emits an explicit direction.)

## 5. Columns & formatting

| Option | Adds / sets |
|---|---|
| `-name` `-path-column` `-full-path-and-name` | name · path · full path (default) |
| `-extension` `-size` | extension · size |
| `-date-created` `-dc`, `-date-modified` `-dm`, `-date-accessed` `-da` | dates |
| `-attributes` `-run-count` `-date-run` `-date-recently-changed` `-rc` `-filelist-filename` | misc columns |
| `-<property-name>`, `-add-columns A;B` | any Everything property column |
| `-size-format 0-3` | 0 auto · 1 bytes · 2 KB · 3 MB |
| `-date-format 0-6` | 0 auto · 1 ISO-8601 (local) · 2 FILETIME · **3 ISO-8601 (UTC)** · 4 user locale · 5 ISO local full-resolution · 6 ISO UTC full-resolution |
| `-highlight`, `-highlight-color`, `-no-digit-grouping`, `-double-quote` | display |
| `-viewport-offset/-count` | see §3 |

Per-column colour (`-<col>-color`) and width (`-<col>-width`, `-add-column-colors/-widths p=v;…`) switches
exist for console use; they are irrelevant to scripted use.

## 6. Output formats & exports

Display switches: `-json -csv -tsv -txt -efu -m3u -m3u8`. Export to a file instead of stdout:

```powershell
& $es -export-json 'C:\tmp\r.json' -n 100 -size -dm 'ext:exe ffmpeg'   # [{"filename":…,"size":…,"date_modified":<FILETIME>}]
& $es -export-csv  'C:\tmp\r.csv'  -n 100 'ext:mkv'
& $es -export-txt  'C:\tmp\r.txt'  -n 100 'ext:srt'
```

Export behaviour (measured): files are **UTF-8 without BOM** (`-utf8-bom` adds one), an empty JSON/TXT export
is a 0-byte file, CSV is header-only, folders end with `\` (`-no-folder-append-path-separator` removes it).
`-no-header` drops CSV/EFU/TSV headers. Prefer an export file over stdout: stdout uses the console code page.

## 7. Counts, sizes, run counts, DB, settings

```powershell
& $es -get-result-count 'ffmpeg.exe'          # number of matches
& $es -get-total-size 'ext:flac'              # total bytes of all matches
& $es -get-folder-size 'C:\Projects\demo'   # folder total
& $es -get-run-count  'C:\x\app.exe'          # read   (-set-run-count p N / -inc-run-count p change state)
& $es -timeout 5000 -get-result-count 'ext:exe'   # wait up to 5 s for the DB to load
& $es -save-db   ;  & $es -reindex            # persist DB · force rescan   (STATE-CHANGING)
& $es -save-settings ; & $es -clear-settings  # %APPDATA%\voidtools\es\es.ini
```

**Do not** change run counts, settings, the database or indexing unless the task authorises it.
Other switches: `-instance <name>` · `-ipc1/-ipc2/-ipc3` · `-pause/-more` · `-no-result-error` ·
`-exit` (asks Everything to exit — state-changing). `-` or `/` prefixes both work; internal hyphens are optional;
`-no-` disables a switch; `-instance=NAME` ≡ `-instance NAME`.

## 8. Journal / change tracking

Journal queries return **index changes**, not a current listing.

| Option | Meaning |
|---|---|
| `-j`, `-journal [filter]` | Show journal changes (wildcards ok) |
| `-get-journal-id` · `-get-journal-pos` | Current journal id · id + next change id |
| `-action-filter A;B` | `folder-create folder-delete folder-rename folder-move folder-modify file-create file-delete file-rename file-move file-modify` |
| `-watch` | Return when a match appears |
| `-from-journal-pos J C` · `-from-journal-id J` · `-from-change-id C` · `-from-date ISO` · `-from-yesterday/-today/-now` | Start point |
| `-to-journal-pos J C` · `-to-journal-id J` · `-to-change-id C` · `-to-date ISO` · `-to-today/-tomorrow/-now` | End point |
| `-after-journal-pos J C` · `-changed-today` · `-changed-yesterday` | Convenience ranges |

```powershell
& $es -j '*.dll' -from-today -action-filter 'file-create;file-modify'
```

## 9. `Everything.exe` options *(upstream docs; not shown by `es.exe -help`)*

| Option | Meaning |
|---|---|
| `-startup` | Run in background/tray |
| `-s "text"`, `-newwindow`, `-minimized` | Open the GUI with a search / new window / minimised |
| `-reindex`, `-quit` / `-exit` | Rebuild index · close Everything (state-changing) |
| `-install-service`, `-install-run-on-system-startup` | Administrative changes |
| `-create-file-list out.efu path` | Write an EFU list and exit |

## 10. Installing / updating (ask first — changes package state)

```powershell
winget install voidtools.Everything     --accept-package-agreements --accept-source-agreements
winget install voidtools.Everything.Cli --accept-package-agreements --accept-source-agreements   # es.exe + PATH
```

## 11. Sources

- `es.exe -help` of es.exe 1.1.0.37 (primary).
- <https://www.voidtools.com/support/everything/command_line_interface/> ·
  <https://www.voidtools.com/support/everything/command_line_options/> ·
  <https://www.voidtools.com/support/everything/searching/> · <https://github.com/voidtools/ES>
- Local measurements: [architecture](architecture.md).
