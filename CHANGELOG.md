# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## 1.0.0 - 2026-12-08

First public release.

### Added
- The `everything-search` [Agent Skill](https://agentskills.io/) (`skills/everything-search/`): `SKILL.md`
  with `name`, `description`, `license`, `compatibility` and `metadata.version` frontmatter, plus
  `scripts/`, `references/` and `LICENSE.txt`.
- `scripts/everything_search.py`, a standard-library-only CLI and Python library around voidtools
  Everything's `es.exe`:
  - subcommands `search` (default), `count`, `doctor`, `version`, `raw`;
  - text, JSON (`--compact` for one line) and CSV output; ISO-8601 UTC dates; extra columns;
  - explicit sort direction; working paging (`--offset`); `--fail-if-empty`; `--query-env` for queries
    with shell-hostile quoting (`search` and `count`);
  - stable exit codes 0, 1, 2, 3, 4, 5, 9, also for `raw` and `doctor`;
  - option-injection guard: query words that `es.exe` would execute as options (`-reindex`, `-exit`,
    `/a-d`), control characters, empty queries and unsafe `--instance` values are rejected;
  - connection fallback through the interactive desktop for sandboxed agents (`--mode auto|direct|bridge`),
    and a single auto-start of Everything when it is not running (`--no-autostart` to disable);
  - discovery of `es.exe` / `Everything.exe` via `EVERYTHING_ES`, `EVERYTHING_EXE`, the Program Files
    folders and `PATH`; `EVERYTHING_INSTANCE` for named instances such as the 1.5 alpha's `1.5a`;
  - `doctor`: installation, connection, engine versions, latency and a round-trip search.
- `tools/install_skill.py`: install, update (`--agent`, `--dest`), verify (`--check`) or preview
  (`--dry-run`) the skill in agent skills folders; refuses to overwrite a folder holding another skill;
  folders linked to each other (junctions/symlinks) are installed once and listed as `linked`.
- `tools/build_release.py`: reproducible `dist/everything-search-<version>.zip`.
- Test suite (unit, live integration, every documented recipe, docs links, packaging and privacy checks,
  installer), GitHub Actions workflow, `SECURITY.md`, `CONTRIBUTING.md`, Apache-2.0 `LICENSE` and `NOTICE`.

### Verified with
- Everything 1.5.0.1424b and es.exe 1.1.0.37 on Windows 11; Python 3.8, 3.9, 3.10, 3.11, 3.12 and 3.14.

## Pre-release history

The helper was developed privately before this release; these internal versions were never published.
The notable fixes they contained are part of 1.0.0:

- Failures were silent in the original wrappers: es.exe's exit code and stderr are now always checked.
- Query tokens that es.exe would execute as options were passed through; they are now rejected.
- es.exe's sort direction is field-dependent; the helper always makes it explicit.
- `-n` combined with `-o` acts as an end index in es.exe; paging uses the viewport options instead.
- `c:Term` means "on drive C:", not case-sensitive (`case:Term`); recipes were corrected accordingly.
- Hung es.exe processes are terminated on timeout; the desktop bridge uses 64-bit-safe `ctypes` signatures.
