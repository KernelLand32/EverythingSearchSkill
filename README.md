# Everything Search — Agent Skill

[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
![Platform: Windows](https://img.shields.io/badge/platform-Windows-0078D6.svg)
![Python 3.8+](https://img.shields.io/badge/python-3.8%2B-3776AB.svg)

An [Agent Skill](https://agentskills.io/) that lets AI coding agents find files anywhere on a Windows
machine in milliseconds, using the in-memory file index of
[voidtools Everything](https://www.voidtools.com/). Instead of crawling directory trees
(`Get-ChildItem -Recurse`, `os.walk`, `find`), the agent asks Everything, which already knows every file
name on every NTFS volume.

```text
> find the largest .log files on this machine
python scripts/everything_search.py "ext:log size:>1mb" --sort size --desc -n 10 --json --columns size,date-modified
```

The skill bundles a single, dependency-free Python helper that wraps Everything's `es.exe` command-line
client and makes it safe and predictable for automated callers:

- **Loud failures** — every `es.exe` exit code and error message is checked; a stopped engine or a typo never
  looks like "no results". Stable, documented exit codes (0, 1, 2, 3, 4, 5, 9).
- **Option-injection guard** — `es.exe` parses its own raw command line, so a query word such as `-reindex`
  would be *executed*. The helper rejects those before anything runs.
- **Predictable output** — text, JSON or CSV; UTF-8 everywhere; dates in ISO-8601 UTC; sort direction always
  explicit; working paging.
- **Sandbox-aware** — when an agent runs on an isolated Windows desktop (where `es.exe` cannot reach
  Everything), the helper transparently retries through the interactive desktop.
- **Self-diagnosis** — `doctor` checks the installation, connection, versions and latency in one call.
- **Read-only by design** — agents are instructed never to reindex, reconfigure or install anything without
  the user's approval.

## Contents

- [Compatibility](#compatibility)
- [Installation](#installation)
- [Updating and uninstalling](#updating-and-uninstalling)
- [Usage](#usage)
- [Configuration](#configuration)
- [Troubleshooting](#troubleshooting)
- [Security and privacy](#security-and-privacy)
- [Repository layout](#repository-layout)
- [Development](#development)
- [Versioning and releases](#versioning-and-releases)
- [License](#license)

## Compatibility

| Component | Supported |
| --- | --- |
| Operating system | Windows 10 / 11, Windows Server 2016+ (Everything is Windows-only; from WSL, call the Windows `python.exe`) |
| Python | 3.8 or newer, standard library only (full test suite run on 3.8, 3.9, 3.10, 3.11, 3.12 and 3.14) |
| Everything | 1.4.x and 1.5.x, running as an app, tray process or service (verified with 1.5.0.1424) |
| `es.exe` | 1.1.0.x (verified with 1.1.0.37) |
| Agents | Any agent that supports the [Agent Skills](https://agentskills.io/) `SKILL.md` format and can run shell commands — e.g. Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, OpenCode, Windsurf, Cline, Roo Code |

## Installation

### 1. Install the prerequisites

```powershell
winget install voidtools.Everything          # the indexing engine (start it once after installing)
winget install voidtools.Everything.Cli      # es.exe, added to PATH
winget install Python.Python.3.13            # skip if Python 3.8+ is already installed
```

Installers from [voidtools.com](https://www.voidtools.com/downloads/) and [python.org](https://www.python.org/)
work just as well. Make sure Everything is running (tray icon, or the `Everything` service).

### 2. Get the skill

Either download `everything-search-<version>.zip` (the skill folder only) or the source archive from the
[Releases](https://github.com/KernelLand32/EverythingSearchSkill/releases) page, or clone the repository:

```powershell
git clone https://github.com/KernelLand32/EverythingSearchSkill.git
cd EverythingSearchSkill
```

### 3. Install it for your agent(s)

The installable skill is the folder [`skills/everything-search/`](skills/everything-search/). Copy it into
your agent's skills directory, either with the bundled installer or by hand.

**With the installer** (standard library only; never touches anything unless you name a target):

```powershell
python tools/install_skill.py --list                    # known agents, their skills folders, and status
python tools/install_skill.py --agent claude            # one agent (user scope)
python tools/install_skill.py --agent all               # every known agent that is installed
python tools/install_skill.py --dest .claude/skills     # any skills directory, e.g. inside a project
python tools/install_skill.py --agent claude --dry-run  # preview
```

**By hand** (PowerShell; adjust the destination for your agent):

```powershell
Copy-Item -Recurse skills\everything-search "$HOME\.claude\skills\everything-search"
```

Common skills locations (user scope; project scope is usually the same path inside the repository, e.g.
`.claude/skills/`). Locations change between agent versions — check your agent's documentation if the skill
does not show up.

| Agent | User-scope skills folder |
| --- | --- |
| Claude Code | `~/.claude/skills/` |
| Shared cross-agent folder (read by several agents, e.g. Codex, Gemini CLI, OpenCode) | `~/.agents/skills/` |
| OpenAI Codex | `~/.codex/skills/` |
| OpenCode | `~/.config/opencode/skills/` |
| GitHub Copilot | `~/.copilot/skills/` |
| Cursor | `~/.cursor/skills/` |
| Gemini CLI | `~/.gemini/skills/` |
| Windsurf | `~/.codeium/windsurf/skills/` |

**Skill archives:** `python tools/build_release.py` writes `dist/everything-search-<version>.zip` (the skill
folder only), for agents and apps that install skills from a ZIP upload. Note that the skill is only useful
where commands run **on your Windows machine**; cloud sandboxes cannot see your local files.

**Skills CLI (optional, third-party):** `npx skills add KernelLand32/EverythingSearchSkill` discovers the skill
under `skills/` and copies it for the agents you choose.

### 4. Verify

From the installed skill folder:

```powershell
cd "$HOME\.claude\skills\everything-search"
python scripts/everything_search.py doctor
```

`Result: healthy` (exit 0) means the agent can use it. Then ask your agent something like
*"find every .sln file under C:\Projects"* — it should load the skill and call the helper.

## Updating and uninstalling

```powershell
git pull                                          # or download the newer release
python tools/install_skill.py --agent all --check # which installed copies are out of date (exit 1 if any)
python tools/install_skill.py --agent all         # update them (replaces only folders that are this skill)
```

The installer refuses to overwrite an `everything-search` folder that contains a different skill.
To uninstall, delete the `everything-search` folder from your agent's skills directory.

## Usage

Agents pick the skill up automatically when a task involves locating files. You can also use the helper
directly — from the skill folder:

```powershell
python scripts/everything_search.py "C:\Projects\ *.md !path:node_modules" -n 20       # paths, one per line
python scripts/everything_search.py "ext:log size:>10mb" --sort size --desc --json --columns size,date-modified
python scripts/everything_search.py -f "wfn:notepad.exe" --fail-if-empty              # exit 9 if absent
python scripts/everything_search.py count "ext:dll"                                   # number of matches
python scripts/everything_search.py doctor                                            # health check
```

Or from Python:

```python
import sys
sys.path.insert(0, r"C:\path\to\everything-search\scripts")
from everything_search import search, EverythingError

paths = search(r"C:\Projects\ *.py !path:.venv", max_results=50, files_only=True)   # list[str]
```

Documentation for agents and humans lives in the skill:

| Document | Contents |
| --- | --- |
| [SKILL.md](skills/everything-search/SKILL.md) | What agents read: when to use, recipes, rules, exit codes, safety boundaries |
| [helper-usage.md](skills/everything-search/references/helper-usage.md) | Every CLI flag, output formats, Python API, errors |
| [query-syntax.md](skills/everything-search/references/query-syntax.md) | Everything's query language and the traps that silently return nothing |
| [troubleshooting.md](skills/everything-search/references/troubleshooting.md) | Symptom → cause → fix |
| [es-cli-reference.md](skills/everything-search/references/es-cli-reference.md) | Raw `es.exe` / `Everything.exe` options |
| [architecture.md](skills/everything-search/references/architecture.md) | Verified `es.exe` behaviour and the design decisions it forced |

## Configuration

No configuration is needed in the common case. Optional environment variables:

| Variable | Purpose |
| --- | --- |
| `EVERYTHING_ES` | Full path to `es.exe`, if it is neither in a standard folder nor on `PATH` |
| `EVERYTHING_EXE` | Full path to `Everything.exe`, used when the helper auto-starts Everything |
| `EVERYTHING_INSTANCE` | Named Everything instance to query — e.g. `1.5a` for the Everything 1.5 alpha |

## Troubleshooting

Run `python scripts/everything_search.py doctor` first. Quick reference:

| Exit code / symptom | Meaning | Fix |
| --- | --- | --- |
| 3 | `es.exe` not found | `winget install voidtools.Everything.Cli`, or set `EVERYTHING_ES` |
| 4 | Everything not reachable | Start Everything / its service; for 1.5 alpha set `EVERYTHING_INSTANCE=1.5a` |
| 2 | Query rejected (e.g. a word starting with `-`) | Use `!word` for NOT |
| 5 | Timed out | Scope the query, lower `-n`, or raise `--timeout` |
| Zero results, but the file exists | Usually a query trap — `( )` instead of `< >`, `!name` instead of `!path:name` | See [query-syntax.md](skills/everything-search/references/query-syntax.md) |
| Skill not offered by the agent | Folder in the wrong place, or the agent needs a restart | Check the skills folder for your agent; restart it |

Full guide: [troubleshooting.md](skills/everything-search/references/troubleshooting.md).

## Security and privacy

- The helper is **read-only** with respect to Everything: it runs searches and diagnostics. State-changing
  `es.exe` options (`-reindex`, `-exit`, `-save-db`, run-count and settings changes) only run when explicitly
  passed through the `raw` subcommand or `--es-arg`, and the skill tells agents not to use them without
  approval. Query text cannot smuggle in `es.exe` options.
- The helper starts the Everything app at most once per call when it is not running (disable with
  `--no-autostart`).
- No network access, no telemetry, no data leaves the machine. Results go to a private temporary folder that
  is deleted after each call.
- Search results expose file and folder names. Agents are instructed to report only what the task needs.
  Review `doctor` output before sharing it — it contains local paths.

To report a vulnerability, see [SECURITY.md](SECURITY.md).

## Repository layout

```text
EverythingSearchSkill/
├── skills/everything-search/      ← the installable skill (copy this folder)
│   ├── SKILL.md                   agent instructions + YAML frontmatter
│   ├── LICENSE.txt                Apache-2.0 (travels with the skill)
│   ├── scripts/everything_search.py   the helper: CLI + importable library, stdlib only
│   └── references/                detailed docs, loaded by agents on demand
├── tools/
│   ├── install_skill.py           install / update / check copies in agent skills folders
│   └── build_release.py           build dist/everything-search-<version>.zip
├── tests/                         unit, integration, recipe, docs, packaging and installer tests
├── .github/workflows/ci.yml       offline test run on Windows
├── CHANGELOG.md · CONTRIBUTING.md · SECURITY.md
└── LICENSE · NOTICE
```

## Development

```powershell
python -m unittest discover -s tests -v
```

Tests that need a running Everything build a throw-away fixture tree under `tests/_fixtures/`, wait until
Everything has indexed it, and delete it afterwards; they are **skipped** automatically when Everything is
not available (as on CI). Set `EVERYTHING_REQUIRE_LIVE=1` to make a missing Everything a failure — do this
before every release. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Versioning and releases

The project follows [Semantic Versioning](https://semver.org/). The version appears in three places, which a
test keeps in sync: `__version__` in `scripts/everything_search.py`, `metadata.version` in `SKILL.md`, and the
newest heading of [CHANGELOG.md](CHANGELOG.md).

Release checklist:

1. Update the version in the three places and describe the changes in `CHANGELOG.md`.
2. On a Windows machine with Everything running: `$env:EVERYTHING_REQUIRE_LIVE = "1"; python -m unittest discover -s tests`.
3. `python tools/build_release.py` → `dist/everything-search-<version>.zip` (skill folder only).
4. Tag `v<version>`, push, and publish a GitHub release with the archive attached, e.g.
   `gh release create v<version> dist/everything-search-<version>.zip --title "v<version>" --notes-file <notes>`.

## License

Licensed under the [Apache License, Version 2.0](LICENSE). See [NOTICE](NOTICE) for attribution.

"Everything" and "voidtools" are trademarks of voidtools. This project is an independent wrapper around the
publicly documented `es.exe` command-line interface; it is not affiliated with or endorsed by voidtools, and it
does not include or redistribute any voidtools software.
