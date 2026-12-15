"""Add the auditor next to the SDK's existing trace processors.

This is the least invasive integration: the default OpenAI exporter (and any
other processor you registered) keeps working as before, and the auditor adds
a content-free summary on the side.

Synthetic data only. To keep this example offline, the script removes
OPENAI_API_KEY from its own environment, so the default exporter skips the
upload and may log a warning. Do not copy that line into your application.

Run from the repository root:  python examples/basic_add_processor.py
"""

import json
import os

from agents.tracing import add_trace_processor, function_span, trace

from cinder_trace import TraceAuditor

os.environ.pop("OPENAI_API_KEY", None)  # example only: keep synthetic traces local


def main() -> None:
    audit = TraceAuditor(capacity=64, max_spans=512)
    add_trace_processor(audit)

    with trace("Synthetic workflow"), function_span("synthetic_tool", input="SYNTHETIC"):
        pass

    # Drain whenever it suits your application (a timer, the end of a job...).
    result = audit.drain()
    print(json.dumps(result, indent=2))
    if result["reports"][0]["spans"] != {"function": 1}:
        raise SystemExit("unexpected report")


if __name__ == "__main__":
    main()
