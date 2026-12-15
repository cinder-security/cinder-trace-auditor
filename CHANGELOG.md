# Changelog

All notable changes to this project are documented here. The project follows [Semantic Versioning](https://semver.org/).

## [0.1.1] - unreleased

### Fixed
- A failure inside a callback no longer produces a report that looks clean. It is counted as `internal_errors` in `losses` and in the affected report, which is marked for review. The exception text is discarded.
- Traces that never end can no longer stop the auditor from seeing new traces. At the `max_active` limit the oldest active trace is closed as a partial report with `"end": "evicted"` and counted as `evicted_traces`. Before, new traces were dropped as `dropped_traces`.
- The `transcription`, `speech` and `speech_group` span types are counted under their own names instead of `other`.
- Span data without a `type` is counted as `other` instead of failing.

### Added
- `max_active` argument, defaulting to `capacity`.
- `internal_errors` field in every report.
- End-to-end tests with the SDK `Runner` and an offline fake model.
- CI matrix for Python 3.10 to 3.13 with the lowest supported and latest SDK, plus a weekly run.

### Project
- Documentation: architecture, technical privacy policy, installation guide, versioning policy and a guide in Spanish.
- SECURITY.md (private vulnerability reporting), CONTRIBUTING.md, SUPPORT.md and CODE_OF_CONDUCT.md (Contributor Covenant 2.1), with contact@cindersecurity.io as the contact address.
- Three offline examples, run in CI.
- CI runs Ruff (including flake8-bandit rules), strict mypy and branch coverage with a 95% minimum. Dependabot updates actions and pip dependencies.
- Issue and pull request templates.
- Type annotations for `cinder_trace.py`. No runtime change.
- `dev` extra with pinned Ruff, mypy and coverage versions. Project URLs.

### Changed
- Licensed under Apache-2.0 (LICENSE and NOTICE files, SPDX license metadata).
- `openai-agents>=0.20.0` instead of `==0.27.0`.
- Package metadata: authors, keywords and classifiers.

## [0.1.0]

- First local version.
