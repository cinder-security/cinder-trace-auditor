# Contributing to Cinder Trace Auditor

Thank you for helping. This project is small on purpose: one module, no network
client, no background worker and no disk writes. Contributions that keep it that
way are the easiest to accept.

Please read the [Code of Conduct](CODE_OF_CONDUCT.md) first. Report security
issues privately as described in [SECURITY.md](SECURITY.md), never in a public
issue.

## Ground rules

1. **No content in reports.** The auditor must never copy prompts, inputs,
   outputs, tool arguments or results, names, metadata, exception text or raw
   IDs into reports, loss counters or anything else it keeps. New fields are
   counts, booleans or fixed labels. See [docs/PRIVACY.md](docs/PRIVACY.md).
2. **Bounded memory.** Every structure that grows with traffic needs a limit
   and a loss counter that tells the user when the limit was hit.
3. **Never fail silently.** An internal error must show up as `internal_errors`
   and mark the report for review. It must not reach the host application.
4. **Public SDK interfaces only.** Use `agents.tracing` and other documented
   APIs. Do not patch SDK internals.
5. **Small, reviewable changes.** One topic per pull request, with tests.

## Development setup

Python 3.10 to 3.13. No API key, model or GPU is needed.

```bash
git clone https://github.com/cinder-security/cinder-trace-auditor.git
cd cinder-trace-auditor
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

## Checks

Run these before opening a pull request. CI runs the same commands.

```bash
ruff check .
mypy
python -m unittest discover -s tests -v
python demo.py | diff -u example.json -
coverage run -m unittest discover -s tests && coverage report
python examples/basic_add_processor.py
python examples/offline_runner.py
python examples/drain_to_jsonl.py
```

Run tests and examples each in a fresh process: the SDK keeps trace processors
in global state. Coverage must stay at or above 95% (branch coverage).

## Tests

- Use synthetic markers (for example `SYNTHETIC_SECRET`) and assert that they do
  not appear in reports or in `repr()` of internal state.
- Prefer real SDK trace contexts or the `Runner` with the offline fake model in
  `tests/test_runner_e2e.py`. Use event doubles only for sequences the SDK
  cannot produce on demand.
- No test may call a real model or open a network connection.

## Changing the report format

The report and loss-counter keys are public API. Adding a key is a minor change.
Renaming or removing one is a breaking change. Update `example.json`,
`CHANGELOG.md` and the README in the same pull request. See
[docs/VERSIONING.md](docs/VERSIONING.md).

## Commits and pull requests

- Write commit messages in English, in the imperative mood ("Add ...", "Fix ...").
- Fill in the pull request template, including how you tested the change.
- Add an entry under "Unreleased" in `CHANGELOG.md` for user-visible changes.

## License of contributions

By submitting a contribution you agree that it is licensed under the
[Apache License 2.0](LICENSE), as described in section 5 of the license.
