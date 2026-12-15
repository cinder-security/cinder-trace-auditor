"""Local audit summaries. No network client or background worker."""
from collections import Counter, deque
from dataclasses import dataclass, field
from hashlib import blake2b
from secrets import token_bytes
from threading import Lock

from agents.tracing import TracingProcessor

_TYPES = frozenset(("agent", "function", "guardrail", "handoff", "generation",
                    "response", "custom", "mcp_tools", "task", "turn",
                    "transcription", "speech", "speech_group"))


@dataclass
class _Run:
    started: set = field(default_factory=set)
    ended: set = field(default_factory=set)
    parents: set = field(default_factory=set)
    counts: Counter = field(default_factory=Counter)
    errors: int = 0
    triggered: int = 0
    internal_errors: int = 0
    truncated: bool = False
    duplicate: bool = False

    def report(self, reason):
        missing = len(self.parents - self.started)
        unfinished = len(self.started - self.ended)
        return dict(end=reason, spans=dict(sorted(self.counts.items())),
                    errors=self.errors, guardrails_triggered=self.triggered,
                    missing_parents=missing, unfinished=unfinished,
                    truncated=self.truncated, duplicate_start=self.duplicate,
                    internal_errors=self.internal_errors,
                    review=bool(self.errors or self.triggered or missing or unfinished
                                or self.truncated or self.duplicate or self.internal_errors
                                or reason != "end"))


class TraceAuditor(TracingProcessor):
    """Register before starting traces. Drain completed summaries periodically."""

    def __init__(self, capacity=128, max_spans=2048, max_active=None):
        """capacity: completed reports kept until drain().
        max_spans: spans tracked per trace.
        max_active: traces tracked at once (default: capacity). When full, the
        oldest active trace is closed as a partial report with end "evicted",
        so traces that never end cannot stop the auditor from seeing new ones.
        """
        if max_active is None:
            max_active = capacity
        if any(type(n) is not int or n < 1 for n in (capacity, max_spans, max_active)):
            raise ValueError("limits must be positive integers")
        self._max_active = max_active
        self._lock = Lock()
        self._key = token_bytes(32)
        self._runs = {}
        self._reports = deque(maxlen=capacity)
        self._limit = max_spans
        self._closed = False
        self._lost = Counter()

    def _id(self, value):
        return blake2b(value.encode(), key=self._key, digest_size=16).digest()

    def _finish(self, key, reason):
        if len(self._reports) == self._reports.maxlen:
            self._lost["overwritten_reports"] += 1
        self._reports.append(self._runs.pop(key).report(reason))

    def _guarded(self, handler, item):
        """Run a callback under the lock. An internal failure is counted, never hidden.

        The exception and its text are discarded: they can contain payloads or IDs.
        """
        with self._lock:
            if self._closed:
                return
            try:
                handler(item)
            except Exception:
                self._lost["internal_errors"] += 1
                trace_id = getattr(item, "trace_id", None)
                if isinstance(trace_id, str):
                    run = self._runs.get(self._id(trace_id))
                    if run is not None:
                        run.internal_errors += 1

    def on_trace_start(self, trace):
        self._guarded(self._trace_start, trace)

    def on_span_start(self, span):
        self._guarded(self._span_start, span)

    def on_span_end(self, span):
        self._guarded(self._span_end, span)

    def on_trace_end(self, trace):
        self._guarded(self._trace_end, trace)

    def _trace_start(self, trace):
        key = self._id(trace.trace_id)
        if key in self._runs:
            self._runs[key].duplicate = True
        else:
            if len(self._runs) >= self._max_active:
                self._lost["evicted_traces"] += 1
                self._finish(next(iter(self._runs)), "evicted")
            self._runs[key] = _Run()

    def _span_start(self, span):
        run = self._runs.get(self._id(span.trace_id))
        if run is None:
            self._lost["unmatched_starts"] += 1
            return
        sid = self._id(span.span_id)
        if sid in run.started:
            run.duplicate = True
        elif len(run.started) >= self._limit:
            run.truncated = True
        else:
            run.started.add(sid)
            if span.parent_id is not None:
                run.parents.add(self._id(span.parent_id))

    def _span_end(self, span):
        run = self._runs.get(self._id(span.trace_id))
        sid = self._id(span.span_id)
        if run is None or sid not in run.started or sid in run.ended:
            self._lost["unmatched_ends"] += 1
            return
        data = getattr(span, "span_data", None)
        kind = getattr(data, "type", None)
        triggered = kind == "guardrail" and getattr(data, "triggered", None) is True
        failed = getattr(span, "error", None) is not None
        run.ended.add(sid)
        run.counts[kind if isinstance(kind, str) and kind in _TYPES else "other"] += 1
        run.errors += int(failed)
        run.triggered += int(triggered)

    def _trace_end(self, trace):
        key = self._id(trace.trace_id)
        if key in self._runs:
            self._finish(key, "end")
        else:
            self._lost["unmatched_trace_ends"] += 1

    def force_flush(self):
        """Synchronous callbacks leave no export queue to flush."""
        return None

    def shutdown(self):
        with self._lock:
            self._closed = True
            for key in list(self._runs):
                self._finish(key, "shutdown")

    def drain(self):
        """Consume reports and loss counters atomically, leaving active runs intact."""
        with self._lock:
            result = dict(reports=list(self._reports), losses=dict(self._lost),
                          active=len(self._runs))
            self._reports.clear()
            self._lost.clear()
            return result
