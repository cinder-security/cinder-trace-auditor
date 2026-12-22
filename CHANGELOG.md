# Changelog

All notable changes to this project are documented here. The project follows [Semantic Versioning](https://semver.org/).

## [0.2.0] - Unreleased

### Changed
- Reports have three new keys: `trace_complete`, `consumption` and `findings`. `review` is now also `true` when a report has a finding. Code that compares whole reports, or treats `review` as errors only, needs to expect this.
- The auditor now reads `usage["input_tokens"]` and `usage["output_tokens"]` of `generation` and `response` spans, and the name and arguments of `function` spans to compute a keyed digest. Neither the arguments nor the names are kept. PRIVACY.md and ARCHITECTURE.md describe what is read and kept.

### Added
- Consumption metrics per trace in `consumption`: model calls, input and output tokens per call and in total, output/input ratio for the trace and the highest for one call, tool calls, identical tool calls in a row, turns and duration. Model calls without valid usage are counted, not hidden. `task` and `turn` totals are not added a second time.
- Denial-of-wallet findings in `findings`, each with code, severity, measured value and threshold: `LOOP` (high), `TOOL_STORM` (medium), `BUDGET_EXCEEDED` (high) and `OUTPUT_AMPLIFICATION` (medium). The auditor still only observes and never blocks a call.
- `ConsumptionPolicy` for the thresholds, with documented defaults: 3 identical tool calls in a row, more than 50 tool calls, more than 200,000 tokens, and more than 10 output tokens per input token in a call with at least 1,000 output tokens. A threshold set to `None` turns its check off.
- `trace_complete` flag, and a `MISSING_SPANS` finding (medium) for traces that close with open or orphan spans.
- `policy` and `clock` arguments of `TraceAuditor`.
- `examples/denial_of_wallet.py`, run in CI. The demo and `example.json` have a third, runaway trace.
- Tests for every finding, with cases that raise it and cases that do not, and end-to-end tests with the SDK's `OpenAIResponsesModel` and `OpenAIChatCompletionsModel` against offline fake clients.

### Project
- Tested with openai-agents 0.20.0 to 0.29.0.

## [0.1.1] - 2026-12-15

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
