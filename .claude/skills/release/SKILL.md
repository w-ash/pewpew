---
name: release
description: Cuts a pewpew release. Closes the open backlog series, dates the changelog section, bumps the version, moves the series file, commits, and tags; the pushed tag publishes the release.
disable-model-invocation: true
---

# Release

Follow the release procedure of the `ops:changelog-standard` skill and the series rules of the
`ops:backlog-standard` skill. Load both first. In pewpew:

- Mode: batch. Version: `version` in `pyproject.toml`; run `uv sync` after the bump.
- Gate: `just ready` (`just check`, the branch check, and `scripts/check_changelog.sh`).
- Commit: `chore: release v<version>`, then `git tag v<version>`.
- Push: ask first. A pushed `v*` tag runs `.github/workflows/release.yml`, which tests, builds,
  and publishes the GitHub Release.
