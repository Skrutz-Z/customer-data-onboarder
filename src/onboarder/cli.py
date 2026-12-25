"""Command line: plan, apply, eval."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

from .pipeline import PlanError, apply_plan, make_plan, save_plan, unresolved, write_outputs
from .schema import SchemaError, load_schema
from .table import TableError, read_table


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="onboard", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    plan_cmd = commands.add_parser("plan", help="propose a mapping for review")
    apply_cmd = commands.add_parser("apply", help="convert and validate using a reviewed plan")
    for sub in (plan_cmd, apply_cmd):
        sub.add_argument("file", type=Path)
        sub.add_argument("--schema", type=Path, required=True)
        sub.add_argument("--plan", type=Path, default=Path("plan.yaml"))
    apply_cmd.add_argument("--out", type=Path, default=Path("output"))
    ev = commands.add_parser("eval", help="run the benchmark on generated exports")
    ev.add_argument("--files", type=int, default=300)
    ev.add_argument("--out", type=Path)
    args = parser.parse_args(argv)

    if args.command == "eval":
        from .evaluate import report

        text = report(args.files)
        print(text)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(text, encoding="utf-8")
        return 0

    try:
        fields = load_schema(args.schema)
        table = read_table(args.file)
        if args.command == "plan":
            plan = make_plan(table, fields)
            save_plan(plan, args.plan)
            open_items = unresolved(plan)
            print(f"Wrote {args.plan}. {len(open_items)} item(s) need a decision.")
            for item in open_items:
                entry = plan["fields"][item.split(".")[0]]
                note = entry.get("format_note" if item.endswith(".format") else "note", "")
                hint = f" (suggestion: {entry['suggestion']})" if "suggestion" in entry else ""
                print(f"  {item}: {note}{hint if item.endswith('.column') else ''}")
            return 0
        plan = yaml.safe_load(args.plan.read_text(encoding="utf-8"))
        clean, quarantine, summary = apply_plan(table, fields, plan)
        write_outputs(args.out, table, clean, quarantine, summary, fields)
        print(json.dumps(summary, indent=2))
        return 0
    except (OSError, SchemaError, TableError, PlanError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
