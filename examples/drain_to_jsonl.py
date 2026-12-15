"""Write drained reports to a local JSON Lines file that you own.

The auditor never writes to disk by itself. This example shows one way to
persist summaries: one JSON object per line, appended after each drain, with
the loss counters kept next to the reports so gaps stay visible.

Run from the repository root:  python examples/drain_to_jsonl.py [output.jsonl]
By default the file goes to a new temporary directory.
"""

import json
import sys
import tempfile
import time
from pathlib import Path

from agents.tracing import function_span, guardrail_span, set_trace_processors, trace

from cinder_trace import TraceAuditor


def drain_to(audit: TraceAuditor, path: Path) -> int:
    """Append one line per report, plus one line with losses if there were any."""
    drained = audit.drain()
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with path.open("a", encoding="utf-8") as out:
        for report in drained["reports"]:
            out.write(json.dumps({"drained_at": stamp, "report": report}) + "\n")
        if drained["losses"]:
            out.write(json.dumps({"drained_at": stamp, "losses": drained["losses"]}) + "\n")
    return len(drained["reports"])


def main() -> None:
    if len(sys.argv) > 1:
        path = Path(sys.argv[1])
    else:
        path = Path(tempfile.mkdtemp(prefix="cinder-trace-")) / "reports.jsonl"

    audit = TraceAuditor()
    set_trace_processors([audit])  # dedicated process: replaces the default exporter

    for blocked in (False, True, False):
        with trace("Synthetic workflow"):
            with function_span("synthetic_tool"):
                pass
            with guardrail_span("synthetic_check", triggered=blocked):
                pass

    audit.shutdown()
    written = drain_to(audit, path)
    print(f"Wrote {written} reports to {path}")
    lines = path.read_text(encoding="utf-8").splitlines()
    flagged = sum(1 for line in lines if json.loads(line).get("report", {}).get("review"))
    print(f"Reports marked for review: {flagged}")
    if written != 3 or flagged != 1:
        raise SystemExit("unexpected reports")


if __name__ == "__main__":
    main()
