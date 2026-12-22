# Technical privacy policy

This document describes what Cinder Trace Auditor reads, keeps and returns. It
is a technical description of the software, not a legal privacy notice for any
deployment. The operator of an application that uses the auditor remains
responsible for their own data handling.

## Principles

1. **Content-free by design.** The auditor never stores prompts, inputs,
   outputs, tool arguments, tool results, agent or span names, metadata or
   error text. From usage data it keeps two integers per model call. Tool names
   and arguments are read for one purpose: to compute a keyed digest that tells
   whether two consecutive tool calls were identical. The text is dropped at
   once.
2. **Minimal identifiers.** Trace and span IDs are needed only to pair start and
   end events. They are kept as keyed digests, only while a trace is active.
3. **Local only.** No network access, no files, no background threads. Reports
   leave the process only if the caller sends them somewhere.
4. **Bounded.** All state is limited by `capacity`, `max_spans` and
   `max_active`, and losses are counted instead of hidden.

## What is read

| Source | Field | Why |
|---|---|---|
| Trace | `trace_id` | Pair trace start and end |
| Span | `trace_id`, `span_id`, `parent_id` | Pair events, detect missing parents and duplicates |
| Span | `span_data.type` | Count span types |
| Guardrail span | `span_data.triggered` | Count triggered guardrails |
| Span | `error is None` | Count failed spans (the error is not read) |
| Generation and response spans | `span_data.usage["input_tokens"]`, `span_data.usage["output_tokens"]` | Token counts per model call. Other usage fields are not read |
| Function span | `span_data.name`, `span_data.input` | Keyed digest to detect identical consecutive tool calls (LOOP). Not stored |
| Auditor clock | `time.monotonic()` at trace start and end | Trace duration |

## What is kept in memory

- Per active trace: keyed BLAKE2b digests (16 bytes) of span and parent IDs,
  integer counters, the input and output token counts of each model call, the
  start time, and one keyed digest of the latest tool call (name and arguments). The 32-byte key comes from `secrets.token_bytes`, is created
  per `TraceAuditor` instance and is never returned or logged. A new instance
  (or a new process) uses a new key, so digests cannot be linked across
  instances.
- Completed reports waiting for `drain()`: counters, token counts, ratios, the
  duration, booleans, the fixed labels `end`, `evicted` or `shutdown`, and
  findings made of fixed codes, fixed severities and numbers. No digests.
- Loss counters: integers with fixed names.

When a trace ends, its digests are dropped. `drain()` removes returned reports
and counters from memory.

## What is returned

`drain()` returns reports, loss counters and the number of active traces. The
format is documented in the [README](../README.md) and
[ARCHITECTURE.md](ARCHITECTURE.md). Tests assert that synthetic markers placed
in names, inputs, outputs, metadata and errors never appear in the returned data
or in `repr()` of the internal state.

## Residual risks

- **Aggregates are still information.** Counts of tool calls, guardrail
  triggers and errors can reveal how and how often an application is used.
  Treat reports as internal operational data.
- **Timing.** Reports are returned in completion order and carry each trace's
  duration. Combined with external logs, order, duration and drain time can help
  correlate a report with a request.
- **Token counts.** Per-call token counts reveal the size of prompts and answers,
  though not their content. The LOOP digest is never returned, but repeated
  identical calls are, by design, visible as a finding.
- **Other processors.** With `add_trace_processor`, the SDK's default exporter
  and any other processor still receive full span data, subject to the SDK's
  own settings such as `RunConfig.trace_include_sensitive_data`. The auditor does
  not change what they collect.
- **Host process.** Anyone who can run code in the same process can read
  everything the SDK holds. The auditor does not protect against that.

## Retention

The auditor has no retention of its own beyond the limits above. If you persist
reports (see [examples/drain_to_jsonl.py](../examples/drain_to_jsonl.py)),
choose and document a retention period for that storage.

## Reporting a privacy problem

If you find a way for content or raw IDs to reach the auditor's output, report
it privately as described in [SECURITY.md](../SECURITY.md).
