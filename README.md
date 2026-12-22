# Cinder Trace Auditor

A local, bounded trace processor for the OpenAI Agents SDK for Python. It answers three questions per workflow: which types of operations finished, how much did it consume, and what warrants a closer look? It reports aggregate counts without copying prompts, tool arguments, results, names, metadata, or exception text into reports.

Independent Cinder Security prototype · 0.2.0 · tested with openai-agents 0.20.0 to 0.29.0 · no affiliation with OpenAI.

## Try it

Install from PyPI with Python 3.10 to 3.13:

    python -m pip install cinder-trace-auditor

To run the synthetic demo and the test suite, use a fresh process and a clone of this repository. They need no API key, model, GPU or external service. Installation needs a package index.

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
| openai-agents | 0.20.0, 0.24.0, 0.26.2, 0.27.0, 0.29.0 |

`tests/test_runner_e2e.py` runs a real `Runner` with a tool and an input guardrail against an offline fake model, and the SDK's own `OpenAIResponsesModel` and `OpenAIChatCompletionsModel` against offline fake clients, so token counts are read from the spans the SDK really creates. CI repeats the suite every week against the latest SDK release.

## Interpret the results

See [example.json](https://github.com/cinder-security/cinder-trace-auditor/blob/main/example.json) for three synthetic runs. The second records one function error and one triggered guardrail. The third repeats the same tool call four times and raises a `LOOP` finding. A triggered guardrail may indicate a working control. A review flag is a triage signal, not a security verdict.

- Each report represents one trace in completion order. Counts reflect ended spans, not verified external side effects. Unrecognized types use `other`.
- Only keyed, process-local digests of IDs, and of the latest tool call, are held during active runs. Counts and relationships come from lifecycle events. Missing parents can reflect sampling, external context, late registration or truncation. The processor does not check cycles or reconstruct conversations.
- Check `losses` and `active` before interpreting results. An empty report list does not demonstrate success. When `max_active` traces are open (default: `capacity`), starting another one closes the oldest active trace as a partial report with `"end": "evicted"` and counts `evicted_traces`, so traces that never end cannot stop the auditor from seeing new ones. Late events from an evicted trace are counted as unmatched. When `capacity` completed reports are waiting, the oldest one is overwritten. Excess spans mark a trace as truncated. A single dropped operation can produce multiple loss counters.
- Call `drain()` regularly. It consumes completed reports and loss counters, leaving active traces alone. No automatic export or disk writes. The caller owns storage and retention. Aggregates can still reveal usage patterns.
- A failure inside the auditor is never reported as a clean run. It is counted as `internal_errors` in `losses` and, when the trace is known, in that report, which is then marked for review. The exception text is discarded because it can contain payloads.
- Processing is synchronous. `force_flush()` has no pending writes. After workers finish, call `shutdown()` once to close any unfinished traces as partial reports and ignore future callbacks, then drain. Create a new instance to restart.

## Consumption & denial-of-wallet

A runaway agent spends money before anyone looks at it: it calls the same tool again and again, keeps calling tools, burns through tokens, or answers a short input with a huge output. Each report has a `consumption` block with metadata and counts only, and a list of `findings` for these patterns. The auditor only observes. Findings are raised when a trace closes; no call is blocked or slowed down.

```python
from agents.tracing import add_trace_processor
from cinder_trace import ConsumptionPolicy, TraceAuditor

# These values are the defaults. Set any threshold to None to turn its check off.
policy = ConsumptionPolicy(
    loop_repeats=3,                  # LOOP: same tool, same arguments, N calls in a row
    max_tool_calls=50,               # TOOL_STORM: more tool calls than this in one trace
    token_budget=200_000,            # BUDGET_EXCEEDED: input + output tokens in one trace
    max_output_ratio=10.0,           # OUTPUT_AMPLIFICATION: output tokens per input token
    amplification_min_output=1_000,  #   in one model call that produced at least this many
)
audit = TraceAuditor(policy=policy)
add_trace_processor(audit)
```

| Finding | Severity | Raised when | Default |
|---|---|---|---|
| `LOOP` | high | The same tool is called with the same arguments `loop_repeats` times in a row | 3 |
| `TOOL_STORM` | medium | The trace has more than `max_tool_calls` tool calls | 50 |
| `BUDGET_EXCEEDED` | high | Input plus output tokens of the trace exceed `token_budget` | 200,000 |
| `OUTPUT_AMPLIFICATION` | medium | One model call produced at least `amplification_min_output` output tokens and more than `max_output_ratio` output tokens per input token | 10.0 and 1,000 |
| `MISSING_SPANS` | medium | Spans were still open, or had a parent that never started, when the trace closed | always on |

A finding looks like `{"code": "LOOP", "severity": "high", "value": 4, "threshold": 3}`. `value` is what was measured: the longest streak, the number of tool calls, the tokens, the worst ratio, or the open and orphan spans. Findings keep the order of the table, and any finding sets `review` to `true`.

Why these defaults:

- **LOOP, 3:** two identical calls in a row are common and legitimate, such as a retry after a timeout. A third call with nothing changed is rarely progress.
- **TOOL_STORM, 50:** the SDK stops a run after 10 turns by default (`max_turns`). 50 tool calls means five parallel calls on every one of those turns.
- **BUDGET_EXCEEDED, 200,000 tokens:** ten turns with a 20,000-token context. Every turn sends the conversation again, so input tokens grow with each turn and the budget covers the whole trace.
- **OUTPUT_AMPLIFICATION, 10 and 1,000:** in an agent call the input carries instructions, tool schemas and history, so the output is usually a fraction of the input. Ten times more output than input, in a call that also produced at least 1,000 tokens, matches "small input, huge output". The 1,000-token floor keeps short answers to short questions from being flagged. Reasoning tokens count as output tokens.

These are starting points, not limits for every workload. Tune them on your own traces, for example a little above the 99th percentile of runs you have reviewed.

The `consumption` block:

| Field | Meaning |
|---|---|
| `model_calls` | Model calls: `generation` and `response` spans |
| `model_calls_without_usage` | Model calls whose span had no valid token counts. Their tokens are missing from the totals |
| `input_tokens`, `output_tokens`, `total_tokens` | Sums over the model calls. `total_tokens` is input plus output |
| `per_call` | Input and output tokens of each model call, in the order the calls ended |
| `output_input_ratio` | Output tokens per input token for the whole trace (an input of 0 counts as 1) |
| `max_call_output_input_ratio` | The highest ratio of a single call |
| `tool_calls` | `function` spans: function tools, MCP tool calls and the other tools the SDK runs locally |
| `tool_calls_without_args` | Tool calls whose arguments were not in the trace, so LOOP could not compare them |
| `max_identical_tool_calls_in_a_row` | Longest run of identical consecutive tool calls |
| `turns` | `turn` spans. 0 when the SDK does not emit them |
| `duration_s` | Seconds from trace start until the trace ended, was evicted or was closed by `shutdown()` |

`trace_complete` is `true` when the trace ended normally (`"end": "end"`), every span that started also ended, no span had a missing parent and the trace was not truncated. A trace that was cut off can hide consumption, because spans that never end never report their usage.

What the consumption metrics can and cannot see:

- Token counts come from `usage["input_tokens"]` and `usage["output_tokens"]` of `generation` spans (Chat Completions and LiteLLM models) and `response` spans (Responses API), as the SDK writes them from 0.20.0 to 0.29.0. `task` and `turn` spans and agent metadata repeat the same tokens as totals, so they are not added again. A custom model that creates neither span is invisible to the token metrics.
- LOOP needs the tool arguments, which the SDK records only when `RunConfig.trace_include_sensitive_data` is on (the default). When it is off, the calls are counted in `tool_calls_without_args` and LOOP stays silent. The tool name and arguments are hashed with the per-instance key and dropped. Only the digest of the latest call is kept, and it never leaves the auditor.
- Tools that the model provider runs on its side, such as hosted web search or file search, produce no `function` span and are not counted as tool calls.
- A truncated trace (`max_spans`) undercounts: spans beyond the limit are ignored. It is already marked for review.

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
