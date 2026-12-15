"""Local audit summaries. No network client or background worker."""
from collections import Counter, deque
from dataclasses import dataclass, field
from hashlib import blake2b
from secrets import token_bytes
from threading import Lock

from agents.tracing import TracingProcessor

_TYPES = frozenset(("agent", "function", "guardrail", "handoff", "generation",
                    "response", "custom", "mcp_tools", "task", "turn"))


@dataclass
class _Run:
    started: set = field(default_factory=set)
    ended: set = field(default_factory=set)
    parents: set = field(default_factory=set)
    counts: Counter = field(default_factory=Counter)
    errors: int = 0
    triggered: int = 0
    truncated: bool = False
    duplicate: bool = False

    def report(self, reason):
        missing = len(self.parents - self.started)
        unfinished = len(self.started - self.ended)
        return dict(end=reason, spans=dict(sorted(self.counts.items())),
                    errors=self.errors, guardrails_triggered=self.triggered,
                    missing_parents=missing, unfinished=unfinished,
                    truncated=self.truncated, duplicate_start=self.duplicate,
                    review=bool(self.errors or self.triggered or missing or unfinished
                                or self.truncated or self.duplicate or reason != "end"))


class TraceAuditor(TracingProcessor):
    """Register before starting traces. Drain completed summaries periodically."""

    def __init__(self, capacity=128, max_spans=2048):
        if any(type(n) is not int or n < 1 for n in (capacity, max_spans)):
            raise ValueError("limits must be positive integers")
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

    def on_trace_start(self, trace):
        with self._lock:
            if self._closed:
                return
            key = self._id(trace.trace_id)
            if key in self._runs:
                self._runs[key].duplicate = True
            elif len(self._runs) >= self._reports.maxlen:
                self._lost["dropped_traces"] += 1
            else:
                self._runs[key] = _Run()

    def on_span_start(self, span):
        with self._lock:
            if self._closed:
                return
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

    def on_span_end(self, span):
        with self._lock:
            if self._closed:
                return
            run = self._runs.get(self._id(span.trace_id))
            sid = self._id(span.span_id)
            if run is None or sid not in run.started or sid in run.ended:
                self._lost["unmatched_ends"] += 1
                return
            run.ended.add(sid)
            kind = span.span_data.type
            run.counts[kind if kind in _TYPES else "other"] += 1
            run.errors += int(span.error is not None)
            if kind == "guardrail" and span.span_data.triggered is True:
                run.triggered += 1

    def on_trace_end(self, trace):
        with self._lock:
            if self._closed:
                return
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
