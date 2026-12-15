## Summary

<!-- What does this change and why? Link the issue if there is one. -->

## How it was tested

<!-- Commands you ran and their result. Synthetic data only. -->

## Checklist

- [ ] `ruff check .` and `mypy` pass
- [ ] `python -m unittest discover -s tests -v` passes and coverage stays at or above 95%
- [ ] `python demo.py | diff -u example.json -` prints nothing, or `example.json` is updated on purpose
- [ ] No prompts, outputs, tool data, names, metadata, error text or raw IDs reach reports or internal state
- [ ] New state is bounded and has a loss counter where data can be dropped
- [ ] `CHANGELOG.md` updated for user-visible changes
- [ ] Docs updated if the report format or public API changed
