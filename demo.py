"""Run in its own process. No model calls, credentials or remote exporter."""
import json

from agents.tracing import agent_span, function_span, guardrail_span, set_trace_processors, trace

from cinder_trace import TraceAuditor


def main():
    audit = TraceAuditor()
    set_trace_processors([audit])
    for flagged in (False, True):
        with trace("Synthetic workflow"), agent_span("Assistant"):
            with function_span("lookup", input="SYNTHETIC_INPUT",
                               output="SYNTHETIC_OUTPUT") as tool:
                if flagged:
                    tool.set_error({"message": "SYNTHETIC_ERROR", "data": {}})
            with guardrail_span("Synthetic check", triggered=flagged):
                pass
    audit.shutdown()
    print(json.dumps(audit.drain(), indent=2))


if __name__ == "__main__":
    main()
