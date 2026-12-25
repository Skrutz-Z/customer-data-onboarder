# customer-data-onboarder

[![CI](https://github.com/Skrutz-Z/customer-data-onboarder/actions/workflows/ci.yml/badge.svg)](https://github.com/Skrutz-Z/customer-data-onboarder/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

Turns a new customer's messy CSV export into clean, validated data that matches your schema. When something is uncertain, it asks instead of guessing.

```text
$ onboard plan examples/acme_export.csv --schema examples/schema.yaml
Wrote plan.yaml. 2 item(s) need a decision.
  phone.column: weak match (suggestion: Mobile)
  signup_date.format: '03/04/2026' and every other value fits both dmy and mdy

$ onboard apply examples/acme_export.csv --schema examples/schema.yaml --out output
error: decide these first: phone.column, signup_date.format
```

It matched `Amt Due`, `# Orders` and `Tier` to the right fields and recognised `1.250,00` as 1250.00. It stopped where a wrong guess would have gone unnoticed.

## Why

Every customer sends a different spreadsheet, and someone writes a one-off script for each. Crashes are not the real danger, because people notice them. The danger is the row that loads with a believable wrong value: 3 April stored as 4 March, or 1.250 euros stored as 1.25.

This project is built around one number: how many rows end up **silently wrong**.

## Results

300 generated exports with known answers, containing 15,324 rows.

| Outcome | Naive script | **Onboarder** |
|---|---|---|
| Correct | 56.4% | **96.3%** |
| **Silently wrong** | 41.1% | **0.0%** |
| Corrupted row held back | 2.6% | 3.7% |
| Good row held back | 0.0% | 0.0% |

The naive script reads each cell on its own, month first, and strips commas. It is even given the correct column mapping, while the onboarder has to work that out.

Column matching, over 3,000 field decisions:

| Approach | Correct | Silently wrong | Missed | Sent to a person |
|---|---|---|---|---|
| Headers only, always pick the best | 61.6% | 14.9% | 23.5% | 0% |
| Values only, always pick the best | 54.8% | 44.4% | 0.8% | 0% |
| Headers + values, always pick the best | 77.2% | 17.9% | 4.9% | 0% |
| **Headers + values, ask when unsure** | 50.1% | **0.0%** | 0.0% | 49.9% |

**The cost is questions:** about 5 per new file with this deliberately sparse schema. The reviewed plan is a small YAML file you can reuse for the customer's next export, and each alias you add to the schema removes a question for good.

**Read the numbers with care.**

- The data is synthetic, and I wrote the generator. Many of its headers are cryptic on purpose (`X`, `F5`, `Level`). The naive script's 41% depends on how many generated files use day-first dates or comma decimals.
- Thresholds were tuned on one pool of headers and reported on another. I did see the overall test results while fixing bugs, although each change was chosen using the development pool.
- The end-to-end table assumes the reviewer answers every question correctly.

The full report is in [`results/eval.md`](results/eval.md).

## How it works

1. **Match columns.** Each column is scored against each field using its header *and* its values, then assigned one-to-one. Values can veto a header: an `Email` column full of yes/no is not an email. A qualifier matters too, so `Manager Email` is never accepted as the customer's email.
2. **Infer one format per column.** A single `25/04/2026` proves that the whole column is day-first. If no value settles it, the format is reported as ambiguous.
3. **Review.** The result is a YAML plan where every open item is a `?`. It cannot be applied until those are answered.
4. **Apply.** Rows are converted and validated. Problem rows go to `quarantine.csv` with the reason. Two conflicting versions of one record are both held back.
5. **Reconcile.** Rows in must equal clean + quarantined + exact duplicates removed, or the run fails. If next month's file has different columns, the old plan is refused.

Design decisions are in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Quick start

```bash
git clone https://github.com/Skrutz-Z/customer-data-onboarder.git
cd customer-data-onboarder
pip install -e ".[dev]"

onboard plan examples/acme_export.csv --schema examples/schema.yaml
# edit plan.yaml: set phone.column to Mobile and signup_date.format to dmy
onboard apply examples/acme_export.csv --schema examples/schema.yaml --out output
onboard eval --files 50
```

Everything runs locally, with no model calls and no network access, so customer data stays on your machine.

## Schema

```yaml
fields:
  customer_id: {required: true, unique: true, aliases: [account number]}
  signup_date: {type: date, aliases: [created date]}
  balance: {type: decimal, aliases: [amount due]}
  plan: {type: enum, values: [Starter, Team, Enterprise]}
```

Types: `text`, `integer`, `decimal`, `date`, `boolean`, `email`, `phone`, `enum`.

## Limitations

- CSV-like files only, loaded into memory. Export Excel sheets to CSV first.
- Header matching understands English. Add aliases for other languages.
- Currency symbols are dropped, not converted. A column that mixes currencies is not detected.
- Columns that mix two date orders cannot be recovered. Impossible dates are quarantined, but the others look valid.

## License

[MIT](LICENSE)
