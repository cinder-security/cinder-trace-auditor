"""Run in its own process. No model calls, credentials or remote exporter."""
import json
from itertools import count

from agents.tracing import (
    agent_span,
    function_span,
    generation_span,
    guardrail_span,
    set_trace_processors,
    trace,
)

from cinder_trace import TraceAuditor


def usage(input_tokens, output_tokens):
    return {"input_tokens": input_tokens, "output_tokens": output_tokens}


def main():
    # A fixed clock (one second per reading) keeps the output identical to example.json.
    ticks = count()
    audit = TraceAuditor(clock=lambda: float(next(ticks)))
    set_trace_processors([audit])
    for flagged in (False, True):
        with trace("Synthetic workflow"), agent_span("Assistant"):
            with function_span("lookup", input="SYNTHETIC_INPUT",
                               output="SYNTHETIC_OUTPUT") as tool:
                if flagged:
                    tool.set_error({"message": "SYNTHETIC_ERROR", "data": {}})
            with guardrail_span("Synthetic check", triggered=flagged):
                pass
    # A runaway agent: the same tool call with the same arguments, turn after turn.
    with trace("Synthetic runaway"), agent_span("Assistant"):
        for turn in range(1, 5):
            with generation_span(usage=usage(800 * turn, 60)):
                pass
            with function_span("lookup", input='{"q": "SYNTHETIC_INPUT"}'):
                pass
    audit.shutdown()
    print(json.dumps(audit.drain(), indent=2))


if __name__ == "__main__":
    main()
