# Security Policy

Cinder Trace Auditor is a privacy and audit tool, so a weakness in it can
expose the data it is meant to keep out of reports. Please report suspected
vulnerabilities privately.

## Supported versions

| Version | Supported |
|---|---|
| 0.1.x (latest release) | Yes |
| Earlier versions | No |

Fixes are released as a new patch version of the latest minor series.

## How to report a vulnerability

Use GitHub private vulnerability reporting:
<https://github.com/cinder-security/cinder-trace-auditor/security/advisories/new>

If you cannot use GitHub, email
[contact@cindersecurity.io](mailto:contact@cindersecurity.io) with the subject
"Security: cinder-trace-auditor" and no sensitive details. We will reply with a
private way to share them.

Please do **not** open a public issue, pull request or discussion for a
suspected vulnerability.

Include, where possible:

- the package version, Python version and `openai-agents` version;
- a minimal reproduction that uses synthetic data only;
- what an attacker could learn or do, and under which assumptions.

Never send real prompts, model outputs, tool results, API keys, trace exports or
other personal or customer data. Synthetic markers such as `SYNTHETIC_SECRET`
are enough to show a leak.

## What to expect

This project has a single maintainer. As a best effort we aim to:

- acknowledge a report within 7 days;
- share an initial assessment within 14 days;
- agree a disclosure date with you, normally within 90 days of the report.

We credit reporters in the advisory and changelog unless they ask us not to.

## Scope

In scope, for example:

- prompt, input, output, tool argument, tool result, name, metadata or exception
  text from a trace reaching a report, a loss counter, `repr()` or any other
  value the auditor returns or keeps;
- recovering raw trace or span IDs from what the auditor holds or returns;
- unbounded memory growth despite `capacity`, `max_spans` and `max_active`;
- an exception from the auditor escaping into the host application, or a
  failure that produces a report that looks clean.

Out of scope:

- vulnerabilities in the OpenAI Agents SDK itself or in other trace processors
  (report them to their maintainers);
- information that the documented aggregates reveal by design, such as the
  number of tool calls per workflow (see [docs/PRIVACY.md](docs/PRIVACY.md));
- issues that require an attacker who can already run code in the same process.
