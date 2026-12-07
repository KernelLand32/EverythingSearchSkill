# Architecture & verified es.exe behaviour

[← Skill](../SKILL.md) · [Helper usage](helper-usage.md) · [Troubleshooting](troubleshooting.md)

Why `everything_search.py` is built the way it is. Everything below was **measured** on
Everything 1.5.0.1424b + es.exe 1.1.0.37 (2026-11-12), not taken from documentation; each item has a test.

## Shape

```text
 callers                     one implementation                          engine
 ───────                     ──────────────────                          ──────
 agent / CLI / import ────►  scripts/everything_search.py ──► es.exe ──IPC──► Everything (app or service)
                               validate_query → build raw command line
                               run (direct → bridge → autostart) → read UTF-8 export file
                               map exit code/stderr → typed exception → parse (text/json/csv)
```

Exactly one place touches `es.exe`. Wrappers in other languages should call the CLI (passing the query
through `--query-env`, which avoids every shell-quoting and PowerShell 5.1 encoding problem) rather than
re-implementing the launcher.

## Verified es.exe facts (and the decisions they forced)

| # | Fact | Decision |
|---|---|---|
| 1 | es.exe parses its **own** command line: a multi-term query passed as one quoted argument matches **nothing**; the same text as raw command-line text works. | The command line is built as a *string* and the query appended verbatim (`subprocess` with a list would re-quote it). Test: `test_query_is_appended_raw_never_requoted`. |
| 2 | Because of #1, a query token beginning with `-` is an es.exe **option** (`-reindex`, `-exit`, `-save-db`, `-set-run-count` are executable). | `validate_query` rejects `-`-prefixed tokens (outside double quotes) and `/a`/`/o` style switches, plus control characters and empty queries. Deliberate options go through `es_args`. A *quoted* `"-version"` is searched as text, not executed (verified). The `--instance` value is spliced into the same command line, so `validate_instance` rejects whitespace, quotes and a leading `-`/`/` (unvalidated, `--instance "x -reindex"` would run `-reindex`). The same check applies to `EVERYTHING_INSTANCE`. |
| 3 | Exit codes (4, 5, 6, 8, 9 reproduced; 7 is es.exe's documented "IPC query failed" and cannot be triggered safely): `0` ok · `4` *Expected switch parameter* (also an unknown sort value) · `5` *Failed to create output file* · `6` *Unknown switch* · `7` IPC query failed · `8` *Everything IPC not found* · `9` no results (only with `-no-result-error`). Messages go to **stderr** (an unknown switch also dumps the whole help to stdout). | Every call checks rc; 7/8 → `EverythingNotRunningError`, others → `EsCommandError(returncode, stderr)`. The previous wrappers ignored rc and stderr, so a typo'd sort or a stopped engine looked like "no results". |
| 4 | `-export-txt/-json/-csv` write **UTF-8 without BOM**; stdout uses the console code page. An empty JSON export is a **0-byte file** (not `[]`); an empty CSV is just the header; an empty TXT is 0 bytes. | Results always go through an export file in a private temp dir (removed in `finally`), read as `utf-8-sig`. Empty → `[]` / header-only CSV. |
| 5 | JSON `date_*` values are raw **FILETIME integers (UTC)**; CSV dates are locale-formatted unless `-date-format N` (1 = ISO local, **3 = ISO UTC**). | JSON dates are converted to ISO-8601 UTC (`…Z`); CSV requests `-date-format 3`, so both formats agree (test: `test_csv_and_json_dates_agree_in_utc`). |
| 6 | **Sort direction is field-dependent by default**: `-sort size` / `-sort date-modified` return largest/newest first; `name`/`path` ascending. | Direction is always explicit (`…-ascending` / `…-descending`), so `sort_descending=False` really means ascending. (The old PowerShell test "date-modified descending" was never the problem — it compared against live-written logs.) |
| <a id="paging"></a>7 | `-n N` acts as an **end index** when combined with `-o`: `-n 5 -o 10` → 0 results; `-n 15 -o 10` → 5. `-o` is not in `es.exe -help` at all. Only `-viewport-offset/-viewport-count` page correctly. | Paging uses the viewport options; `-n` is used only without an offset. The old reference guide's `-o/-offset` recipe was wrong. |
| 8 | Both `-sort-size-descending` (hyphenated) and `-sort size-descending` are accepted. | Helper emits the documented `-sort <name>-<dir>` form. |
| 9 | An **unknown** `-instance` gives rc 8 instantly — a safe way to test the failure path without stopping the real engine. | Used by the error-handling tests; auto-start is disabled whenever `--instance` is set. |
| 10 | `es.exe` start-up dominates latency and is **highly variable under load**: ~80 ms per call on an idle machine (2026-11-23), 0.3–2.5 s for the same query under load (2026-11-12). The index lookup itself is milliseconds. | No tight latency SLA in tests (the old 350 ms/400 ms assertions failed on a busy machine); `doctor` reports a sample; the helper adds no extra process spawns on the happy path (the old PowerShell wrapper paid PS start-up + a C# `Add-Type` compile on each call). |
| 11 | `%LOCALAPPDATA%\Microsoft\WindowsApps\es.exe` is a genuine copy (same size/version), not a stub. | Not treated as an error; `doctor` mentions it as INFO when it differs from the copy in use. Lookup order: `EVERYTHING_ES` → `%ProgramFiles%` / `%ProgramFiles(x86)%` (`Everything\`, `Everything\ES\`, `Everything 1.5a\`) → `PATH`. |
| 12 | es.exe does **not** treat `\"` as an escaped quote (unlike the MSVC argv rules): `path:"C:\dir\"` closes the quote, and `\"x -opt` keeps `-opt` inside the quoted text. | `validate_query` tokenises with the same plain quote-toggling rule, so a quote cannot be used to smuggle an option past the guard (test: `test_quoted_option_text_is_searched_not_executed`). |

## Connection strategy

```text
direct es.exe ── rc 0 ──────────────────────────────────────────────► done
   │ rc 8
   ▼
desktop bridge (CreateProcessW, lpDesktop = winsta0\Default, handles typed explicitly)
   │ rc 0 → remember "bridge" (auto mode only)            ── rc 8 ──┐
   ▼                                                                  ▼
Everything.exe not running? (tasklist) ── yes ► start -startup, poll -get-everything-version ≤10 s, retry
   │ still rc 7/8
   ▼
EverythingNotRunningError (exit 4)
```

Improvements over the old bridge: explicit `ctypes` argument types (the old code relied on default int
conversion for 64-bit handles), `WaitForSingleObject` result checked with `TerminateProcess` on timeout
(the old code discarded the wait result, so a hung es.exe was never noticed), `GetExitCodeProcess` so failures are visible, and
the bridge is now a *fallback* — direct calls capture stderr and are what normal shells need.

## Deliberate non-goals

- No daemon / cached process: the helper is stateless apart from the in-process connection-mode memory.
- No re-implementation of Everything's query language: queries are passed through, only guarded.
- No automatic `-reindex` / `-exit` / `-save-db`: state changes require an explicit `raw` call.
- Linux/macOS: the tool is Windows-only by nature (Everything + `es.exe`).

## Testing strategy

| Layer | File | Needs Everything? |
|---|---|---|
| Pure logic (validation, sorting, command building, FILETIME) | `tests/test_everything_search.py` Part 1 | no |
| Real engine against a self-built fixture (known sizes, mtimes, Unicode/space names) | Part 2 | yes |
| CLI as a subprocess (exit codes, stdout/stderr split) | Part 3 | yes |
| Documentation links and anchors | `tests/test_docs.py` | no |
| Skill format (frontmatter, references), packaging hygiene (licence headers, no private data) | `tests/test_package.py` | no |
| Agent skill: every recipe run live, shell neutrality, Python snippet | `tests/test_skill.py` | yes |
| Installer (copy, check, refusal cases) | `tests/test_install.py` | no |

The `tests/` folder lives in the source repository, next to (not inside) the installable skill folder.
Fixtures are created under `tests/_fixtures/run_<id>` and awaited until Everything reports the right size
*and* mtime — so the tests are deterministic and never depend on other folders' (changing) contents.
Tests that need a live Everything are **skipped** when it is unavailable (set `EVERYTHING_REQUIRE_LIVE=1`
to make that a failure instead).
