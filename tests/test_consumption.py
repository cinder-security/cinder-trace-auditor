"""Consumption metrics and denial-of-wallet findings.

Run in a separate process: these tests replace the global trace processors.
"""
import json
import unittest
from types import SimpleNamespace

from agents.tracing import (
    agent_span,
    function_span,
    generation_span,
    response_span,
    set_trace_processors,
    trace,
    turn_span,
)

from cinder_trace import ConsumptionPolicy, TraceAuditor

MARKER = "SYNTHETIC_ARGUMENT_VALUE"


class FakeClock:
    """Advances one second per reading, so every trace lasts a known time."""

    def __init__(self):
        self.now = 100.0

    def __call__(self):
        self.now += 1.0
        return self.now


def model_call(input_tokens, output_tokens, kind="generation"):
    """One model call span with the usage dict the SDK writes."""
    usage = {"requests": 1, "input_tokens": input_tokens, "output_tokens": output_tokens,
             "total_tokens": input_tokens + output_tokens}
    if kind == "generation":
        with generation_span(model="SYNTHETIC_MODEL", usage=usage):
            pass
    else:
        with response_span() as span:
            span.span_data.usage = usage


def tool_call(name="lookup", arguments="{}"):
    with function_span(name, input=arguments, output="SYNTHETIC_RESULT"):
        pass


class ConsumptionTests(unittest.TestCase):
    def setUp(self):
        self.use(TraceAuditor(clock=FakeClock()))

    def tearDown(self):
        self.audit.shutdown()
        set_trace_processors([])

    def use(self, auditor):
        self.audit = auditor
        set_trace_processors([auditor])

    def run_trace(self, body):
        with trace("flow"), agent_span("agent"):
            body()
        result = self.audit.drain()
        self.assertFalse(result["losses"])
        report, = result["reports"]
        return report

    def codes(self, report):
        return [finding["code"] for finding in report["findings"]]

    # Metrics

    def test_metrics_per_trace(self):
        def body():
            with turn_span(turn=1, agent_name="agent"):
                model_call(120, 30)
                tool_call()
            with turn_span(turn=2, agent_name="agent"):
                model_call(300, 50, kind="response")
        report = self.run_trace(body)
        consumption = report["consumption"]
        self.assertEqual(consumption["model_calls"], 2)
        self.assertEqual(consumption["model_calls_without_usage"], 0)
        self.assertEqual(consumption["per_call"], [
            {"input_tokens": 120, "output_tokens": 30},
            {"input_tokens": 300, "output_tokens": 50}])
        self.assertEqual(consumption["input_tokens"], 420)
        self.assertEqual(consumption["output_tokens"], 80)
        self.assertEqual(consumption["total_tokens"], 500)
        self.assertEqual(consumption["output_input_ratio"], 0.19)
        self.assertEqual(consumption["max_call_output_input_ratio"], 0.25)
        self.assertEqual(consumption["tool_calls"], 1)
        self.assertEqual(consumption["turns"], 2)
        self.assertEqual(consumption["duration_s"], 1.0)
        self.assertTrue(report["trace_complete"])
        self.assertEqual(report["findings"], [])
        self.assertFalse(report["review"])

    def test_empty_trace_has_zero_consumption(self):
        report = self.run_trace(lambda: None)
        consumption = report["consumption"]
        self.assertEqual(consumption["model_calls"], 0)
        self.assertEqual(consumption["total_tokens"], 0)
        self.assertEqual(consumption["output_input_ratio"], 0.0)
        self.assertEqual(consumption["max_call_output_input_ratio"], 0.0)
        self.assertEqual(consumption["per_call"], [])
        self.assertFalse(report["review"])

    def test_aggregate_usage_on_turn_spans_is_not_added_twice(self):
        def body():
            with turn_span(turn=1, agent_name="agent") as turn:
                model_call(100, 10)
                turn.span_data.usage = {"input_tokens": 100, "output_tokens": 10}
        report = self.run_trace(body)
        self.assertEqual(report["consumption"]["total_tokens"], 110)

    def test_model_calls_without_valid_usage_are_counted(self):
        def body():
            with generation_span(model="SYNTHETIC_MODEL"):
                pass
            with response_span():
                pass
            for bad in ({"input_tokens": True, "output_tokens": 1},
                        {"input_tokens": -1, "output_tokens": 1},
                        {"input_tokens": "10", "output_tokens": 1},
                        {"input_tokens": 10}):
                with generation_span(usage=bad):
                    pass
            model_call(5, 5)
        consumption = self.run_trace(body)["consumption"]
        self.assertEqual(consumption["model_calls"], 7)
        self.assertEqual(consumption["model_calls_without_usage"], 6)
        self.assertEqual(consumption["total_tokens"], 10)

    def test_duration_uses_the_clock(self):
        clock = FakeClock()
        self.use(TraceAuditor(clock=clock))
        with trace("flow"):
            clock.now += 8.5
        self.assertEqual(self.audit.drain()["reports"][0]["consumption"]["duration_s"], 9.5)

    def test_duration_never_negative(self):
        times = iter([10.0, 4.0])
        self.use(TraceAuditor(clock=lambda: next(times)))
        report = self.run_trace(lambda: None)
        self.assertEqual(report["consumption"]["duration_s"], 0.0)

    # LOOP

    def test_loop_fires_at_three_identical_calls_in_a_row(self):
        report = self.run_trace(lambda: [tool_call() for _ in range(3)])
        self.assertEqual(report["findings"], [
            {"code": "LOOP", "severity": "high", "value": 3, "threshold": 3}])
        self.assertEqual(report["consumption"]["max_identical_tool_calls_in_a_row"], 3)
        self.assertTrue(report["review"])

    def test_loop_counts_across_model_calls(self):
        def body():
            for _ in range(4):
                model_call(100, 10)
                tool_call()
        report = self.run_trace(body)
        self.assertEqual(report["findings"][0]["value"], 4)

    def test_loop_does_not_fire_for_two_repeats(self):
        report = self.run_trace(lambda: [tool_call() for _ in range(2)])
        self.assertNotIn("LOOP", self.codes(report))
        self.assertFalse(report["review"])

    def test_loop_does_not_fire_when_arguments_change(self):
        report = self.run_trace(lambda: [tool_call(arguments=f'{{"page": {i}}}')
                                         for i in range(6)])
        self.assertNotIn("LOOP", self.codes(report))
        self.assertEqual(report["consumption"]["max_identical_tool_calls_in_a_row"], 1)

    def test_loop_does_not_fire_when_tool_changes(self):
        report = self.run_trace(lambda: [tool_call(name=n) for n in ("a", "b") * 3])
        self.assertNotIn("LOOP", self.codes(report))

    def test_loop_needs_calls_in_a_row(self):
        def body():
            tool_call()
            tool_call()
            tool_call(name="other")
            tool_call()
            tool_call()
        report = self.run_trace(body)
        self.assertNotIn("LOOP", self.codes(report))
        self.assertEqual(report["consumption"]["max_identical_tool_calls_in_a_row"], 2)

    def test_loop_name_and_arguments_cannot_be_confused(self):
        def body():
            tool_call(name="ab", arguments="c")
            tool_call(name="a", arguments="bc")
            tool_call(name="ab", arguments="c")
        report = self.run_trace(body)
        self.assertNotIn("LOOP", self.codes(report))

    def test_loop_threshold_is_configurable_and_can_be_disabled(self):
        self.use(TraceAuditor(policy=ConsumptionPolicy(loop_repeats=2)))
        self.assertIn("LOOP", self.codes(self.run_trace(lambda: [tool_call(), tool_call()])))
        self.use(TraceAuditor(policy=ConsumptionPolicy(loop_repeats=None)))
        report = self.run_trace(lambda: [tool_call() for _ in range(10)])
        self.assertNotIn("LOOP", self.codes(report))
        self.assertEqual(report["consumption"]["max_identical_tool_calls_in_a_row"], 10)

    def test_calls_without_arguments_cannot_form_a_loop(self):
        def body():
            for _ in range(5):
                with function_span("lookup"):
                    pass
        report = self.run_trace(body)
        self.assertNotIn("LOOP", self.codes(report))
        self.assertEqual(report["consumption"]["tool_calls"], 5)
        self.assertEqual(report["consumption"]["tool_calls_without_args"], 5)

    def test_call_without_arguments_ends_a_streak(self):
        def body():
            tool_call()
            tool_call()
            with function_span("lookup"):
                pass
            tool_call()
        report = self.run_trace(body)
        self.assertNotIn("LOOP", self.codes(report))

    def test_tool_arguments_and_names_are_not_kept(self):
        with trace("flow"):
            for _ in range(3):
                tool_call(name=MARKER, arguments=json.dumps({"q": MARKER}))
            state = repr(self.audit._runs)
        result = json.dumps(self.audit.drain())
        self.assertNotIn(MARKER, state + result)
        self.assertNotIn("SYNTHETIC_RESULT", state + result)
        self.assertNotIn("SYNTHETIC_MODEL", state + result)
        self.assertIn('"LOOP"', result)

    # TOOL_STORM

    def test_tool_storm_fires_above_limit(self):
        report = self.run_trace(lambda: [tool_call(arguments=str(i)) for i in range(51)])
        self.assertEqual(report["findings"], [
            {"code": "TOOL_STORM", "severity": "medium", "value": 51, "threshold": 50}])

    def test_tool_storm_does_not_fire_at_limit(self):
        report = self.run_trace(lambda: [tool_call(arguments=str(i)) for i in range(50)])
        self.assertEqual(report["findings"], [])

    def test_tool_storm_is_configurable(self):
        self.use(TraceAuditor(policy=ConsumptionPolicy(max_tool_calls=3)))
        report = self.run_trace(lambda: [tool_call(arguments=str(i)) for i in range(4)])
        self.assertEqual(self.codes(report), ["TOOL_STORM"])
        self.use(TraceAuditor(policy=ConsumptionPolicy(max_tool_calls=None)))
        report = self.run_trace(lambda: [tool_call(arguments=str(i)) for i in range(60)])
        self.assertEqual(report["findings"], [])

    # BUDGET_EXCEEDED

    def test_budget_exceeded_fires_above_budget(self):
        report = self.run_trace(lambda: [model_call(90_000, 10_001) for _ in range(2)])
        self.assertEqual(report["findings"], [
            {"code": "BUDGET_EXCEEDED", "severity": "high", "value": 200_002,
             "threshold": 200_000}])

    def test_budget_not_exceeded_at_budget(self):
        report = self.run_trace(lambda: [model_call(90_000, 10_000) for _ in range(2)])
        self.assertEqual(report["findings"], [])

    def test_budget_is_configurable(self):
        self.use(TraceAuditor(policy=ConsumptionPolicy(token_budget=1_000)))
        self.assertEqual(self.codes(self.run_trace(lambda: model_call(900, 101))),
                         ["BUDGET_EXCEEDED"])
        self.use(TraceAuditor(policy=ConsumptionPolicy(token_budget=None)))
        self.assertEqual(self.run_trace(lambda: model_call(900_000, 1))["findings"], [])

    # OUTPUT_AMPLIFICATION

    def test_amplification_fires_for_small_input_and_large_output(self):
        report = self.run_trace(lambda: [model_call(2_000, 300), model_call(50, 4_000)])
        self.assertEqual(report["findings"], [
            {"code": "OUTPUT_AMPLIFICATION", "severity": "medium", "value": 80.0,
             "threshold": 10.0}])

    def test_amplification_with_empty_input(self):
        report = self.run_trace(lambda: model_call(0, 1_500))
        self.assertEqual(report["findings"][0]["value"], 1_500.0)

    def test_amplification_ignores_short_outputs(self):
        report = self.run_trace(lambda: [model_call(5, 999) for _ in range(3)])
        self.assertEqual(report["findings"], [])
        self.assertEqual(report["consumption"]["max_call_output_input_ratio"], 199.8)

    def test_amplification_does_not_fire_at_ratio(self):
        report = self.run_trace(lambda: model_call(200, 2_000))
        self.assertEqual(report["findings"], [])

    def test_amplification_is_configurable(self):
        policy = ConsumptionPolicy(max_output_ratio=2.0, amplification_min_output=100)
        self.use(TraceAuditor(policy=policy))
        self.assertEqual(self.codes(self.run_trace(lambda: model_call(100, 300))),
                         ["OUTPUT_AMPLIFICATION"])
        self.use(TraceAuditor(policy=ConsumptionPolicy(max_output_ratio=None)))
        self.assertEqual(self.run_trace(lambda: model_call(1, 50_000))["findings"], [])

    # Completeness and MISSING_SPANS

    def test_complete_trace_has_no_missing_spans(self):
        report = self.run_trace(lambda: model_call(10, 10))
        self.assertTrue(report["trace_complete"])
        self.assertNotIn("MISSING_SPANS", self.codes(report))

    def test_open_span_at_shutdown(self):
        with trace("flow"), agent_span("agent"):
            self.audit.shutdown()
        report, = self.audit.drain()["reports"]
        self.assertFalse(report["trace_complete"])
        self.assertEqual(report["findings"], [
            {"code": "MISSING_SPANS", "severity": "medium", "value": 1, "threshold": 0}])

    def test_orphan_span(self):
        t = SimpleNamespace(trace_id="t")
        s = SimpleNamespace(trace_id="t", span_id="s", parent_id="never_started",
                            span_data=SimpleNamespace(type="function"), error=None)
        self.audit.on_trace_start(t)
        self.audit.on_span_start(s)
        self.audit.on_span_end(s)
        self.audit.on_trace_end(t)
        report, = self.audit.drain()["reports"]
        self.assertFalse(report["trace_complete"])
        self.assertEqual(self.codes(report), ["MISSING_SPANS"])
        self.assertEqual(report["consumption"]["tool_calls_without_args"], 1)

    def test_evicted_or_truncated_trace_is_not_complete(self):
        self.use(TraceAuditor(max_spans=1))
        with trace("flow"), agent_span("agent"), function_span("call"):
            pass
        report = self.audit.drain()["reports"][0]
        self.assertTrue(report["truncated"])
        self.assertFalse(report["trace_complete"])
        auditor = TraceAuditor(max_active=1)
        auditor.on_trace_start(SimpleNamespace(trace_id="a"))
        auditor.on_trace_start(SimpleNamespace(trace_id="b"))
        evicted, = auditor.drain()["reports"]
        self.assertEqual(evicted["end"], "evicted")
        self.assertFalse(evicted["trace_complete"])
        self.assertEqual(evicted["findings"], [])
        auditor.shutdown()

    # Several findings and policy validation

    def test_findings_keep_a_fixed_order(self):
        policy = ConsumptionPolicy(max_tool_calls=2, token_budget=100)
        self.use(TraceAuditor(policy=policy))
        with trace("flow"), agent_span("agent"):
            model_call(10, 2_000)
            for _ in range(3):
                tool_call()
            self.audit.shutdown()
        report, = self.audit.drain()["reports"]
        self.assertEqual(self.codes(report), ["LOOP", "TOOL_STORM", "BUDGET_EXCEEDED",
                                              "OUTPUT_AMPLIFICATION", "MISSING_SPANS"])

    def test_default_policy(self):
        policy = ConsumptionPolicy()
        self.assertEqual((policy.loop_repeats, policy.max_tool_calls, policy.token_budget,
                          policy.max_output_ratio, policy.amplification_min_output),
                         (3, 50, 200_000, 10.0, 1_000))

    def test_invalid_policy(self):
        for kwargs in ({"loop_repeats": 1}, {"loop_repeats": 2.0}, {"loop_repeats": True},
                       {"max_tool_calls": 0}, {"token_budget": -5},
                       {"max_output_ratio": 0}, {"max_output_ratio": float("inf")},
                       {"max_output_ratio": float("nan")}, {"max_output_ratio": "10"},
                       {"amplification_min_output": -1},
                       {"amplification_min_output": None}):
            with self.assertRaises(ValueError, msg=kwargs):
                ConsumptionPolicy(**kwargs)
        with self.assertRaises(ValueError):
            TraceAuditor(policy={"loop_repeats": 3})


if __name__ == "__main__":
    unittest.main()
