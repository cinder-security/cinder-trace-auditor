"""Audit a real SDK Runner workflow without any model call.

The agent uses a fake model that asks for one tool call and then answers, so
the example needs no API key, network access or GPU. The auditor replaces the
global trace processors, so run it in its own process.

Run from the repository root:  python examples/offline_runner.py
"""

import json
from typing import Any

from agents import Agent, Runner, function_tool
from agents.items import ModelResponse
from agents.models.interface import Model
from agents.tracing import set_trace_processors
from agents.usage import Usage
from openai.types.responses import (
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
)

from cinder_trace import TraceAuditor


class FakeModel(Model):
    """Turn 1: request the tool. Turn 2: answer. Never touches the network."""

    def __init__(self) -> None:
        self.turn = 0

    async def get_response(self, *args: Any, **kwargs: Any) -> ModelResponse:
        self.turn += 1
        if self.turn == 1:
            item: Any = ResponseFunctionToolCall(
                type="function_call", id="fc_example", call_id="call_example",
                name="lookup_order", arguments="{}")
        else:
            item = ResponseOutputMessage(
                id="msg_example", type="message", role="assistant", status="completed",
                content=[ResponseOutputText(type="output_text", text="Order shipped.",
                                            annotations=[])])
        return ModelResponse(output=[item], usage=Usage(), response_id=None)

    def stream_response(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError


@function_tool
def lookup_order() -> str:
    """Synthetic tool. Its result never reaches the audit report."""
    return "SYNTHETIC_ORDER_DATA"


def main() -> None:
    audit = TraceAuditor()
    set_trace_processors([audit])  # replaces the default exporter in this process

    agent = Agent(name="Support agent", model=FakeModel(), tools=[lookup_order])
    result = Runner.run_sync(agent, "Where is my order?")
    print("Agent answer:", result.final_output)

    audit.shutdown()
    drained = audit.drain()
    print(json.dumps(drained, indent=2))

    text = json.dumps(drained)
    if "SYNTHETIC_ORDER_DATA" in text or "Where is my order" in text:
        raise SystemExit("content leaked into the report")
    if drained["reports"][0]["spans"].get("function") != 1:
        raise SystemExit("unexpected report")


if __name__ == "__main__":
    main()
