"""Run in a separate process: the demo and tests replace global trace processors."""
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch

from agents.tracing import (agent_span, custom_span, function_span, guardrail_span,
                            handoff_span, set_trace_processors, trace)
from agents.tracing.span_data import SpanData
from cinder_trace import _TYPES, TraceAuditor


class _ExplodingData:
    """Span data whose type lookup fails with a message that must not leak."""

    @property
    def type(self):
        raise RuntimeError("SYNTHETIC_SECRET_IN_EXCEPTION")


def _span(span_id, data, trace_id="t", parent_id=None, error=None):
    return SimpleNamespace(trace_id=trace_id, span_id=span_id, parent_id=parent_id,
                           span_data=data, error=error)


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.audit = TraceAuditor()
        set_trace_processors([self.audit])

    def tearDown(self):
        self.audit.shutdown()
        set_trace_processors([])

    def test_nested_sdk_events(self):
        with trace("flow"), agent_span("agent"):
            with handoff_span():
                pass
            with function_span("call"):
                pass
        result = self.audit.drain()
        self.assertFalse(result["losses"])
        report, = result["reports"]
        self.assertEqual(report["spans"], {"agent": 1, "function": 1, "handoff": 1})
        self.assertFalse(report["review"])

    def test_no_payloads_or_raw_identifiers(self):
        marker = "SYNTHETIC_PRIVATE_VALUE"
        with trace(marker, metadata={"tag": marker}, group_id=marker) as run:
            with custom_span(marker, data={"value": marker}):
                with function_span(marker, input=marker, output=marker) as span:
                    span.set_error({"message": marker, "data": {"detail": marker}})
                    state = repr(self.audit._runs)
            with guardrail_span(marker, triggered=True):
                pass
        result = self.audit.drain()
        for value in (marker, run.trace_id, span.span_id):
            self.assertNotIn(value, state + json.dumps(result))
        report, = result["reports"]
        self.assertEqual(report["errors"], 1)
        self.assertEqual(report["guardrails_triggered"], 1)
        self.assertTrue(report["review"])

    def test_offline_no_socket(self):
        with patch("socket.socket.connect", side_effect=AssertionError("network")) as connect:
            with trace("flow"), function_span("call"):
                pass
            self.audit.force_flush()
            self.audit.shutdown()
            connect.assert_not_called()
        self.assertEqual(len(self.audit.drain()["reports"]), 1)

    def test_parallel_workflows(self):
        def execute(i):
            with trace("job"), agent_span("agent"), guardrail_span("check", triggered=i % 2 == 0):
                pass
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(execute, range(40)))
        result = self.audit.drain()
        self.assertEqual(len(result["reports"]), 40)
        self.assertEqual(sum(r["review"] for r in result["reports"]), 20)
        self.assertFalse(result["losses"])

    def test_missing_parent_and_duplicate_end(self):
        t = SimpleNamespace(trace_id="t")
        s = SimpleNamespace(trace_id="t", span_id="s", parent_id="absent",
                            span_data=SimpleNamespace(type="unknown"), error=None)
        self.audit.on_trace_start(t)
        self.audit.on_span_start(s)
        self.audit.on_span_end(s)
        self.audit.on_span_end(s)
        self.audit.on_trace_end(t)
        result = self.audit.drain()
        self.assertEqual(result["losses"], {"unmatched_ends": 1})
        report, = result["reports"]
        self.assertEqual(report["missing_parents"], 1)
        self.assertEqual(report["spans"], {"other": 1})
        self.assertTrue(report["review"])

    def test_shutdown_partial_and_idempotent(self):
        with trace("job"), agent_span("agent"):
            self.audit.force_flush()
            self.assertEqual(self.audit.drain()["active"], 1)
            self.audit.shutdown()
        self.audit.shutdown()
        report, = self.audit.drain()["reports"]
        self.assertEqual(report["unfinished"], 1)
        self.assertEqual(report["end"], "shutdown")
        self.assertTrue(report["review"])
        self.assertFalse(self.audit.drain()["reports"])

    def test_bounded_history(self):
        self.audit = TraceAuditor(capacity=1)
        set_trace_processors([self.audit])
        for _ in range(2):
            with trace("job"):
                pass
        self.assertEqual(self.audit.drain()["losses"], {"overwritten_reports": 1})

    def test_span_limit(self):
        self.audit = TraceAuditor(max_spans=1)
        set_trace_processors([self.audit])
        with trace("job"), agent_span("agent"), function_span("call"):
            pass
        result = self.audit.drain()
        self.assertTrue(result["reports"][0]["truncated"])
        self.assertEqual(result["losses"]["unmatched_ends"], 1)

    def test_capacity_evicts_oldest_active(self):
        auditor = TraceAuditor(capacity=1)
        auditor.on_trace_start(SimpleNamespace(trace_id="first"))
        auditor.on_trace_start(SimpleNamespace(trace_id="second"))
        result = auditor.drain()
        self.assertEqual(result["losses"], {"evicted_traces": 1})
        self.assertEqual(result["active"], 1)
        report, = result["reports"]
        self.assertEqual(report["end"], "evicted")
        self.assertTrue(report["review"])
        auditor.shutdown()

    def test_orphan_traces_do_not_blind_the_auditor(self):
        auditor = TraceAuditor(capacity=16, max_active=4)
        for i in range(4):
            auditor.on_trace_start(SimpleNamespace(trace_id=f"orphan{i}"))
        for i in range(3):
            done = SimpleNamespace(trace_id=f"ok{i}")
            auditor.on_trace_start(done)
            auditor.on_trace_end(done)
        result = auditor.drain()
        ends = [r["end"] for r in result["reports"]]
        self.assertEqual(ends, ["evicted", "end", "end", "end"])
        self.assertEqual(result["losses"], {"evicted_traces": 1})
        self.assertEqual(result["active"], 3)
        auditor.shutdown()

    def test_late_events_of_evicted_trace_are_counted(self):
        auditor = TraceAuditor(max_active=1)
        first, second = SimpleNamespace(trace_id="a"), SimpleNamespace(trace_id="b")
        auditor.on_trace_start(first)
        auditor.on_trace_start(second)
        auditor.on_span_start(_span("s", None, trace_id="a"))
        auditor.on_trace_end(first)
        losses = auditor.drain()["losses"]
        self.assertEqual(losses, {"evicted_traces": 1, "unmatched_starts": 1,
                                  "unmatched_trace_ends": 1})
        auditor.shutdown()

    def test_invalid_limits(self):
        for value in (0, -1, 1.5, True):
            for name in ("capacity", "max_spans", "max_active"):
                with self.assertRaises(ValueError):
                    TraceAuditor(**{name: value})

    def test_internal_error_marks_run_and_hides_text(self):
        t = SimpleNamespace(trace_id="t")
        s = _span("s", _ExplodingData())
        self.audit.on_trace_start(t)
        self.audit.on_span_start(s)
        self.audit.on_span_end(s)
        self.audit.on_trace_end(t)
        result = self.audit.drain()
        self.assertEqual(result["losses"], {"internal_errors": 1})
        report, = result["reports"]
        self.assertEqual(report["internal_errors"], 1)
        self.assertTrue(report["review"])
        self.assertNotIn("SYNTHETIC_SECRET_IN_EXCEPTION", json.dumps(result))

    def test_internal_error_without_known_trace(self):
        self.audit.on_span_start(_span("s", None, trace_id=12345))
        self.assertEqual(self.audit.drain()["losses"], {"internal_errors": 1})

    def test_span_data_without_type_counts_as_other(self):
        t = SimpleNamespace(trace_id="t")
        s = _span("s", object())
        self.audit.on_trace_start(t)
        self.audit.on_span_start(s)
        self.audit.on_span_end(s)
        self.audit.on_trace_end(t)
        result = self.audit.drain()
        self.assertFalse(result["losses"])
        self.assertEqual(result["reports"][0]["spans"], {"other": 1})

    def test_known_types_cover_installed_sdk(self):
        sdk_types = {cls.type.fget(None) for cls in SpanData.__subclasses__()}
        self.assertLessEqual(sdk_types, _TYPES, "new SDK span types need review")
