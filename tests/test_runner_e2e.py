"""End-to-end checks with the real SDK Runner and an offline fake model.

No API key, model call or network access is used. Run in a separate process:
these tests replace the global trace processors.
"""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from agents import (
    Agent,
    GuardrailFunctionOutput,
    InputGuardrailTripwireTriggered,
    OpenAIChatCompletionsModel,
    OpenAIResponsesModel,
    RunConfig,
    Runner,
    function_tool,
    input_guardrail,
)
from agents.items import ModelResponse
from agents.models.interface import Model
from agents.tracing import get_trace_provider, set_trace_processors
from agents.usage import Usage
from openai.types.chat import ChatCompletion, ChatCompletionMessage
from openai.types.chat.chat_completion import Choice
from openai.types.completion_usage import CompletionUsage
from openai.types.responses import (
    Response,
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
    ResponseUsage,
)
from openai.types.responses.response_usage import InputTokensDetails, OutputTokensDetails

from cinder_trace import TraceAuditor

MARKERS = ("SYNTHETIC_PROMPT", "SYNTHETIC_ANSWER", "SYNTHETIC_TOOL_RESULT",
           "SYNTHETIC_AGENT", "synthetic_lookup", "call_SYNTHETIC", "SYNTHETIC_ARGUMENT",
           "SYNTHETIC_MODEL", "resp_SYNTHETIC", "chatcmpl_SYNTHETIC")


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


def answer_item():
    return ResponseOutputMessage(
        id="msg_SYNTHETIC", type="message", role="assistant", status="completed",
        content=[ResponseOutputText(type="output_text", text="SYNTHETIC_ANSWER",
                                    annotations=[])])


class FakeResponsesAPI:
    """Stands in for client.responses: the same tool call three times, then an answer.

    The SDK's own OpenAIResponsesModel records each call in a response span with
    the usage it reads from these objects. Built with model_construct so the
    synthetic objects work across openai package versions.
    """

    def __init__(self, loops=3):
        self.calls = 0
        self.loops = loops

    async def create(self, **kwargs):
        self.calls += 1
        if self.calls <= self.loops:
            item = ResponseFunctionToolCall(
                type="function_call", id=f"fc_SYNTHETIC{self.calls}",
                call_id=f"call_SYNTHETIC{self.calls}", name="synthetic_lookup",
                arguments='{"query": "SYNTHETIC_ARGUMENT"}')
        else:
            item = answer_item()
        usage = ResponseUsage.model_construct(
            input_tokens=100 * self.calls, output_tokens=20, total_tokens=100 * self.calls + 20,
            input_tokens_details=InputTokensDetails.model_construct(cached_tokens=0),
            output_tokens_details=OutputTokensDetails.model_construct(reasoning_tokens=0))
        return Response.model_construct(
            id=f"resp_SYNTHETIC{self.calls}", created_at=0, model="SYNTHETIC_MODEL",
            object="response", output=[item], parallel_tool_calls=False,
            tool_choice="auto", tools=[], usage=usage, status="completed")


class FakeChatAPI:
    """Stands in for client.chat.completions: one answer with usage."""

    async def create(self, **kwargs):
        message = ChatCompletionMessage.model_construct(role="assistant",
                                                        content="SYNTHETIC_ANSWER")
        choice = Choice.model_construct(index=0, finish_reason="stop", message=message,
                                        logprobs=None)
        usage = CompletionUsage.model_construct(prompt_tokens=50, completion_tokens=5,
                                                total_tokens=55)
        return ChatCompletion.model_construct(
            id="chatcmpl_SYNTHETIC", created=0, model="SYNTHETIC_MODEL",
            object="chat.completion", choices=[choice], usage=usage)


def fake_client(**apis):
    return SimpleNamespace(base_url="https://example.invalid/v1/", **apis)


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

    def assert_content_free(self, drained):
        blob = json.dumps(drained) + repr(self.audit._runs)
        for marker in MARKERS:
            self.assertNotIn(marker, blob)

    def test_responses_model_usage_and_loop(self):
        model = OpenAIResponsesModel(model="SYNTHETIC_MODEL",
                                     openai_client=fake_client(responses=FakeResponsesAPI()))
        agent = Agent(name="SYNTHETIC_AGENT", model=model, tools=[synthetic_lookup])
        with patch("socket.socket.connect", side_effect=AssertionError("network")):
            result = Runner.run_sync(agent, "SYNTHETIC_PROMPT")
        self.assertEqual(result.final_output, "SYNTHETIC_ANSWER")
        drained = self.audit.drain()
        report, = drained["reports"]
        consumption = report["consumption"]
        self.assertEqual(consumption["model_calls"], 4)
        self.assertEqual(consumption["model_calls_without_usage"], 0)
        self.assertEqual(consumption["per_call"],
                         [{"input_tokens": 100 * n, "output_tokens": 20} for n in range(1, 5)])
        self.assertEqual(consumption["total_tokens"], 1_080)
        self.assertEqual(consumption["tool_calls"], 3)
        self.assertEqual(consumption["tool_calls_without_args"], 0)
        self.assertEqual(consumption["turns"], 4)
        self.assertEqual(report["spans"]["response"], 4)
        self.assertTrue(report["trace_complete"])
        self.assertEqual([f["code"] for f in report["findings"]], ["LOOP"])
        self.assertTrue(report["review"])
        self.assert_content_free(drained)

    def test_chat_completions_model_usage(self):
        model = OpenAIChatCompletionsModel(model="SYNTHETIC_MODEL", openai_client=fake_client(
            chat=SimpleNamespace(completions=FakeChatAPI())))
        agent = Agent(name="SYNTHETIC_AGENT", model=model)
        with patch("socket.socket.connect", side_effect=AssertionError("network")):
            result = Runner.run_sync(agent, "SYNTHETIC_PROMPT")
        self.assertEqual(result.final_output, "SYNTHETIC_ANSWER")
        drained = self.audit.drain()
        report, = drained["reports"]
        self.assertEqual(report["spans"]["generation"], 1)
        self.assertEqual(report["consumption"]["per_call"],
                         [{"input_tokens": 50, "output_tokens": 5}])
        self.assertEqual(report["findings"], [])
        self.assertFalse(report["review"])
        self.assert_content_free(drained)

    def test_loop_needs_tool_arguments_in_the_trace(self):
        model = OpenAIResponsesModel(model="SYNTHETIC_MODEL",
                                     openai_client=fake_client(responses=FakeResponsesAPI()))
        agent = Agent(name="SYNTHETIC_AGENT", model=model, tools=[synthetic_lookup])
        Runner.run_sync(agent, "SYNTHETIC_PROMPT",
                        run_config=RunConfig(trace_include_sensitive_data=False))
        report, = self.audit.drain()["reports"]
        self.assertEqual(report["consumption"]["tool_calls"], 3)
        self.assertEqual(report["consumption"]["tool_calls_without_args"], 3)
        self.assertEqual(report["consumption"]["total_tokens"], 1_080)
        self.assertEqual(report["findings"], [])
