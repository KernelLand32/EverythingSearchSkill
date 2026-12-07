# Security Policy

## Supported versions

Only the latest release receives security fixes.

## Reporting a vulnerability

Please report vulnerabilities **privately** through GitHub's
[private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)
("Report a vulnerability" on the repository's **Security** tab). Do not open a public issue for an unfixed
vulnerability.

Include the helper version (`python scripts/everything_search.py version`), the command or query that triggers
the problem, and what happens. Remove private paths and file names from anything you attach.

## Threat model and scope

The helper runs locally with the caller's privileges and only talks to the locally installed `es.exe`.
In scope:

- **Option injection** — any query text or `--instance` / `EVERYTHING_INSTANCE` value that makes `es.exe`
  execute an option (for example `-reindex`, `-exit`, `-save-db`) is a vulnerability. Options passed
  deliberately through `--es-arg` or the `raw` subcommand are an intended escape hatch and are out of scope.
- Unsafe handling of temporary result files, or of the desktop-bridge process launch.
- Instructions in `SKILL.md` that would lead an agent to change system state without the user's approval.

Out of scope: the behaviour of Everything / `es.exe` themselves (report those to voidtools), and what an agent
does with search results outside the instructions of this skill.
