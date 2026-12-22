# Installation

Requirements: Python 3.10 to 3.13 and `openai-agents` 0.20.0 or later. No GPU,
API key or external service is needed to run the tests, demo or examples.

## From PyPI

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install cinder-trace-auditor
```

## From source

```bash
git clone https://github.com/cinder-security/cinder-trace-auditor.git
cd cinder-trace-auditor
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
```

Behind a SOCKS proxy, install the optional extra instead:
`python -m pip install '.[socks]'`.

## From a wheel

```bash
python -m pip install build
python -m build                    # creates dist/*.whl and dist/*.tar.gz
python -m pip install dist/cinder_trace_auditor-*.whl
```

## Verify the installation

From the repository root, in a fresh process:

```bash
python -m unittest discover -s tests -v
python demo.py | diff -u example.json -
python examples/offline_runner.py
python examples/denial_of_wallet.py
```

`diff` prints nothing when the demo output matches the reference file.

## Contributor setup

```bash
python -m pip install -e ".[dev]"
ruff check .
mypy
```

See [CONTRIBUTING.md](../CONTRIBUTING.md) for the full list of checks.

## Uninstall

```bash
python -m pip uninstall cinder-trace-auditor
```
