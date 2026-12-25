"""Two steps: plan (propose, for review) and apply (convert, validate, reconcile)."""

from __future__ import annotations

import csv
import json
from collections import Counter
from collections.abc import Iterable
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from .formats import candidate_parsers, infer_format, is_null, try_parse
from .mapping import match_columns
from .schema import Field
from .table import Table

UNRESOLVED = "?"


class PlanError(ValueError):
    """The plan cannot be applied as it stands."""


def make_plan(table: Table, fields: list[Field]) -> dict[str, Any]:
    """Propose a mapping. Anything uncertain gets '?' so that it cannot be applied unnoticed."""
    columns = table.columns()
    by_name = {f.name: f for f in fields}
    plan: dict[str, Any] = {"source_columns": table.headers, "fields": {}}
    for match in match_columns(columns, fields):
        field = by_name[match.field]
        if match.column is None:
            column = UNRESOLVED if match.status == "review" else None
            plan["fields"][field.name] = {"column": column, "note": match.reason}
            continue
        entry: dict[str, Any] = {"column": match.column, "score": match.score}
        if match.status == "review":
            # No format here: the reviewer may pick another column, so apply works it out.
            plan["fields"][field.name] = {
                "column": UNRESOLVED,
                "suggestion": match.column,
                "note": match.reason,
            }
            continue
        guess = infer_format(columns[match.column], field)
        options = list(candidate_parsers(field))
        if len(options) > 1:
            entry["format"] = guess.format
            if guess.ambiguous:
                entry["format"] = UNRESOLVED
                entry["format_note"] = (
                    f"{guess.example!r} and every other value fits both {' and '.join(options)}"
                )
        plan["fields"][field.name] = entry
    return plan


def unresolved(plan: dict[str, Any]) -> list[str]:
    return [
        f"{name}.{key}"
        for name, entry in plan["fields"].items()
        for key in ("column", "format")
        if entry.get(key) == UNRESOLVED
    ]


def _check_format(field: Field, values: list[str], chosen: str | None) -> str:
    """Return the format to use. Refuse one that the column's own values contradict."""
    options = list(candidate_parsers(field))
    guess = infer_format(values, field)
    if chosen is None:
        if guess.ambiguous:
            raise PlanError(
                f"{field.name}: {guess.example!r} is ambiguous, set format to one of {options}"
            )
        return guess.format
    if chosen not in options:
        raise PlanError(f"{field.name}: format must be one of {options}")
    if chosen != guess.format and not guess.ambiguous and not guess.interchangeable:
        raise PlanError(f"{field.name}: format is {chosen}, but the values fit {guess.format}")
    return chosen


def apply_plan(
    table: Table, fields: list[Field], plan: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Return (clean rows, quarantined rows, summary). Every input row ends up in exactly one."""
    if plan.get("source_columns") != table.headers:
        raise PlanError("the file's columns differ from the ones this plan was made for")
    if open_items := unresolved(plan):
        raise PlanError(f"decide these first: {', '.join(open_items)}")
    entries = plan["fields"]
    if set(entries) != {f.name for f in fields}:
        raise PlanError("the plan and the schema list different fields")
    used = [e["column"] for e in entries.values() if e.get("column")]
    if bad := [c for c in used if c not in table.headers]:
        raise PlanError(f"unknown columns in plan: {bad}")
    if repeated := [c for c, n in Counter(used).items() if n > 1]:
        raise PlanError(f"columns used twice: {repeated}")

    active = []
    for field in fields:
        entry = entries[field.name]
        if not entry.get("column"):
            if field.required:
                raise PlanError(f"required field {field.name} has no column")
            continue
        index = table.headers.index(entry["column"])
        name = _check_format(field, [row[index] for row in table.rows], entry.get("format"))
        active.append((field, index, candidate_parsers(field)[name]))

    quarantine = [
        {"row": n, "reasons": ["wrong number of cells"], "cells": cells}
        for n, cells in table.ragged.items()
    ]
    converted = []
    for number, cells in zip(table.numbers, table.rows, strict=True):
        record: dict[str, Any] = {f.name: None for f in fields}
        reasons = []
        for field, index, parser in active:
            value = cells[index]
            if is_null(value):
                if field.required:
                    reasons.append(f"{field.name}: required value is missing")
                continue
            record[field.name] = try_parse(parser, value)
            if record[field.name] is None:
                reasons.append(f"{field.name}: cannot read {value!r} as {field.type}")
        if reasons:
            quarantine.append({"row": number, "reasons": reasons, "cells": cells})
        else:
            converted.append((number, cells, record))

    clean = []
    exact_duplicates = 0
    for field in (f for f in fields if f.unique):
        groups: dict[Any, list] = {}
        for item in converted:
            groups.setdefault(item[2][field.name], []).append(item)
        converted = []
        for key, items in groups.items():
            if key is not None and any(i[2] != items[0][2] for i in items):
                # Two versions of one record: choosing one would be a guess.
                quarantine += [
                    {"row": n, "reasons": [f"{field.name}: conflicting duplicates"], "cells": c}
                    for n, c, _ in items
                ]
            elif key is not None:
                converted.append(items[0])
                exact_duplicates += len(items) - 1
            else:
                converted += items
        converted.sort(key=lambda item: item[0])
    clean = [record for _, _, record in converted]
    quarantine.sort(key=lambda q: q["row"])

    rows_in = len(table.rows) + len(table.ragged)
    if rows_in != len(clean) + len(quarantine) + exact_duplicates:
        raise AssertionError("row counts do not reconcile")
    summary = {
        "rows_in": rows_in,
        "rows_clean": len(clean),
        "rows_quarantined": len(quarantine),
        "exact_duplicates_removed": exact_duplicates,
        "reasons": dict(
            Counter(r.split(" '")[0] for q in quarantine for r in q["reasons"]).most_common()
        ),
        "totals": {
            f.name: str(sum((r[f.name] or Decimal(0) for r in clean), Decimal(0)))
            for f, _, _ in active
            if f.type == "decimal"
        },
        "unused_columns": [h for h in table.headers if h not in used],
    }
    return clean, quarantine, summary


def write_outputs(
    out: Path,
    table: Table,
    clean: Iterable[dict[str, Any]],
    quarantine: Iterable[dict[str, Any]],
    summary: dict[str, Any],
    fields: list[Field],
) -> None:
    out.mkdir(parents=True, exist_ok=True)
    with (out / "clean.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, [x.name for x in fields])
        writer.writeheader()
        writer.writerows(clean)
    with (out / "quarantine.csv").open("w", newline="", encoding="utf-8") as f:
        rows = csv.writer(f)
        rows.writerow(["_row", "_reasons", *table.headers])
        rows.writerows([q["row"], "; ".join(q["reasons"]), *q["cells"]] for q in quarantine)
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")


def save_plan(plan: dict[str, Any], path: Path) -> None:
    header = (
        "# Review this file, then run: onboard apply\n"
        "# Replace every '?' with a value. Set column to null to leave an optional field empty.\n"
    )
    text = yaml.safe_dump(plan, sort_keys=False, allow_unicode=True)
    path.write_text(header + text, encoding="utf-8")
