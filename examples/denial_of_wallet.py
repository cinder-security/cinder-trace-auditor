"""Flag abnormal consumption with your own thresholds.

Two synthetic workflows run under a custom ConsumptionPolicy: a normal one and
one whose model keeps asking for the same tool with the same arguments while
its context grows. The auditor reports the second one; it never stops it.

Synthetic data only: no model call, API key or network access.

Run from the repository root:  python examples/denial_of_wallet.py
"""

import json

from agents.tracing import (
    agent_span,
    function_span,
    generation_span,
    set_trace_processors,
    trace,
)

from cinder_trace import ConsumptionPolicy, TraceAuditor


def workflow(turns: int, same_arguments: bool) -> None:
    with trace("Synthetic workflow"), agent_span("Assistant"):
        for turn in range(1, turns + 1):
            usage = {"input_tokens": 1_500 * turn, "output_tokens": 120}
            with generation_span(usage=usage):
                pass
            arguments = '{"page": 1}' if same_arguments else f'{{"page": {turn}}}'
            with function_span("synthetic_search", input=arguments):
                pass


def main() -> None:
    policy = ConsumptionPolicy(
        loop_repeats=3,          # same tool, same arguments, 3 calls in a row
        max_tool_calls=20,       # this workflow never needs more than 20 tool calls
        token_budget=50_000,     # input plus output tokens per trace
        max_output_ratio=10.0,   # output tokens per input token in one model call
        amplification_min_output=1_000,
    )
    audit = TraceAuditor(policy=policy)
    set_trace_processors([audit])  # dedicated process: replaces other processors

    workflow(turns=3, same_arguments=False)
    workflow(turns=8, same_arguments=True)

    result = audit.drain()
    for report in result["reports"]:
        consumption = report["consumption"]
        print(json.dumps({"total_tokens": consumption["total_tokens"],
                          "tool_calls": consumption["tool_calls"],
                          "findings": report["findings"]}))
    codes = [[f["code"] for f in r["findings"]] for r in result["reports"]]
    if codes != [[], ["LOOP", "BUDGET_EXCEEDED"]]:
        raise SystemExit(f"unexpected findings: {codes}")


if __name__ == "__main__":
    main()
