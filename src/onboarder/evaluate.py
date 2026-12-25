"""Benchmark on generated exports whose correct answers are known.

Headers come from two separate pools. Thresholds were chosen on the development pool only. The
report uses the test pool.
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from .formats import NULLS, candidate_parsers, infer_format, try_parse
from .mapping import match_columns
from .pipeline import UNRESOLVED, apply_plan, make_plan
from .schema import Field, load_schema
from .table import Table

SCHEMA = load_schema(Path(__file__).with_name("eval_schema.yaml"))

# Several headers are vague or cryptic on purpose: the right outcome for those is a question.
HEADERS: dict[str, dict[str, list[str]]] = {
    "dev": {
        "customer_id": ["Customer ID", "cust_id", "CustomerNo", "Client Code", "ID"],
        "full_name": ["Name", "Full Name", "Customer", "client_name", "Contact"],
        "email": ["Email", "email_address", "E-mail", "Contact Mail", "col_3"],
        "phone": ["Phone", "Phone No.", "tel", "Mobile", "col_4"],
        "signup_date": ["Signup Date", "signed_up", "Created", "Customer Since", "Date 1"],
        "last_order_date": ["Last Order Date", "last_order", "LastPurchase", "Latest Order", "D2"],
        "balance": ["Balance", "Acct Bal", "Amount Due", "Outstanding", "Value"],
        "order_count": ["Order Count", "orders", "# Orders", "Num Orders", "Count"],
        "active": ["Active", "is_active", "Active?", "Enabled", "Flag"],
        "plan": ["Plan", "Plan Name", "Tier", "Subscription", "Type"],
    },
    "test": {
        "customer_id": ["CUSTOMER_ID", "Customer Number", "Acct No", "Client Ref", "Key"],
        "full_name": ["CustomerName", "full name", "Cust. Name", "Account Holder", "Person"],
        "email": ["EMAIL", "E-Mail Address", "customerEmail", "Mail", "F5"],
        "phone": ["PhoneNumber", "Telephone", "Contact Phone", "Cell", "F6"],
        "signup_date": ["signupDate", "Sign-up Dt", "Date Created", "Joined", "Start"],
        "last_order_date": ["Last Order", "LAST_ORDER_DT", "Date of Last Order", "Recent Buy", "X"],
        "balance": ["Current Balance", "BAL", "Balance Due", "Owed", "Total"],
        "order_count": ["Number of Orders", "OrderCnt", "Total Orders", "Purchases", "N"],
        "active": ["ACTIVE", "Active Flag", "Is Active", "Status", "Live"],
        "plan": ["plan", "Current Plan", "Plan Type", "Package", "Level"],
    },
}
# Columns with no target field. Some look like one.
DISTRACTORS = {
    "dev": ["Updated Date", "Fax", "Manager Email", "Discount", "Notes", "Region"],
    "test": ["Last Login Date", "Fax Number", "Billing Email", "Credit Limit", "Comments", "City"],
}


@dataclass(frozen=True)
class Export:
    table: Table
    mapping: dict[str, str | None]
    formats: dict[str, str]
    records: list[dict[str, Any]]
    corrupted: list[bool]


def _write_date(value: date, style: str) -> str:
    return value.strftime(
        {"dmy": "%d/%m/%Y", "mdy": "%m/%d/%Y", "iso": "%Y-%m-%d", "text": "%d %b %Y"}[style]
    )


def _write_number(value: Decimal | int, style: str) -> str:
    text = f"{value:,}"
    return text if style == "1,234.50" else text.translate(str.maketrans(",.", ".,"))


def generate(seed: int, pool: str) -> Export:
    rng = random.Random(f"{pool}-{seed}")
    n = rng.choice([6, 12, 40, 150])
    date_style = rng.choice(["dmy", "dmy", "mdy", "mdy", "iso", "text"])
    number_style = rng.choice(["1,234.50", "1,234.50", "1.234,50"])
    yes, no = rng.choice([("Yes", "No"), ("Y", "N"), ("1", "0"), ("TRUE", "FALSE")])
    null = rng.choice(["", "N/A", "-"])
    prefix = rng.choice(["C-", "ACC", ""])

    records = []
    for i in range(n):
        signup = date(2023, 1, 1) + timedelta(days=rng.randrange(900))
        first, last = rng.choice(["Ana", "Ravi", "Mei", "Tom"]), rng.choice(["Silva", "Rao", "Li"])
        records.append(
            {
                "customer_id": f"{prefix}{1000 + i}",
                "full_name": f"{first} {last}",
                "email": f"{first}.{last}{i}@example.com".lower(),
                "phone": f"+4420{rng.randrange(10**8):08d}",
                "signup_date": signup,
                "last_order_date": signup + timedelta(days=rng.randrange(300)),
                "balance": Decimal(rng.randrange(-50_000, 900_000)) / 100,
                "order_count": rng.randrange(0, 2500),
                "active": rng.random() < 0.7,
                "plan": rng.choice(["Starter", "Team", "Enterprise"]),
            }
        )

    present = [f.name for f in SCHEMA if f.required or rng.random() < 0.85]
    cells: dict[str, list[str]] = {}
    for name in present:
        out = []
        for record in records:
            value = record[name]
            if name not in ("customer_id", "full_name") and rng.random() < 0.04:
                record[name] = None
                out.append(null)
            elif isinstance(value, bool):
                out.append(yes if value else no)
            elif isinstance(value, date):
                out.append(_write_date(value, date_style))
            elif isinstance(value, Decimal):
                out.append(_write_number(value.quantize(Decimal("0.01")), number_style))
            elif isinstance(value, int):
                out.append(_write_number(value, number_style))
            elif name == "plan":
                out.append(rng.choice([value, value.upper(), f" {value.lower()}"]).strip())
            else:
                out.append(value)
        cells[name] = out
    for record in records:
        for name in record.keys() - set(present):
            record[name] = None

    corrupted = [False] * n
    typed = [p for p in present if p not in ("customer_id", "full_name")]
    for i in range(n):
        if typed and rng.random() < 0.04:
            cells[rng.choice(typed)][i] = rng.choice(["TBD", "see notes", "??", "#REF!"])
            corrupted[i] = True

    headers = {name: rng.choice(HEADERS[pool][name]) for name in present}
    columns = [(headers[name], cells[name]) for name in present]
    for extra in rng.sample(DISTRACTORS[pool], 3):
        columns.append((extra, [_distractor(extra, rng, date_style) for _ in range(n)]))
    rng.shuffle(columns)
    rows = [list(row) for row in zip(*(values for _, values in columns), strict=True)]
    table = Table([h for h, _ in columns], rows, {}, list(range(1, n + 1)))
    formats = {f.name: "default" for f in SCHEMA}
    for f in SCHEMA:
        if f.type == "date":
            formats[f.name] = date_style if date_style in ("dmy", "mdy") else "dmy"
        elif f.type == "decimal":
            formats[f.name] = number_style
        elif f.type == "integer":
            formats[f.name] = "1,234" if number_style == "1,234.50" else "1.234"
    mapping = {f.name: headers.get(f.name) for f in SCHEMA}
    return Export(table, mapping, formats, records, corrupted)


def _distractor(name: str, rng: random.Random, date_style: str) -> str:
    if "Date" in name:
        return _write_date(date(2026, 1, 1) + timedelta(days=rng.randrange(300)), date_style)
    if "Fax" in name:
        return f"+4420{rng.randrange(10**8):08d}"
    if "Email" in name:
        return f"team{rng.randrange(50)}@example.com"
    if name in ("Discount", "Credit Limit"):
        return str(rng.randrange(0, 50) * 100)
    return rng.choice(["North", "South", "Pune", "Oslo", "call back", ""])


def mapping_outcomes(
    exports: list[Export], *, always_accept: bool = False, **options: Any
) -> Counter:
    """Count field decisions: correct, wrong (silent error), review, or missed."""
    counts: Counter = Counter()
    for export in exports:
        for match in match_columns(export.table.columns(), SCHEMA, **options):
            truth = export.mapping[match.field]
            if match.status == "review" and not always_accept:
                counts["review"] += 1
                counts["review_suggestion_right"] += match.column == truth
            elif match.column == truth:
                counts["correct"] += 1
            elif match.column is None:
                counts["missed"] += 1
            else:
                counts["wrong"] += 1
    return counts


def _naive_parse(field: Field, value: str) -> Any:
    """What a quick script does: each cell on its own, month first, commas removed."""
    if value.strip().lower() in NULLS:
        return None
    parsers = candidate_parsers(field)
    if field.type == "date":
        result = try_parse(parsers["mdy"], value)
        return try_parse(parsers["dmy"], value) if result is None else result
    if field.type in ("decimal", "integer"):
        try:
            number = Decimal(value.replace(",", ""))
        except ArithmeticError:
            return "error"
        return number if field.type == "decimal" else int(number)
    result = try_parse(parsers["default"], value)
    return "error" if result is None else result


def conversion_outcomes(exports: list[Export]) -> dict[str, Counter]:
    """Follow rows to the end. A reviewer answers every '?' correctly; accepted errors stay."""
    ours: Counter = Counter()
    naive: Counter = Counter()
    for export in exports:
        plan = make_plan(export.table, SCHEMA)
        columns = export.table.columns()
        for field in SCHEMA:
            entry = plan["fields"][field.name]
            if entry["column"] == UNRESOLVED:
                ours["column_questions"] += 1
                entry["column"] = export.mapping[field.name]
                if entry["column"] and infer_format(columns[entry["column"]], field).ambiguous:
                    entry["format"] = UNRESOLVED
            if entry.get("format") == UNRESOLVED:
                ours["format_questions"] += 1
                entry["format"] = export.formats[field.name]
        used = [e["column"] for e in plan["fields"].values() if e["column"]]
        if len(used) != len(set(used)):
            ours["rows"] += len(export.records)
            ours["plan_refused"] += 1
            continue
        clean, quarantine, _ = apply_plan(export.table, SCHEMA, plan)
        held = {q["row"] for q in quarantine}
        by_id = {r["customer_id"]: r for r in clean}
        for number, (truth, bad) in enumerate(
            zip(export.records, export.corrupted, strict=True), start=1
        ):
            ours["rows"] += 1
            if number in held:
                ours["bad_rows_held" if bad else "good_rows_held"] += 1
            elif bad or by_id.get(truth["customer_id"]) != truth:
                ours["silently_wrong"] += 1
            else:
                ours["correct"] += 1

        index = {h: i for i, h in enumerate(export.table.headers)}
        for row, truth, bad in zip(
            export.table.rows, export.records, export.corrupted, strict=True
        ):
            naive["rows"] += 1
            result = {
                f.name: _naive_parse(f, row[index[export.mapping[f.name]]])
                if export.mapping[f.name]
                else None
                for f in SCHEMA
            }
            if "error" in result.values():
                naive["bad_rows_held" if bad else "good_rows_held"] += 1
            elif result != truth or bad:
                naive["silently_wrong"] += 1
            else:
                naive["correct"] += 1
    return {"naive": naive, "ours": ours}


def report(files: int = 300) -> str:
    exports = [generate(seed, "test") for seed in range(files)]
    total = files * len(SCHEMA)
    variants = {
        "Headers only, always pick the best": dict(use_values=False, always_accept=True),
        "Values only, always pick the best": dict(use_names=False, always_accept=True),
        "Headers + values, always pick the best": dict(always_accept=True),
        "**Headers + values, ask when unsure**": {},
    }
    lines = [
        "# Evaluation",
        "",
        f"{files} generated exports, {total} field decisions, headers from the held-out test pool.",
        "",
        "## Column matching",
        "",
        "| Approach | Correct | Wrong, silently | Missed | Sent to a person |",
        "|---|---|---|---|---|",
    ]
    for name, options in variants.items():
        c = mapping_outcomes(exports, **options)
        cells = [f"{c[k] / total:.1%}" for k in ("correct", "wrong", "missed", "review")]
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    c = mapping_outcomes(exports)
    lines += [
        "",
        f"When it asks, the suggested column is right {c['review_suggestion_right']} times "
        f"out of {c['review']}.",
        "",
        "## Rows, end to end",
        "",
        "The naive script is given the correct column mapping. The onboarder has to find it, and a "
        "simulated reviewer answers its questions correctly.",
        "",
        "| Outcome | Naive script | Onboarder |",
        "|---|---|---|",
    ]
    result = conversion_outcomes(exports)
    labels = {
        "correct": "Correct",
        "silently_wrong": "**Silently wrong**",
        "bad_rows_held": "Corrupted row held back",
        "good_rows_held": "Good row held back",
    }
    for key, label in labels.items():
        cells = [f"{result[k][key]} ({result[k][key] / result[k]['rows']:.1%})" for k in result]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    ours = result["ours"]
    lines += [
        "",
        f"Questions asked per file: {ours['column_questions'] / files:.1f} about columns and "
        f"{ours['format_questions'] / files:.2f} about formats. "
        f"Plans refused because of a conflict: {ours['plan_refused']}.",
    ]
    return "\n".join(lines) + "\n"


def tune(files: int = 300) -> None:
    """Print the trade-off on the development pool. Used once to choose the thresholds."""
    exports = [generate(seed, "dev") for seed in range(files)]
    print("accept margin correct wrong missed review")
    for accept in (0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90):
        for margin in (0.0, 0.05, 0.10, 0.15, 0.20):
            c = mapping_outcomes(exports, accept=accept, margin=margin)
            print(accept, margin, *(c[k] for k in ("correct", "wrong", "missed", "review")))


if __name__ == "__main__":
    tune()
