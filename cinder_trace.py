"""Local audit summaries. No network client or background worker."""

from __future__ import annotations

import math
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from hashlib import blake2b
from secrets import token_bytes
from threading import Lock
from time import monotonic
from typing import TYPE_CHECKING, Any

from agents.tracing import TracingProcessor

if TYPE_CHECKING:
    from agents.tracing import Span, Trace

_TYPES = frozenset(("agent", "function", "guardrail", "handoff", "generation",
                    "response", "custom", "mcp_tools", "task", "turn",
                    "transcription", "speech", "speech_group"))

# Span types that stand for one model call and carry that call's token usage.
# "task" and "turn" spans repeat the same tokens as aggregates and are not added.
_MODEL_CALL_TYPES = frozenset(("generation", "response"))

_SEVERITY = {"LOOP": "high", "TOOL_STORM": "medium", "BUDGET_EXCEEDED": "high",
             "OUTPUT_AMPLIFICATION": "medium", "MISSING_SPANS": "medium"}


def _count(value: object) -> int | None:
    """A token count as the SDK writes it, or None if it is not a non-negative int."""
    if type(value) is int and value >= 0:
        return value
    return None


def _ratio(output_tokens: int, input_tokens: int) -> float:
    """Output tokens per input token. A call with no input tokens divides by one."""
    return round(output_tokens / max(input_tokens, 1), 3)


@dataclass(frozen=True)
class ConsumptionPolicy:
    """Thresholds for consumption findings. Set a threshold to None to turn its check off.

    The defaults are sized for a run that stays within the SDK's default of 10 turns.
    Tune them to your own workload, for example from the 99th percentile of traces
    you have reviewed.
    """

    loop_repeats: int | None = 3
    """LOOP: the same tool with the same arguments this many times in a row (min 2)."""
    max_tool_calls: int | None = 50
    """TOOL_STORM: more tool calls than this in one trace."""
    token_budget: int | None = 200_000
    """BUDGET_EXCEEDED: more input plus output tokens than this in one trace."""
    max_output_ratio: float | None = 10.0
    """OUTPUT_AMPLIFICATION: a model call with more output per input token than this,"""
    amplification_min_output: int = 1_000
    """and at least this many output tokens, so short answers to short inputs pass."""

    def __post_init__(self) -> None:
        def int_at_least(value: object, low: int) -> bool:
            return type(value) is int and value >= low

        ratio = self.max_output_ratio
        valid = (
            self.loop_repeats is None or int_at_least(self.loop_repeats, 2),
            self.max_tool_calls is None or int_at_least(self.max_tool_calls, 1),
            self.token_budget is None or int_at_least(self.token_budget, 1),
            ratio is None or (type(ratio) in (int, float) and math.isfinite(ratio)
                              and ratio > 0),
            int_at_least(self.amplification_min_output, 0),
        )
        if not all(valid):
            raise ValueError("invalid consumption policy")


@dataclass
class _Run:
    started_at: float
    started: set[bytes] = field(default_factory=set)
    ended: set[bytes] = field(default_factory=set)
    parents: set[bytes] = field(default_factory=set)
    counts: Counter[str] = field(default_factory=Counter)
    errors: int = 0
    triggered: int = 0
    internal_errors: int = 0
    truncated: bool = False
    duplicate: bool = False
    # Consumption: integers only, plus the keyed digest of the latest tool call.
    calls: list[tuple[int, int]] = field(default_factory=list)
    calls_without_usage: int = 0
    tool_calls: int = 0
    tool_calls_without_args: int = 0
    last_tool: bytes | None = None
    streak: int = 0
    max_streak: int = 0

    def _findings(self, policy: ConsumptionPolicy, total_tokens: int,
                  open_spans: int) -> list[dict[str, Any]]:
        found: list[tuple[str, float, float]] = []
        if policy.loop_repeats is not None and self.max_streak >= policy.loop_repeats:
            found.append(("LOOP", self.max_streak, policy.loop_repeats))
        if policy.max_tool_calls is not None and self.tool_calls > policy.max_tool_calls:
            found.append(("TOOL_STORM", self.tool_calls, policy.max_tool_calls))
        if policy.token_budget is not None and total_tokens > policy.token_budget:
            found.append(("BUDGET_EXCEEDED", total_tokens, policy.token_budget))
        if policy.max_output_ratio is not None:
            limit = policy.max_output_ratio
            ratios = [_ratio(o, i) for i, o in self.calls
                      if o >= policy.amplification_min_output]
            worst = max(ratios, default=0.0)
            if worst > limit:
                found.append(("OUTPUT_AMPLIFICATION", worst, limit))
        if open_spans:
            found.append(("MISSING_SPANS", open_spans, 0))
        return [{"code": code, "severity": _SEVERITY[code], "value": value,
                 "threshold": threshold} for code, value, threshold in found]

    def report(self, reason: str, policy: ConsumptionPolicy,
               duration: float) -> dict[str, Any]:
        missing = len(self.parents - self.started)
        unfinished = len(self.started - self.ended)
        input_tokens = sum(i for i, _ in self.calls)
        output_tokens = sum(o for _, o in self.calls)
        total_tokens = input_tokens + output_tokens
        findings = self._findings(policy, total_tokens, unfinished + missing)
        complete = (reason == "end" and not unfinished and not missing
                    and not self.truncated)
        consumption = {
            "model_calls": len(self.calls) + self.calls_without_usage,
            "model_calls_without_usage": self.calls_without_usage,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": total_tokens,
            "per_call": [{"input_tokens": i, "output_tokens": o} for i, o in self.calls],
            "output_input_ratio": _ratio(output_tokens, input_tokens),
            "max_call_output_input_ratio": max(
                (_ratio(o, i) for i, o in self.calls), default=0.0),
            "tool_calls": self.tool_calls,
            "tool_calls_without_args": self.tool_calls_without_args,
            "max_identical_tool_calls_in_a_row": self.max_streak,
            "turns": self.counts["turn"],
            "duration_s": round(max(duration, 0.0), 3),
        }
        review = bool(self.errors or self.triggered or missing or unfinished
                      or self.truncated or self.duplicate or self.internal_errors
                      or reason != "end" or findings)
        return {"end": reason, "spans": dict(sorted(self.counts.items())),
                "errors": self.errors, "guardrails_triggered": self.triggered,
                "missing_parents": missing, "unfinished": unfinished,
                "truncated": self.truncated, "duplicate_start": self.duplicate,
                "internal_errors": self.internal_errors, "trace_complete": complete,
                "consumption": consumption, "findings": findings, "review": review}


class TraceAuditor(TracingProcessor):
    """Register before starting traces. Drain completed summaries periodically."""

    def __init__(self, capacity: int = 128, max_spans: int = 2048,
                 max_active: int | None = None, policy: ConsumptionPolicy | None = None,
                 clock: Callable[[], float] = monotonic) -> None:
        """capacity: completed reports kept until drain().
        max_spans: spans tracked per trace.
        max_active: traces tracked at once (default: capacity). When full, the
        oldest active trace is closed as a partial report with end "evicted",
        so traces that never end cannot stop the auditor from seeing new ones.
        policy: thresholds for consumption findings (default: ConsumptionPolicy()).
        clock: returns seconds as a float. Used only for trace durations
        (default: time.monotonic).
        """
        if max_active is None:
            max_active = capacity
        if any(type(n) is not int or n < 1 for n in (capacity, max_spans, max_active)):
            raise ValueError("limits must be positive integers")
        if policy is None:
            policy = ConsumptionPolicy()
        elif not isinstance(policy, ConsumptionPolicy):
            raise ValueError("policy must be a ConsumptionPolicy")
        self._policy = policy
        self._clock = clock
        self._max_active: int = max_active
        self._lock = Lock()
        self._key = token_bytes(32)
        self._runs: dict[bytes, _Run] = {}
        self._reports: deque[dict[str, Any]] = deque(maxlen=capacity)
        self._limit = max_spans
        self._closed = False
        self._lost: Counter[str] = Counter()

    def _id(self, value: str) -> bytes:
        return blake2b(value.encode(), key=self._key, digest_size=16).digest()

    def _finish(self, key: bytes, reason: str) -> None:
        if len(self._reports) == self._reports.maxlen:
            self._lost["overwritten_reports"] += 1
        run = self._runs.pop(key)
        duration = self._clock() - run.started_at
        self._reports.append(run.report(reason, self._policy, duration))

    def _guarded(self, handler: Callable[[Any], None], item: Trace | Span[Any]) -> None:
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

    def on_trace_start(self, trace: Trace) -> None:
        self._guarded(self._trace_start, trace)

    def on_span_start(self, span: Span[Any]) -> None:
        self._guarded(self._span_start, span)

    def on_span_end(self, span: Span[Any]) -> None:
        self._guarded(self._span_end, span)

    def on_trace_end(self, trace: Trace) -> None:
        self._guarded(self._trace_end, trace)

    def _trace_start(self, trace: Trace) -> None:
        key = self._id(trace.trace_id)
        if key in self._runs:
            self._runs[key].duplicate = True
        else:
            if len(self._runs) >= self._max_active:
                self._lost["evicted_traces"] += 1
                self._finish(next(iter(self._runs)), "evicted")
            self._runs[key] = _Run(started_at=self._clock())

    def _span_start(self, span: Span[Any]) -> None:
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

    def _span_end(self, span: Span[Any]) -> None:
        run = self._runs.get(self._id(span.trace_id))
        sid = self._id(span.span_id)
        if run is None or sid not in run.started or sid in run.ended:
            self._lost["unmatched_ends"] += 1
            return
        data = getattr(span, "span_data", None)
        kind = getattr(data, "type", None)
        triggered = kind == "guardrail" and getattr(data, "triggered", None) is True
        failed = getattr(span, "error", None) is not None
        if kind in _MODEL_CALL_TYPES:
            self._model_call(run, data)
        elif kind == "function":
            self._tool_call(run, data)
        run.ended.add(sid)
        run.counts[kind if isinstance(kind, str) and kind in _TYPES else "other"] += 1
        run.errors += int(failed)
        run.triggered += int(triggered)

    @staticmethod
    def _model_call(run: _Run, data: Any) -> None:
        """Keep the two token counts of a model call. Nothing else is read from it."""
        usage = getattr(data, "usage", None)
        if isinstance(usage, dict):
            input_tokens = _count(usage.get("input_tokens"))
            output_tokens = _count(usage.get("output_tokens"))
            if input_tokens is not None and output_tokens is not None:
                run.calls.append((input_tokens, output_tokens))
                return
        run.calls_without_usage += 1

    def _tool_call(self, run: _Run, data: Any) -> None:
        """Compare consecutive tool calls through a keyed digest of name and arguments.

        The name and arguments are hashed and dropped; only the digest of the latest
        call is kept. When the SDK leaves the arguments out (for example with
        trace_include_sensitive_data off), the call cannot be compared, so it ends
        the current streak and is counted in tool_calls_without_args.
        """
        run.tool_calls += 1
        name = getattr(data, "name", None)
        arguments = getattr(data, "input", None)
        if not isinstance(name, str) or not isinstance(arguments, str):
            run.tool_calls_without_args += 1
            run.last_tool, run.streak = None, 0
            return
        digest = self._id(f"{len(name)}:{name}{arguments}")
        run.streak = run.streak + 1 if digest == run.last_tool else 1
        run.last_tool = digest
        run.max_streak = max(run.max_streak, run.streak)

    def _trace_end(self, trace: Trace) -> None:
        key = self._id(trace.trace_id)
        if key in self._runs:
            self._finish(key, "end")
        else:
            self._lost["unmatched_trace_ends"] += 1

    def force_flush(self) -> None:
        """Synchronous callbacks leave no export queue to flush."""

    def shutdown(self) -> None:
        with self._lock:
            self._closed = True
            for key in list(self._runs):
                self._finish(key, "shutdown")

    def drain(self) -> dict[str, Any]:
        """Consume reports and loss counters atomically, leaving active runs intact."""
        with self._lock:
            result = {"reports": list(self._reports), "losses": dict(self._lost),
                      "active": len(self._runs)}
            self._reports.clear()
            self._lost.clear()
            return result
