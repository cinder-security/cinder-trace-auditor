# Architecture

Cinder Trace Auditor is one module, `cinder_trace.py`, with one public class,
`TraceAuditor`. It implements the SDK's public `agents.tracing.TracingProcessor`
interface and turns trace lifecycle events into small, content-free summaries.

## Event flow

```
OpenAI Agents SDK
  trace / span start and end
        │  (synchronous callbacks, in the thread that runs the workflow)
        ▼
TraceAuditor.on_trace_start / on_span_start / on_span_end / on_trace_end
        │  one lock; failures counted as internal_errors
        ▼
active runs  ── dict: keyed digest of trace_id → _Run
        │  on_trace_end, eviction or shutdown
        ▼
completed reports ── deque(maxlen=capacity)
        │  caller calls drain()
        ▼
{"reports": [...], "losses": {...}, "active": n}   → caller decides storage
```

There is no exporter, queue, thread, timer, network client or file handle.
`force_flush()` therefore has nothing to do. `shutdown()` closes unfinished
traces as partial reports and makes later callbacks no-ops.

## Data held per active trace (`_Run`)

| Field | Content |
|---|---|
| `started`, `ended` | Sets of keyed digests of span IDs |
| `parents` | Set of keyed digests of parent span IDs |
| `counts` | Ended spans per span type (fixed list, otherwise `other`) |
| `errors` | Ended spans whose `error` is set (the error itself is not read) |
| `triggered` | Ended guardrail spans with `triggered is True` |
| `internal_errors` | Failures inside the auditor for this trace |
| `truncated`, `duplicate` | Flags for the span limit and repeated starts |

IDs are digested with BLAKE2b (16-byte digest) keyed with 32 random bytes from
`secrets.token_bytes`, created per instance and never exported. Digests exist
only while a trace is active and never appear in reports. See
[PRIVACY.md](PRIVACY.md).

## What the auditor reads from SDK objects

- `trace.trace_id`
- `span.trace_id`, `span.span_id`, `span.parent_id`
- `span.span_data.type`, and `span.span_data.triggered` for guardrail spans
- whether `span.error` is `None`

Nothing else is accessed: not names, inputs, outputs, metadata, usage, model
settings or the content of errors.

## Report

`_Run.report(reason)` produces:

```json
{"end": "end", "spans": {"function": 1}, "errors": 0, "guardrails_triggered": 0,
 "missing_parents": 0, "unfinished": 0, "truncated": false,
 "duplicate_start": false, "internal_errors": 0, "review": false}
```

`end` is `end` (normal), `evicted` or `shutdown`. `review` is true when any
counter or flag is non-zero or the trace did not end normally.

## Limits and loss accounting

| Limit | Default | When reached | Counter |
|---|---|---|---|
| `max_active` traces | `capacity` | Oldest active trace closed with `end: "evicted"` | `evicted_traces` |
| `capacity` completed reports | 128 | Oldest waiting report overwritten | `overwritten_reports` |
| `max_spans` per trace | 2048 | Further spans ignored, report `truncated` | — |

Events that do not match an active trace are counted as `unmatched_starts`,
`unmatched_ends` and `unmatched_trace_ends`. Failures inside callbacks are
counted as `internal_errors`. `drain()` returns and resets these counters with
the reports, atomically.

Memory is therefore bounded by roughly
`max_active × max_spans × (3 digests of 16 bytes + set overhead)` plus
`capacity` small dictionaries.

## Concurrency

All callbacks, `shutdown()` and `drain()` take the same `threading.Lock`. Work
under the lock is a few dictionary and set operations, so contention is low, but
the auditor does run in the caller's thread. Callbacks are synchronous, so the
lock is never held across an `await`.

## Failure handling

Each callback runs inside `_guarded()`. Any exception is caught, its text is
discarded (it may contain payloads), `internal_errors` is incremented globally
and, when the trace is known, on that trace. The host application never sees the
exception, and the affected report is marked for review instead of looking
clean.

## Integration modes

- `add_trace_processor(audit)`: the auditor runs next to the default OpenAI
  exporter and any other processor. Their behaviour and data handling do not
  change.
- `set_trace_processors([audit])`: the auditor replaces every processor in the
  process, including the default exporter. Use it only in a dedicated process.

## Non-goals

- Storing or exporting content of any kind.
- Blocking tools, enforcing policies or changing agent behaviour.
- Verifying side effects outside the trace (a counted tool call is not proof
  that an external action happened).
- Reconstructing conversations or checking for cycles in span graphs.
