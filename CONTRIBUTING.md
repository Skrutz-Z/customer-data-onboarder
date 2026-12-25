# Contributing

Bug reports are welcome. The most useful ones describe a value that was read wrongly without a warning. Please replace real customer data with made-up values first.

## Setup

```bash
pip install -e ".[dev]"
ruff check . && ruff format . && pytest -q
```

## Adding a format

Add a parser in `src/onboarder/formats.py`. If a value could be read differently by another format, add both as candidates for the field type, so that ambiguity is detected.

## Changing the matcher

Compare options with `python -m onboarder.evaluate`, which uses development headers only. Then refresh the report with `onboard eval --out results/eval.md`.

## Commit messages

Use the imperative mood and keep the summary short, for example "Parse two-digit years".
