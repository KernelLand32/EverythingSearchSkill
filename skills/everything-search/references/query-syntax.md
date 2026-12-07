# Query syntax — writing queries that match

[← Skill](../SKILL.md) · [Helper usage](helper-usage.md) · [Troubleshooting](troubleshooting.md)

Everything's query language, as verified against Everything 1.5.0.1424b / es.exe 1.1.0.37.
Examples marked ✔ were executed against the live index when this page was written.

---

## 1. The traps first (each one silently returns nothing or the wrong thing)

| You wrote | What happens | Write instead |
|---|---|---|
| `foo (a\|b)` | Parentheses are **literal characters** → 0 results ✔ | `foo <a\|b>` — grouping is `< >` |
| `!node_modules` | Excludes only *names* containing `node_modules`; files inside such a directory stay ✔ | `!path:node_modules` |
| `a b\|c` | Parsed as `a (b\|c)` — OR binds **tighter** than the implicit AND ✔ | Always group explicitly: `a <b\|c>` |
| `-something` or `/ad` as a token | Treated by es.exe as an **option** (could be `-reindex`!) → the helper rejects it with `QueryError` | `!something` for NOT; use `-f`/`-d` for files/folders |
| `d:\dir name\` (unquoted spaces) | Works as AND of words, but loosely | `path:"d:\dir name\"` ✔ |
| A re-quoted multi-term query (one quoted shell argument handed to es.exe by hand) | es.exe matches **nothing** ✔ — it parses its own command line | Let the helper build the command line; never hand-quote |
| `-n 5` combined with a skip option | `-n` behaves as an *end index*; paging returned nothing ✔ | `--offset N -n M` in the helper (uses the viewport options) |
| Unescaped `\t`/`\n` in a Python/PowerShell string | Becomes a control character; the helper rejects it ✔ | Raw strings (`r"d:\tests\"`) |

Case: matching is **case-insensitive** by default; `case:` or the helper's `--case` flag makes it case-sensitive ✔. (The short form `-i` also means *match case* — the opposite of grep's `-i`.)

---

## 2. Operators

| Syntax | Meaning | Example |
|---|---|---|
| `a b` | AND | `ffmpeg exe` |
| `a\|b` | OR (use `< >` to scope it) | `ext:log <old\|bak>` |
| `!a` | NOT (on the *name* unless prefixed) | `*.dll !debug` |
| `<a b\|c>` | Grouping | `proxy <debug\|trace> ext:log` ✔ |
| `"a b"` | Phrase / protects spaces | `"spaced name.md"` ✔ |
| `*` `?` | Wildcards | `test_*.py`, `_fixtur?.py` ✔ |

## 3. Scoping to a place

| Syntax | Meaning | Example |
|---|---|---|
| `path:"C:\dir\"` | Path contains this text (recursive) | `path:"C:\Projects\demo\" ext:md` ✔ |
| `parent:"D:\dir"` | Direct children only | `parent:"C:\Projects\demo\tests" file:` ✔ |
| `C:\dir\ term` | Path prefix as a bare term | `C:\Projects\demo\ *.md` |
| `!path:text` | Exclude any path containing text | `!path:node_modules !path:.git` ✔ |
| `-p` / `match_path=True` | Match every term against the full path | `-p "tools ffmpeg"` |

The **folder-inventory idiom**: `path:"<folder>\" file:` — the trailing backslash
before the closing quote is intentional and supported ✔.

## 4. Filtering by attributes

| Syntax | Meaning | Example |
|---|---|---|
| `ext:a;b` | Extensions | `ext:md;py` ✔ |
| `file:` / `folder:` | Files only / folders only | `path:"C:\x\" folder:` ✔ (or `-f`/`-d`) |
| `size:>3kb`, `size:1kb..1mb` | Size (units `kb mb gb`, 1024-based) | `ext:log size:>100mb` ✔ |
| `dm:today`, `dm:2026-10-01..2026-10-13` | Date modified (also `dc:` created, `da:` accessed) | `dm:thisweek *.mkv` ✔ |
| `wfn:name` / `exact:"name"` | Whole filename (wildcards allowed) | `wfn:"ffmpeg.exe"` ✔ |
| `startwith:` / `endwith:` | Name prefix / suffix | `startwith:test_` ✔ |
| `case:` | Case-sensitive term | `case:README` ✔ |
| `regex:pattern` (or `-r`) | Regular expression on the name | `regex:^test_.*\.py$` ✔ |

Combine freely: `path:"C:\Projects\demo\" ext:md size:>10kb dm:thisweek !path:node_modules`.

---

## 5. Good defaults for agents

1. **Scope + limit.** A bare common word on a multi-million-file index returns noise. Add `path:`, `ext:` or
   `wfn:` and keep `-n` small (default 50).
2. **Exclude dependency trees:** `!path:node_modules !path:.git !path:.venv !path:__pycache__`.
3. **Exact tool lookup:** `wfn:"ffmpeg.exe"` then verify the candidate (`& $path -version`). Several installs
   are normal — present candidates, don't silently pick the first.
4. **Machine-readable answers:** `--json --columns size,date-modified` and sort explicitly.
5. **Index lag:** a file created in the last second may not be listed yet; retry shortly
   (see [troubleshooting](troubleshooting.md#new-files-not-showing-up)).
