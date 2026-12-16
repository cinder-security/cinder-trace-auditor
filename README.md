# Cinder Trace Auditor

A local, bounded trace processor for the OpenAI Agents SDK for Python. It answers two questions per workflow: which types of operations finished, and what warrants a closer look? It reports aggregate counts without copying prompts, tool arguments, results, names, metadata, or exception text into reports.

Independent Cinder Security prototype · 0.1.1 · tested with openai-agents 0.20.0 to 0.27.0 · no affiliation with OpenAI.

## Try it

Use a fresh process and Python 3.10 to 3.13. Installation needs a package index. The synthetic demo and test suite need no API key, model, GPU or external service.

    python3 -m venv .venv
    source .venv/bin/activate
    python -m pip install .
    python -m unittest discover -s tests -v
    python demo.py

For environments with a SOCKS proxy use `python -m pip install '.[socks]'` instead. The SDK may initialize an HTTP client before replacing its processors.

## Integration

Register before starting any workflows, in a dedicated process. This example **replaces every existing trace processor**, including the default OpenAI exporter, for that process. Do not run it in a shared application without reviewing the effect on existing telemetry. Adding the processor with `add_trace_processor` would leave other exporters in place and would not change their data handling.

```python
from agents.tracing import set_trace_processors, trace, function_span
from cinder_trace import TraceAuditor

audit = TraceAuditor(capacity=128, max_spans=2048)
set_trace_processors([audit])
with trace("Example"), function_span("demo"):
    pass
audit.force_flush()
audit.shutdown()
print(audit.drain())
```

Tracing must be enabled. This integration observes SDK events, not model internals or actions outside the trace. It does not disable network calls by an application, redact other logs, block tools or enforce permissions.

## Compatibility

| | Tested |
|---|---|
| Python | 3.10, 3.11, 3.12, 3.13 |
| openai-agents | 0.20.0, 0.24.0, 0.26.2, 0.27.0 |

`tests/test_runner_e2e.py` runs a real `Runner` with a tool and an input guardrail against an offline fake model. CI repeats the suite every week against the latest SDK release.

## Interpret the results

See [example.json](https://github.com/cinder-security/cinder-trace-auditor/blob/main/example.json) for two synthetic runs. The second records one function error and one triggered guardrail. A triggered guardrail may indicate a working control. A review flag is a triage signal, not a security verdict.

- Each report represents one trace in completion order. Counts reflect ended spans, not verified external side effects. Unrecognized types use `other`.
- Only keyed, process-local digests of IDs are held during active runs. Counts and relationships come from lifecycle events. Missing parents can reflect sampling, external context, late registration or truncation. The processor does not check cycles or reconstruct conversations.
- Check `losses` and `active` before interpreting results. An empty report list does not demonstrate success. When `max_active` traces are open (default: `capacity`), starting another one closes the oldest active trace as a partial report with `"end": "evicted"` and counts `evicted_traces`, so traces that never end cannot stop the auditor from seeing new ones. Late events from an evicted trace are counted as unmatched. When `capacity` completed reports are waiting, the oldest one is overwritten. Excess spans mark a trace as truncated. A single dropped operation can produce multiple loss counters.
- Call `drain()` regularly. It consumes completed reports and loss counters, leaving active traces alone. No automatic export or disk writes. The caller owns storage and retention. Aggregates can still reveal usage patterns.
- A failure inside the auditor is never reported as a clean run. It is counted as `internal_errors` in `losses` and, when the trace is known, in that report, which is then marked for review. The exception text is discarded because it can contain payloads.
- Processing is synchronous. `force_flush()` has no pending writes. After workers finish, call `shutdown()` once to close any unfinished traces as partial reports and ignore future callbacks, then drain. Create a new instance to restart.

## Validation

[Verification log](https://github.com/cinder-security/cinder-trace-auditor/blob/main/verification.txt) includes the SDK version and local test results. The tests exercise real SDK trace contexts, the SDK `Runner` with an offline fake model, and synthetic event doubles for exceptional sequences. CI configuration for GitHub Actions runs Ruff, strict mypy, branch coverage (minimum 95%) and the examples. No live model calls or production workloads were tested.

[SDK contribution policy](https://github.com/openai/openai-agents-python/blob/main/CONTRIBUTING.md) · [Tracing interface](https://openai.github.io/openai-agents-python/tracing/)

## Documentation

- [Installation](https://github.com/cinder-security/cinder-trace-auditor/blob/main/docs/INSTALL.md) · [Architecture](https://github.com/cinder-security/cinder-trace-auditor/blob/main/docs/ARCHITECTURE.md) · [Technical privacy policy](https://github.com/cinder-security/cinder-trace-auditor/blob/main/docs/PRIVACY.md) · [Versioning policy](https://github.com/cinder-security/cinder-trace-auditor/blob/main/docs/VERSIONING.md)
- [Examples](https://github.com/cinder-security/cinder-trace-auditor/blob/main/examples/README.md): add the auditor next to existing processors, audit an offline `Runner` workflow, write reports to JSON Lines.
- [Guía en español](https://github.com/cinder-security/cinder-trace-auditor/blob/main/docs/es/README.md)
- [Contributing](https://github.com/cinder-security/cinder-trace-auditor/blob/main/CONTRIBUTING.md) · [Security policy](https://github.com/cinder-security/cinder-trace-auditor/blob/main/SECURITY.md) · [Support](https://github.com/cinder-security/cinder-trace-auditor/blob/main/SUPPORT.md) · [Code of conduct](https://github.com/cinder-security/cinder-trace-auditor/blob/main/CODE_OF_CONDUCT.md) · [Changelog](https://github.com/cinder-security/cinder-trace-auditor/blob/main/CHANGELOG.md)

## License

Apache License 2.0. See [LICENSE](https://github.com/cinder-security/cinder-trace-auditor/blob/main/LICENSE) and [NOTICE](https://github.com/cinder-security/cinder-trace-auditor/blob/main/NOTICE).
