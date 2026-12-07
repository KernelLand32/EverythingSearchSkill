# Contributing

Thanks for helping improve the Everything Search skill.

## Ground rules

- **One implementation.** All behaviour lives in `skills/everything-search/scripts/everything_search.py`
  (standard library only, Python 3.8+). Do not add runtime dependencies.
- **Agent-facing guidance lives in `SKILL.md`.** Keep it short (well under 500 lines); put detail in
  `references/` and link to it.
- **Every recipe in `SKILL.md` is executed by `tests/test_skill.py`.** Recipes must be shell-neutral (double
  quotes only, no `$VAR`, no `%VAR%`, no single quotes) and use the placeholder folder `C:\Projects\demo\`.
- **Facts about `es.exe` must be measured**, not copied from documentation. Add a test and a row in
  `references/architecture.md` for each newly verified quirk.
- **No private data.** Examples use generic paths (`C:\Projects\demo\`, `C:\path\to\...`); never commit real
  user names, machine names, e-mail addresses, tokens or output copied from your own machine.
  `tests/test_package.py` checks for common leaks, but it cannot catch everything — review your diff.
- New source files start with the SPDX header:
  ```python
  # SPDX-License-Identifier: Apache-2.0
  # Copyright 2026 The Everything Search Skill Authors
  ```

## Running the tests

```powershell
python -m unittest discover -s tests -v                  # skips live tests if Everything is unavailable
$env:EVERYTHING_REQUIRE_LIVE = "1"                       # PowerShell: make missing Everything a failure
python -m unittest discover -s tests -v
```

Live tests create a temporary fixture tree under `tests/_fixtures/` (git-ignored) and remove it afterwards.
They need the repository to live on an NTFS volume that Everything indexes.

## Pull requests

1. Describe the problem and how you verified the fix (commands and their output, with private paths removed).
2. Update `CHANGELOG.md` under a new *Unreleased* heading.
3. Make sure the full test suite passes with `EVERYTHING_REQUIRE_LIVE=1`.

By contributing, you agree that your contributions are licensed under the Apache License, Version 2.0
(see [LICENSE](LICENSE)).
