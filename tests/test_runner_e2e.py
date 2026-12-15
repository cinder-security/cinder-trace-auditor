"""End-to-end checks with the real SDK Runner and an offline fake model.

No API key, model call or network access is used. Run in a separate process:
these tests replace the global trace processors.
"""
import json
import unittest
from unittest.mock import patch

from agents import (Agent, GuardrailFunctionOutput, InputGuardrailTripwireTriggered, Runner,
                    function_tool, input_guardrail)
from agents.items import ModelResponse
from agents.models.interface import Model
from agents.tracing import get_trace_provider, set_trace_processors
from agents.usage import Usage
from openai.types.responses import (ResponseFunctionToolCall, ResponseOutputMessage,
                                    ResponseOutputText)

from cinder_trace import TraceAuditor

MARKERS = ("SYNTHETIC_PROMPT", "SYNTHETIC_ANSWER", "SYNTHETIC_TOOL_RESULT",
           "SYNTHETIC_AGENT", "synthetic_lookup", "call_SYNTHETIC")


class FakeModel(Model):
    """Asks for one tool call, then answers. Never touches the network."""

    def __init__(self):
        self.turn = 0

    async def get_response(self, *args, **kwargs):
        self.turn += 1
        if self.turn == 1:
            item = ResponseFunctionToolCall(type="function_call", id="fc_SYNTHETIC",
                                            call_id="call_SYNTHETIC",
                                            name="synthetic_lookup", arguments="{}")
        else:
            item = ResponseOutputMessage(
                id="msg_SYNTHETIC", type="message", role="assistant", status="completed",
                content=[ResponseOutputText(type="output_text", text="SYNTHETIC_ANSWER",
                                            annotations=[])])
        return ModelResponse(output=[item], usage=Usage(), response_id=None)

    def stream_response(self, *args, **kwargs):
        raise NotImplementedError


@function_tool
def synthetic_lookup() -> str:
    return "SYNTHETIC_TOOL_RESULT"


@input_guardrail
async def synthetic_block(context, agent, user_input):
    return GuardrailFunctionOutput(output_info=None,
                                   tripwire_triggered="BLOCK" in str(user_input))


def make_agent():
    return Agent(name="SYNTHETIC_AGENT", model=FakeModel(), tools=[synthetic_lookup],
                 input_guardrails=[synthetic_block])


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.audit = TraceAuditor()
        set_trace_processors([self.audit])

    def tearDown(self):
        self.audit.shutdown()
        set_trace_processors([])

    def test_tool_run_is_counted_without_content(self):
        with patch("socket.socket.connect", side_effect=AssertionError("network")):
            result = Runner.run_sync(make_agent(), "SYNTHETIC_PROMPT")
        self.assertEqual(result.final_output, "SYNTHETIC_ANSWER")
        drained = self.audit.drain()
        self.assertFalse(drained["losses"])
        self.assertEqual(drained["active"], 0)
        report, = drained["reports"]
        self.assertEqual(report["end"], "end")
        for kind in ("agent", "function", "guardrail"):
            self.assertEqual(report["spans"].get(kind), 1, kind)
        self.assertEqual(report["errors"], 0)
        self.assertEqual(report["guardrails_triggered"], 0)
        self.assertEqual(report["missing_parents"], 0)
        self.assertEqual(report["unfinished"], 0)
        self.assertFalse(report["review"])
        blob = json.dumps(drained) + repr(self.audit._runs)
        for marker in MARKERS:
            self.assertNotIn(marker, blob)

    def test_triggered_guardrail_is_flagged_for_review(self):
        with self.assertRaises(InputGuardrailTripwireTriggered):
            Runner.run_sync(make_agent(), "BLOCK SYNTHETIC_PROMPT")
        report, = self.audit.drain()["reports"]
        self.assertEqual(report["guardrails_triggered"], 1)
        self.assertEqual(report["unfinished"], 0)
        self.assertTrue(report["review"])

    def test_sdk_flush_and_shutdown_reach_the_auditor(self):
        Runner.run_sync(make_agent(), "SYNTHETIC_PROMPT")
        provider = get_trace_provider()
        provider.force_flush()
        provider.shutdown()
        self.assertEqual(len(self.audit.drain()["reports"]), 1)
        # After shutdown the auditor ignores later callbacks.
        Runner.run_sync(make_agent(), "SYNTHETIC_PROMPT")
        self.assertEqual(self.audit.drain(), {"reports": [], "losses": {}, "active": 0})
