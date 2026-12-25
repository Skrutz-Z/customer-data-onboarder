# Architecture

```text
export.csv --> table.py --> mapping.py + formats.py --> plan.yaml --(person)--> pipeline.py --> clean.csv
               encoding,     which column,               reviewed               convert,         quarantine.csv
               delimiter     which format                                       validate         summary.json
```

## Why a plan file instead of a prompt

The plan is the hand-over point between software and person. It can be reviewed in a pull request, kept next to the customer's configuration and reused. `apply` is deterministic given a file and a plan.

## Scoring a match

`score = 0.8 x header similarity + 0.2 x share of values that parse as the field's type`

- Below 60% parseable values, the score is zero whatever the header says.
- Generic words (`number`, `name`, `address`, `date`) carry a weight of 0.3, so `Phone No.` is still the phone. Specific words carry full weight, so `Manager Email` falls below the threshold.
- A column made up of an enum's allowed values is accepted even with a meaningless header.
- A match is accepted at 0.75 or more, with a lead of at least 0.10 over any rival column or field.

Values alone are never enough for other types. Two date columns look the same from the inside.

## Choosing the thresholds

`python -m onboarder.evaluate` prints the trade-off on the development headers. Lowering the threshold from 0.75 to 0.70 accepts about 80 more fields out of 3,000, but 46 of the accepted ones are wrong. Lowering it was not worth it.

## Missing is a decision too

An early version reported 23% of fields as "missing" when the header was cryptic, which silently dropped the customer's data. A field now counts as missing only if every column that could hold it has been firmly matched elsewhere. Otherwise it becomes a question.

## Formats belong to columns, not to plans

If a reviewer changes a field to another column, the format inferred for the first one may be wrong for the second. Formats are therefore checked again on the chosen column at apply time, and a format that the values contradict is refused.

## Duplicates

Identical duplicates collapse into one row. Rows that share a unique key but differ are all quarantined, because keeping the first or last would be a guess.
