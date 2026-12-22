# Examples

All examples use synthetic data. They need no API key, model, GPU or network
access once the package is installed. Run them from the repository root, each in
its own process, because the SDK keeps trace processors in global state.

| File | What it shows |
|---|---|
| [basic_add_processor.py](basic_add_processor.py) | Add the auditor next to existing processors with `add_trace_processor`. |
| [offline_runner.py](offline_runner.py) | Audit a real `Runner` workflow (one tool call) with an offline fake model. |
| [drain_to_jsonl.py](drain_to_jsonl.py) | Persist drained reports and loss counters to a local JSON Lines file. |
| [denial_of_wallet.py](denial_of_wallet.py) | Set your own consumption thresholds and read the LOOP and BUDGET_EXCEEDED findings of a runaway workflow. |

```bash
python examples/basic_add_processor.py
python examples/offline_runner.py
python examples/drain_to_jsonl.py
python examples/denial_of_wallet.py
```

CI runs these examples on every supported Python version with the lowest
supported and the latest SDK.
