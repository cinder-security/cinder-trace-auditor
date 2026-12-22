# Versioning policy

Cinder Trace Auditor follows [Semantic Versioning 2.0.0](https://semver.org/).
Every release is listed in [CHANGELOG.md](../CHANGELOG.md).

## Public API

The following are covered by this policy:

- `cinder_trace.TraceAuditor`: constructor arguments and their defaults,
  `drain()`, `shutdown()`, `force_flush()` and the `TracingProcessor` callbacks;
- `cinder_trace.ConsumptionPolicy`: its fields and their defaults, and the
  finding codes and severities;
- the keys and value types of reports, the `losses` counters and the `drain()`
  result;
- the supported range of Python and `openai-agents` versions.

Names that start with an underscore are internal and may change at any time.

## While the version is 0.x

- **Patch (0.1.x):** bug fixes, documentation and tooling. No report key is
  renamed or removed, and no default changes unless it fixes a bug. Behaviour
  fixes are described in the changelog.
- **Minor (0.x.0):** may add report keys or arguments, raise the minimum
  supported SDK or Python version, or make breaking changes. Breaking changes
  are listed first in the changelog with migration notes.

## From 1.0.0

- **Patch:** backwards-compatible fixes only.
- **Minor:** backwards-compatible additions, such as a new report key or a new
  optional argument.
- **Major:** anything that renames or removes public API, changes the meaning
  of an existing report key, or drops a supported Python or SDK version.

## Deprecation

Where practical, a feature is marked deprecated in one minor release (changelog
and a `DeprecationWarning`) before it is removed.

## SDK compatibility

The minimum `openai-agents` version is the lowest one that passes the full test
suite, including the end-to-end `Runner` tests. There is no upper bound: CI runs
every week against the latest SDK release, and an incompatibility is fixed in a
patch release or documented with a temporary upper bound.

## Releases

Releases are tagged `vX.Y.Z` on the default branch, with a GitHub release that
links to the changelog entry. Publishing that GitHub release uploads the build to
PyPI through Trusted Publishing (`.github/workflows/publish.yml`).
